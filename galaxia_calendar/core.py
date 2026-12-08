"""Calendar's backend core: the connection to the provider, the sync, what the panel and agents read (occurrences
expanded from the cache), and the writes the user makes. The agents' side (asks of its own agent, proposals, notes,
telling) is in assist.py; the routes and tools are registered in backend.py."""

import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from galaxia_app import GalaxiaError, Here, Invalid, NotFound, Refused

from galaxia_calendar import providers, recur
from galaxia_calendar.oauth import ClientError, SignIn, check_client
from galaxia_calendar.providers import AuthError, OfflineError, Provider, ProviderError, SyncReset
from galaxia_calendar.store import FAR_END, Store
from galaxia_calendar.times import (UTC, at_midnight, from_ms, is_all_day, moment, ms, parse_given, said_span,
                                    zone)

CREDENTIALS = "credentials.json"
SYNC_EVERY = 30.0          # seconds between syncs while the platform runs
HISTORY_DAYS = 365         # how far back a calendar is fetched the first time
UNDO_WAIT = 6.0            # seconds a deletion waits, so Undo can take it back
WRITTEN_FOR = 180.0        # seconds an event the user wrote here isn't told to agents as someone else's change
COLORS = {"1": "#7986cb", "2": "#33b679", "3": "#8e24aa", "4": "#e67c73", "5": "#f6bf26", "6": "#f4511e",
          "7": "#039be5", "8": "#616161", "9": "#3f51b5", "10": "#0b8043", "11": "#d50000"}
COLOR_NAMES = {"1": "Lavender", "2": "Sage", "3": "Grape", "4": "Flamingo", "5": "Banana", "6": "Tangerine",
               "7": "Peacock", "8": "Graphite", "9": "Blueberry", "10": "Basil", "11": "Tomato"}
DEFAULTS = {
    "week_start": None,            # None: the account's (Google's setting)
    "work_start": "09:00", "work_end": "17:00", "work_days": [1, 2, 3, 4, 5],   # 0 = Sunday
    "default_length": 30, "default_reminder": 10,
    "timezone": "", "second_tz": "",
    "ai_quick_add": True, "ai_find_time": True, "ai_brief": True, "ai_prep": True, "ai_proposals": True,
    "brief_time": "07:30", "tell_agents": "changes", "notify_system": True,
    "shown": {},                   # calendar id -> shown (else the calendar list's `selected`)
}
TELL = ("changes", "none")
VIDEO = re.compile(r"https://(?:[\w-]+\.)?(?:meet\.google\.com|zoom\.us|teams\.microsoft\.com|webex\.com|"
                   r"whereby\.com)/[^\s<>\"')]+", re.I)


class Core:
    """What the backend keeps (module doc)."""

    def __init__(self, galaxia, make_provider: Optional[Callable[[str, dict], Provider]] = None):
        self.galaxia = galaxia
        self.folder = galaxia.data.folder()
        self.store = Store(os.path.join(self.folder, "calendar.db"))
        self.kind = providers.chosen()
        self._make = make_provider
        self.pv: Optional[Provider] = None
        self.status = "off"        # off | signing-in | connecting | connected | offline | expired | error
        self.error = ""
        self.account: Dict = self.store.get("account") or {}
        self.last_sync = float(self.store.get("last_sync") or 0)
        self._lock = threading.RLock()
        self._sync_lock = threading.Lock()
        self._stop = threading.Event()
        self._loop: Optional[threading.Thread] = None
        self._signin: Optional[SignIn] = None
        self._deletes: Dict[str, threading.Timer] = {}
        self._written: Dict[str, float] = {}
        self._synced_once: set = set(self.store.get("synced_cals") or [])

    # -- running

    def start(self) -> None:
        self.connect_kept()
        self._loop = threading.Thread(target=self._looping, name="calendar-sync", daemon=True)
        self._loop.start()

    def stop(self) -> None:
        self._stop.set()
        for t in list(self._deletes.values()):
            t.cancel()
        if self._signin:
            self._signin.cancel()
        if self.pv:
            self.pv.close()
        self.store.close()

    def _looping(self) -> None:
        while not self._stop.wait(SYNC_EVERY if self.pv else 5.0):
            self.tick()

    def tick(self) -> None:
        """One round: synced, reminders and the daily brief looked at (the loop's, and the "tick" schedule's)."""
        if self.pv is None and self.status in ("offline", "connecting") and self.kind == "google":
            self.connect_kept()
        if self.pv is not None:
            self.sync(wait=False)
        try:
            self.remind()
            self.brief_due()
            self.send_waiting()
        except GalaxiaError:
            pass

    def instances(self) -> List[Here]:
        try:
            return [self.galaxia.at(i) for i in self.galaxia.instances.list()]
        except GalaxiaError:
            return []

    def tell_panels(self, message: dict) -> None:
        for here in self.instances():
            try:
                here.panels.tell(message)
            except GalaxiaError:
                pass

    # -- settings

    def settings(self) -> dict:
        got = {**DEFAULTS, **(self.store.get("settings") or {})}
        if got["week_start"] is None:
            got["week_start"] = int(self.account.get("week_start") or 0)
        return got

    def tz_name(self) -> str:
        return self.settings()["timezone"] or self.account.get("timezone") or ""

    def tz(self):
        return zone(self.tz_name())

    def set_settings(self, ask: dict) -> dict:
        s = dict(self.store.get("settings") or {})
        for k, v in ask.items():
            if k not in DEFAULTS:
                raise Invalid(f"{k}: not a setting")
            if k == "tell_agents" and v not in TELL:
                raise Invalid("tell_agents: changes or none")
            if k in ("work_start", "work_end", "brief_time") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(v)):
                raise Invalid(f"{k}: a time as HH:MM")
            if k in ("timezone", "second_tz") and v:
                try:
                    from zoneinfo import ZoneInfo
                    ZoneInfo(str(v))
                except Exception:  # noqa: BLE001 - said
                    raise Invalid(f"{v}: not a time zone") from None
            if k == "week_start" and v not in (0, 1, 6, None):
                raise Invalid("week_start: 0 (Sunday), 1 (Monday) or 6 (Saturday)")
            if k in ("default_length", "default_reminder") and (not isinstance(v, int) or not 0 <= v <= 24 * 60):
                raise Invalid(f"{k}: minutes")
            if k.startswith("ai_") or k == "notify_system":
                v = bool(v)
            if k == "work_days" and (not isinstance(v, list) or not all(isinstance(d, int) and 0 <= d <= 6 for d in v)):
                raise Invalid("work_days: days 0 (Sunday) to 6")
            if k == "shown":
                if not isinstance(v, dict):
                    raise Invalid("shown: {calendar: true or false}")
                v = {**(s.get("shown") or {}), **{str(a): bool(b) for a, b in v.items()}}
            s[k] = v
        self.store.put("settings", s)
        self.tell_panels({"kind": "settings", "settings": self.settings()})
        return self.settings()

    # -- the connection

    def setup(self) -> dict:
        return {"status": self.status, "error": self.error, "provider": self.kind,
                "account": self.account.get("email", ""), "name": self.account.get("name", ""),
                "last_sync": self.last_sync,
                "has_client": bool((self._saved() or {}).get("client") or self.store.get("client"))}

    def _saved(self) -> Optional[dict]:
        try:
            with open(os.path.join(self.folder, CREDENTIALS), encoding="utf-8") as f:
                got = json.load(f)
            return got if isinstance(got, dict) else None
        except (OSError, ValueError):
            return None

    def _save(self, saved: dict) -> None:
        path = os.path.join(self.folder, CREDENTIALS)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(saved, f)
        os.chmod(path, 0o600)

    def _set_status(self, status: str, error: str = "") -> None:
        changed = (status, error) != (self.status, self.error)
        self.status, self.error = status, error
        if changed:
            self.tell_panels({"kind": "status", "setup": self.setup()})

    def _provider(self, saved: Optional[dict]) -> Provider:
        if self._make is not None:
            return self._make(self.kind, saved or {})
        if self.kind == "sample":
            from galaxia_calendar.sample import Sample
            return Sample(self.folder)
        from galaxia_calendar.google import Google, credentials_of

        def kept(creds) -> None:
            s = self._saved() or {}
            if s:
                s.update({"token": creds.token,
                          "expiry": creds.expiry.isoformat() + "Z" if creds.expiry else None})
                self._save(s)
        return Google(credentials_of(saved), on_token=kept)

    def connect_kept(self) -> None:
        """Connected with what is kept: the sample, or the saved Google sign-in (none: off)."""
        saved = self._saved() if self.kind == "google" else {}
        if self.kind == "google" and not (saved and saved.get("refresh_token")):
            self._set_status("off")
            return
        try:
            pv = self._provider(saved)
        except Exception as exc:  # noqa: BLE001 - shown
            self._set_status("error", str(exc))
            return
        with self._lock:
            old, self.pv = self.pv, pv
        if old is not None and old is not pv:
            old.close()
        self._set_status("connecting")
        threading.Thread(target=self._first_sync, name="calendar-connect", daemon=True).start()

    def _first_sync(self) -> None:
        try:
            acct = self.pv.account()
        except AuthError as exc:
            self._set_status("expired", str(exc))
            return
        except OfflineError as exc:
            self._set_status("offline", str(exc))
            return
        except (ProviderError, AttributeError) as exc:
            self._set_status("error", str(exc))
            return
        if self.account.get("email") and acct.get("email") != self.account.get("email"):
            self.store.clear()                              # another account: the old one's cache let go
            self._synced_once = set()
            self.store.put("synced_cals", [])
        self.account = acct
        self.store.put("account", acct)
        self.sync()

    def sign_in(self, client) -> dict:
        """The user's OAuth client JSON, checked and kept -> {url}: the consent page to open; the sign-in finishes
        when Google sends the browser back to the backend's listener."""
        if self.kind != "google":
            raise Refused("The sample calendar needs no sign-in.")
        if not client:                                       # signing in again: the client kept
            client = (self._saved() or {}).get("client") or self.store.get("client")
            if not client:
                raise Invalid("Paste your OAuth client's JSON first.")
        if isinstance(client, str):
            try:
                client = json.loads(client)
            except ValueError:
                raise Invalid("That isn't JSON: paste the whole file Google gave you.") from None
        try:
            client = check_client(client)
        except ClientError as exc:
            raise Invalid(str(exc)) from None
        from galaxia_calendar.google import SCOPES
        if self._signin:
            self._signin.cancel()
        self._signin = SignIn(client, SCOPES, self._signed_in)
        url = self._signin.start()
        self.store.put("client", client)
        self._set_status("signing-in")
        return {"url": url}

    def _signed_in(self, saved: Optional[dict], error: str) -> None:
        if saved is None:
            self._set_status("expired" if self._saved() else "off", error)
            return
        self._save({**saved, "home": os.path.realpath(self.galaxia.data.home())})
        self.connect_kept()

    def disconnect(self) -> dict:
        with self._lock:
            pv, self.pv = self.pv, None
        if pv:
            pv.close()
        try:
            os.remove(os.path.join(self.folder, CREDENTIALS))
        except OSError:
            pass
        self.store.clear()
        self.store.put("client", None)
        self.account, self.last_sync = {}, 0
        self.store.put("account", None)
        self._synced_once = set()
        self.store.put("synced_cals", [])
        self._set_status("off")
        self.tell_panels({"kind": "changed"})
        return self.setup()

    # -- the sync

    def _spans(self, e: dict) -> Tuple[int, int]:
        tz = self.tz()
        if e.get("recurrence"):
            s = moment(e["start"], tz) if e.get("start") else datetime.fromtimestamp(0, UTC)
            rule = recur.rule_of(e)
            end = FAR_END
            if rule is not None:
                u = rule.until_moment(tz)
                if u is not None:
                    end = ms(u) + 2 * 86400000
            return ms(s), end
        if e.get("status") == "cancelled" and e.get("originalStartTime"):
            o = moment(e["originalStartTime"], tz)
            return ms(o), ms(o) + 1
        if not e.get("start"):
            return 0, 1
        return ms(moment(e["start"], tz)), ms(moment(e.get("end") or e["start"], tz))

    def sync(self, wait: bool = True) -> bool:
        """The calendars and their events read again (only what changed, by sync token) -> whether it worked. One
        sync at a time: `wait` for one running to end first (else skipped)."""
        pv = self.pv
        if pv is None or not self._sync_lock.acquire(timeout=60 if wait else 0):
            return False
        changed_any = False
        try:
            cals = pv.calendars()
            self.store.put_calendars(cals)
            since = ms(datetime.fromtimestamp(time.time(), UTC) - timedelta(days=HISTORY_DAYS))
            for c in cals:
                if c.get("accessRole") == "freeBusyReader":
                    continue
                token = self.store.sync_token(c["id"])
                try:
                    items, nxt = pv.changes(c["id"], token, since)
                    full = token is None
                except SyncReset:
                    items, nxt = pv.changes(c["id"], None, since)
                    full = True
                if items or full:
                    first = c["id"] not in self._synced_once
                    if not first:
                        self.changed_by_others(c, items)
                    self.store.put_events(c["id"], items, self._spans, replace=full)
                    changed_any = changed_any or bool(items) or full
                self.store.set_sync(c["id"], nxt)
                if c["id"] not in self._synced_once:
                    self._synced_once.add(c["id"])
                    self.store.put("synced_cals", sorted(self._synced_once))
            self.last_sync = time.time()
            self.store.put("last_sync", self.last_sync)
            self._set_status("connected")
            self.tell_panels({"kind": "synced", "at": self.last_sync, **({"changed": True} if changed_any else {})})
            return True
        except AuthError as exc:
            self._set_status("expired", str(exc))
        except OfflineError as exc:
            self._set_status("offline", str(exc))
        except ProviderError as exc:
            self._set_status("error", str(exc))
        finally:
            self._sync_lock.release()
        return False

    def changed_by_others(self, cal: dict, items: List[dict]) -> None:
        """Hook: events changed outside the app (assist.py tells agents and notifies invitations)."""

    # -- reading

    def calendars(self) -> List[dict]:
        shown = self.settings()["shown"]
        out = []
        for c in self.store.calendars():
            out.append({"id": c["id"], "name": c.get("summaryOverride") or c.get("summary") or c["id"],
                        "color": c.get("backgroundColor") or "#039be5", "fg": c.get("foregroundColor") or "#ffffff",
                        "access": c.get("accessRole") or "reader", "primary": bool(c.get("primary")),
                        "shown": bool(shown.get(c["id"], c.get("selected", True))),
                        "writable": c.get("accessRole") in ("owner", "writer"),
                        "reminders": [r.get("minutes") for r in c.get("defaultReminders") or []
                                      if r.get("method") == "popup"]})
        return out

    def primary(self) -> str:
        cals = self.store.calendars()
        return next((c["id"] for c in cals if c.get("primary")), cals[0]["id"] if cals else "")

    def shown_ids(self) -> List[str]:
        return [c["id"] for c in self.calendars() if c["shown"]]

    def occurrences(self, t0: datetime, t1: datetime, cals: Optional[List[str]] = None,
                    keep_cancelled: bool = False) -> List[dict]:
        """Every occurrence overlapping [t0, t1) in calendars `cals` (default: those shown), as `shown` gives each,
        by start."""
        cals = self.shown_ids() if cals is None else cals
        tz, a, b = self.tz(), ms(t0), ms(t1)
        colors = {c["id"]: c for c in self.store.calendars()}
        out = []
        for cal, e in self.store.singles(cals, a, b):
            if e.get("status") == "cancelled" and not keep_cancelled:
                continue
            s, en = moment(e["start"], tz), moment(e.get("end") or e["start"], tz)
            out.append(self.shown(cal, e, s, en, e["id"], colors.get(cal)))
        for cal, series in self.store.series(cals, b):
            if series.get("status") == "cancelled":
                continue
            taken = recur.by_original(self.store.exceptions(cal, series["id"]), tz)
            for iid, s, en in recur.expand(series, t0, t1, tz):
                if iid.rsplit("_", 1)[1] in taken:
                    continue
                out.append(self.shown(cal, series, s, en, iid, colors.get(cal), series_id=series["id"]))
        out.sort(key=lambda o: (not o["all_day"], o["start"], -(o["end"] - o["start"]), o["title"]))
        return out

    def shown(self, cal: str, e: dict, start: datetime, end: datetime, iid: str, calendar: Optional[dict] = None,
              series_id: str = "") -> dict:
        """An occurrence as the panel and agents read it."""
        calendar = calendar or self.store.calendar(cal) or {}
        all_day = is_all_day(e.get("start"))
        attendees = e.get("attendees") or []
        me = next((a for a in attendees if a.get("self")), None)
        organizer = e.get("organizer") or {}
        series = series_id or e.get("recurringEventId") or ""
        rec = e.get("recurrence")
        if not rec and series:
            s = self.store.event(cal, series)
            rec = (s or {}).get("recurrence")
        writable = calendar.get("accessRole") in ("owner", "writer")
        tz = self.tz()
        return {
            "id": iid, "event": e.get("id") if not series_id else series_id, "series": series, "cal": cal,
            "title": e.get("summary") or "", "start": ms(start), "end": ms(end), "all_day": all_day,
            "day0": start.astimezone(tz).date().isoformat() if not all_day else start.date().isoformat(),
            "day1": end.date().isoformat() if all_day else end.astimezone(tz).date().isoformat(),
            "location": e.get("location") or "", "description": e.get("description") or "",
            "attendees": [{"email": a.get("email", ""), "name": a.get("displayName") or "",
                           "status": a.get("responseStatus") or "needsAction", "self": bool(a.get("self")),
                           "organizer": bool(a.get("organizer")), "optional": bool(a.get("optional")),
                           "resource": bool(a.get("resource"))} for a in attendees],
            "organizer": {"email": organizer.get("email", ""), "name": organizer.get("displayName") or "",
                          "self": bool(organizer.get("self"))},
            "rsvp": (me or {}).get("responseStatus") or "", "video": video_of(e),
            "recurrence": rec or [], "repeat": recur.describe({"recurrence": rec}) if rec else "",
            "reminders": e.get("reminders") or {"useDefault": True},
            "colorId": e.get("colorId") or "",
            "color": COLORS.get(str(e.get("colorId") or ""), calendar.get("backgroundColor") or "#039be5"),
            "cal_color": calendar.get("backgroundColor") or "#039be5",
            "transparency": e.get("transparency") or "opaque", "visibility": e.get("visibility") or "default",
            "guestsCanModify": bool(e.get("guestsCanModify")),
            "guestsCanInviteOthers": e.get("guestsCanInviteOthers", True) is not False,
            "guestsCanSeeOtherGuests": e.get("guestsCanSeeOtherGuests", True) is not False,
            "status": e.get("status") or "confirmed", "type": e.get("eventType") or "default",
            "link": e.get("htmlLink") or "", "tzid": (e.get("start") or {}).get("timeZone") or "",
            "can_edit": writable and (bool(organizer.get("self")) or not organizer or bool(e.get("guestsCanModify"))
                                      or organizer.get("email") == cal),
            "writable": writable,
            "original": self._original_ms(e, iid, series_id),
        }

    def _original_ms(self, e: dict, iid: str, series_id: str) -> Optional[int]:
        if e.get("originalStartTime"):
            return ms(moment(e["originalStartTime"], self.tz()))
        if series_id and "_" in iid:
            stamp = iid.rsplit("_", 1)[1]
            try:
                if "T" in stamp:
                    return ms(datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC))
                return ms(at_midnight(date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8])), self.tz()))
            except ValueError:
                return None
        return None

    def find(self, ref: str) -> dict:
        """An occurrence (or single event) by its id -- an instance id <series>_<stamp>, an event id, a series id
        (its next occurrence) -- as `shown` gives it. NotFound: none."""
        ref = str(ref or "").strip()
        if not ref:
            raise Invalid("which event: its id")
        got = self.store.find_event(ref)
        tz = self.tz()
        if got is not None:
            cal, e = got
            if e.get("status") == "cancelled":
                raise NotFound(f"{ref}: that event was cancelled")
            if e.get("recurrence"):
                now = datetime.fromtimestamp(time.time(), UTC)
                occ = recur.expand(e, now - timedelta(hours=12), now + timedelta(days=400), tz) or \
                    recur.expand(e, moment(e["start"], tz) - timedelta(days=1), now + timedelta(days=400), tz)
                taken = recur.by_original(self.store.exceptions(cal, e["id"]), tz)
                occ = [o for o in occ if o[0].rsplit("_", 1)[1] not in taken] or occ
                if occ:
                    iid, s, en = occ[0]
                    return self.shown(cal, e, s, en, iid, series_id=e["id"])
            return self.shown(cal, e, moment(e["start"], tz), moment(e.get("end") or e["start"], tz), e["id"])
        if "_" in ref:
            sid, stamp = ref.rsplit("_", 1)
            got = self.store.find_event(sid)
            if got and got[1].get("recurrence"):
                cal, e = got
                try:
                    if "T" in stamp:
                        at = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                    else:
                        at = at_midnight(date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8])), tz)
                except ValueError:
                    raise NotFound(f"{ref}: no such event") from None
                for iid, s, en in recur.expand(e, at - timedelta(minutes=1), at + timedelta(days=2), tz):
                    if iid == ref:
                        return self.shown(cal, e, s, en, iid, series_id=sid)
        raise NotFound(f"{ref}: no such event in the calendar")

    def search(self, q: str, limit: int = 50) -> List[dict]:
        """Events whose title, place, description or guests hold every word of `q`: each series once (its next
        occurrence, else its last), newest-relevant first (upcoming soonest, then past most recent)."""
        words = [w for w in re.split(r"\s+", q.lower().strip()) if w]
        if not words:
            return []
        now = datetime.fromtimestamp(time.time(), UTC)
        tz = self.tz()
        hits = []
        for cal, e in self.store.all_events(self.shown_ids()):
            if e.get("status") == "cancelled":
                continue
            hay = " ".join([e.get("summary") or "", e.get("location") or "", e.get("description") or ""] +
                           [f"{a.get('displayName', '')} {a.get('email', '')}" for a in e.get("attendees") or []]).lower()
            if not all(w in hay for w in words):
                continue
            if e.get("recurrence"):
                try:
                    o = self.find(e["id"])
                except NotFound:
                    continue
            else:
                o = self.shown(cal, e, moment(e["start"], tz), moment(e.get("end") or e["start"], tz), e["id"])
            hits.append(o)
        n = ms(now)
        hits.sort(key=lambda o: (o["end"] < n, o["start"] if o["end"] >= n else -o["start"]))
        return hits[:limit]

    def people(self, q: str = "", limit: int = 8) -> List[dict]:
        """Guests met before (past events' attendees), most met first, matching `q` -> [{email, name, count}]."""
        seen: Dict[str, dict] = {}
        me = self.account.get("email", "")
        for _, e in self.store.all_events():
            for a in e.get("attendees") or []:
                em = (a.get("email") or "").lower()
                if not em or em == me or a.get("resource") or a.get("self"):
                    continue
                p = seen.setdefault(em, {"email": em, "name": a.get("displayName") or "", "count": 0})
                p["count"] += 1
                p["name"] = p["name"] or a.get("displayName") or ""
        q = q.lower().strip()
        got = [p for p in seen.values() if not q or q in p["email"] or q in p["name"].lower()]
        got.sort(key=lambda p: (-p["count"], p["name"] or p["email"]))
        return got[:limit]

    def resolve_guest(self, who: str) -> str:
        """A guest named by address or by name (someone met before) -> their address. Invalid: not known."""
        who = str(who or "").strip()
        if "@" in who:
            return who.strip("<>").lower()
        got = [p for p in self.people(who, 50) if who.lower() in (p["name"] or "").lower()]
        if not got:
            raise Invalid(f"{who}: give their email address (nobody of that name in past events)")
        return got[0]["email"]

    # -- writing (the user's own, from the panel; an accepted proposal)

    def _wrote(self, cal: str, e: dict) -> None:
        self._written[e.get("id", "")] = time.time()
        if e.get("recurringEventId"):
            self._written[e["recurringEventId"]] = time.time()
        self.store.put_events(cal, [e], self._spans)

    def _pv(self) -> Provider:
        if self.pv is None:
            raise Refused("Calendar isn't connected: sign in with Google in the Calendar panel")
        return self.pv

    def _call(self, fn: Callable, *a, **k):
        try:
            return fn(*a, **k)
        except AuthError as exc:
            self._set_status("expired", str(exc))
            raise Refused(str(exc)) from None
        except OfflineError as exc:
            self._set_status("offline", str(exc))
            raise GalaxiaError(f"{exc}. Nothing was changed; try again when you're back online.") from None
        except ProviderError as exc:
            raise Invalid(str(exc)) from None

    def event_body(self, ask: dict, base: Optional[dict] = None) -> Tuple[dict, bool]:
        """What the panel or a proposal gives for an event -> (Google's event fields, whether to add video). Keys:
        title, start, end (ms, or YYYY-MM-DD for all-day with all_day), all_day, tzid, location, description,
        attendees [{email, optional?}], recurrence [lines], reminders {useDefault, overrides}, colorId,
        transparency, visibility, guestsCanModify, guestsCanInviteOthers, guestsCanSeeOtherGuests, video (bool)."""
        tz = self.tz()
        tzid = ask.get("tzid") or self.tz_name() or "UTC"
        out: dict = {}
        if "title" in ask:
            out["summary"] = str(ask.get("title") or "").strip()
        if "start" in ask or "end" in ask:
            all_day = bool(ask.get("all_day"))
            s, e = ask.get("start"), ask.get("end")
            if all_day:
                d0 = _day(s, tz)
                d1 = _day(e, tz) if e not in (None, "") else d0 + timedelta(days=1)
                if d1 <= d0:
                    d1 = d0 + timedelta(days=1)
                out["start"], out["end"] = {"date": d0.isoformat()}, {"date": d1.isoformat()}
            else:
                s_dt, e_dt = _moment(s, tz), _moment(e, tz) if e not in (None, "") else None
                if e_dt is None:
                    e_dt = s_dt + timedelta(minutes=int(self.settings()["default_length"]))
                if e_dt <= s_dt:
                    raise Invalid("The event must end after it starts.")
                ztz = zone(tzid)
                out["start"] = {"dateTime": s_dt.astimezone(ztz).isoformat(), "timeZone": tzid}
                out["end"] = {"dateTime": e_dt.astimezone(ztz).isoformat(), "timeZone": tzid}
        for k_in, k_out in (("location", "location"), ("description", "description")):
            if k_in in ask:
                out[k_out] = str(ask.get(k_in) or "")
        if "attendees" in ask:
            people = []
            me = self.account.get("email", "")
            keep = {a.get("email", "").lower(): a for a in (base or {}).get("attendees") or []}
            for a in ask.get("attendees") or []:
                a = {"email": a} if isinstance(a, str) else dict(a)
                em = str(a.get("email") or "").strip().lower()
                if not em:
                    continue
                if "@" not in em:
                    em = self.resolve_guest(em)
                was = keep.get(em) or {}
                person = {"email": em, **({"displayName": was["displayName"]} if was.get("displayName") else {}),
                          "responseStatus": was.get("responseStatus") or ("accepted" if em == me else "needsAction")}
                if was.get("organizer"):
                    person["organizer"] = True
                if was.get("self") or em == me:
                    person["self"] = True
                if a.get("optional"):
                    person["optional"] = True
                people.append(person)
            out["attendees"] = people
        if "recurrence" in ask:
            rec = ask.get("recurrence") or []
            if isinstance(rec, str):
                rec = [rec]
            rec = [r if r.upper().startswith(("RRULE:", "EXDATE", "RDATE")) else "RRULE:" + r for r in rec if r]
            for r in rec:
                if r.upper().startswith("RRULE:") and "FREQ=" not in r.upper():
                    raise Invalid(f"{r}: an RRULE needs FREQ")
            out["recurrence"] = rec
        if "reminders" in ask and isinstance(ask.get("reminders"), dict):
            r = ask["reminders"]
            out["reminders"] = {"useDefault": bool(r.get("useDefault"))} if r.get("useDefault") else {
                "useDefault": False, "overrides": [{"method": o.get("method") or "popup", "minutes": int(o["minutes"])}
                                                   for o in r.get("overrides") or [] if "minutes" in o][:5]}
        if "colorId" in ask:
            out["colorId"] = str(ask.get("colorId") or "") or None
        for k in ("transparency", "visibility"):
            if k in ask and ask[k]:
                out[k] = str(ask[k])
        for k in ("guestsCanModify", "guestsCanInviteOthers", "guestsCanSeeOtherGuests"):
            if k in ask:
                out[k] = bool(ask[k])
        video = bool(ask.get("video")) and not video_of(base or {})
        if video:
            out["conferenceData"] = {"createRequest": {"requestId": os.urandom(8).hex(),
                                                       "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
        if "video" in ask and not ask.get("video") and base and video_of(base):
            out["conferenceData"] = None
            out["hangoutLink"] = None
        return out, video

    def create(self, cal: str, ask: dict) -> dict:
        cal = cal or self.primary()
        c = self.store.calendar(cal)
        if c is None:
            raise NotFound(f"{cal}: no such calendar")
        if c.get("accessRole") not in ("owner", "writer"):
            raise Refused(f"You can't add events to {c.get('summary') or cal}.")
        body, video = self.event_body(ask)
        if "start" not in body:
            raise Invalid("When: a start")
        body.setdefault("summary", "")
        got = self._call(self._pv().insert, cal, body, True, video)
        self._wrote(cal, got)
        self.tell_panels({"kind": "changed"})
        tz = self.tz()
        if got.get("recurrence"):
            return self.find(got["id"])
        return self.shown(cal, got, moment(got["start"], tz), moment(got["end"], tz), got["id"])

    def update(self, cal: str, oid: str, ask: dict, scope: str = "this") -> dict:
        """Occurrence `oid` changed as `ask` says (event_body's keys, `to_cal` to move it) -- a series' `scope`:
        "this" (the one occurrence), "following" (it and those after: the series split), or "all"."""
        occ = self.find(oid)
        cal = occ["cal"]
        series_id = occ["series"]
        pv = self._pv()
        if not occ["writable"]:
            raise Refused("You can't change events in this calendar.")
        base = self.store.event(cal, series_id if (series_id and scope != "this") else occ["id"]) or \
            self.store.event(cal, series_id or occ["event"]) or {}
        body, video = self.event_body(ask, base)
        target = occ["id"]
        if series_id and scope in ("all", "following") and occ["original"] is not None:
            series = self.store.event(cal, series_id)
            if series is None:
                raise NotFound("That series is no longer in the calendar.")
            first = recur.expand(series, from_ms(0), from_ms(occ["original"] + 1000), self.tz())
            if scope == "following" and first and first[0][0] != occ["id"]:
                return self._split(cal, series, occ, body, video)
            if "start" in body:                              # the series shifted by what this one moved
                body = {**body, **self._shift(series, occ, body)}
            target = series_id
        elif not series_id:
            target = occ["event"]
        got = self._call(pv.patch, cal, target, body, True, video)
        self._wrote(cal, got)
        if ask.get("to_cal") and ask["to_cal"] != cal:
            moved = self._call(pv.move, cal, got["id"], ask["to_cal"])
            self.store.remove_event(cal, got["id"])
            self._wrote(ask["to_cal"], moved)
        if series_id and scope == "all":
            self.sync()                                      # (its changed occurrences, as the provider has them now)
        self.tell_panels({"kind": "changed"})
        try:
            return self.find(occ["id"] if scope == "this" or not series_id else series_id)
        except NotFound:
            return {**occ, "gone": True}

    def _shift(self, series: dict, occ: dict, body: dict) -> dict:
        """A series' start and end moved by as much as one occurrence's new times move from its old ones."""
        tz = self.tz()
        if "date" in body["start"]:
            d_new = date.fromisoformat(body["start"]["date"])
            d_old = date.fromisoformat(occ["day0"])
            delta = d_new - d_old
            span = date.fromisoformat(body["end"]["date"]) - d_new
            s0 = moment(series["start"], tz).date() + delta
            return {"start": {"date": s0.isoformat()}, "end": {"date": (s0 + span).isoformat()}}
        new_s = datetime.fromisoformat(body["start"]["dateTime"])
        new_e = datetime.fromisoformat(body["end"]["dateTime"])
        delta = new_s - from_ms(occ["start"], UTC)
        s0 = moment(series["start"], tz) + delta
        tzid = body["start"].get("timeZone") or series["start"].get("timeZone")
        ztz = zone(tzid or "")
        return {"start": {"dateTime": s0.astimezone(ztz).isoformat(), "timeZone": tzid},
                "end": {"dateTime": (s0 + (new_e - new_s)).astimezone(ztz).isoformat(), "timeZone": tzid}}

    def _split(self, cal: str, series: dict, occ: dict, body: dict, video: bool) -> dict:
        """"This and following": the series ended before `occ`, a new one from it with the changes."""
        pv = self._pv()
        at = from_ms(occ["original"], UTC)
        new = {k: json.loads(json.dumps(v)) for k, v in series.items()
               if k not in ("id", "etag", "htmlLink", "iCalUID", "sequence", "created", "updated", "recurringEventId",
                            "creator", "kind", "_v")}
        new["recurrence"] = [r if not r.upper().startswith("RRULE") else
                             "RRULE:" + ";".join(p for p in r.split(":", 1)[1].split(";")
                                                 if not p.upper().startswith("COUNT="))
                             for r in series.get("recurrence") or []]
        tz = self.tz()
        if occ["all_day"]:
            new["start"] = {"date": occ["day0"]}
            new["end"] = {"date": occ["day1"]}
        else:
            tzid = series["start"].get("timeZone") or self.tz_name()
            ztz = zone(tzid)
            new["start"] = {"dateTime": from_ms(occ["start"], ztz).isoformat(), "timeZone": tzid}
            new["end"] = {"dateTime": from_ms(occ["end"], ztz).isoformat(), "timeZone": tzid}
        new.update({k: v for k, v in body.items() if v is not None})
        cut = self._call(pv.patch, cal, series["id"], {"recurrence": recur.until_before(series, at)})
        self._wrote(cal, cut)
        got = self._call(pv.insert, cal, new, True, video)
        self._wrote(cal, got)
        self.tell_panels({"kind": "changed"})
        del tz
        return self.find(got["id"])

    def delete(self, oid: str, scope: str = "this", wait: float = UNDO_WAIT) -> dict:
        """Occurrence `oid` deleted after `wait` seconds (Undo takes it back meanwhile) -> {pending}."""
        occ = self.find(oid)
        if not occ["writable"]:
            raise Refused("You can't delete events from this calendar.")
        token = os.urandom(6).hex()

        def run() -> None:
            self._deletes.pop(token, None)
            try:
                self.delete_now(occ, scope)
            except GalaxiaError as exc:
                self.tell_panels({"kind": "failed", "what": "delete", "message": str(exc), "id": occ["id"]})
                self.tell_panels({"kind": "changed"})
        if wait <= 0:
            self.delete_now(occ, scope)
            return {"pending": ""}
        t = threading.Timer(wait, run)
        t.daemon = True
        self._deletes[token] = t
        t.start()
        return {"pending": token}

    def undo_delete(self, token: str) -> bool:
        t = self._deletes.pop(token, None)
        if t is None:
            return False
        t.cancel()
        self.tell_panels({"kind": "changed"})
        return True

    def delete_now(self, occ: dict, scope: str) -> None:
        pv = self._pv()
        cal, series_id = occ["cal"], occ["series"]
        if series_id and scope in ("all", "following"):
            series = self.store.event(cal, series_id)
            first = series and recur.expand(series, from_ms(0), from_ms((occ["original"] or occ["start"]) + 1000),
                                            self.tz())
            if scope == "following" and series and first and first[0][0] != occ["id"]:
                cut = self._call(pv.patch, cal, series_id,
                                 {"recurrence": recur.until_before(series, from_ms(occ["original"], UTC))})
                self._wrote(cal, cut)
            else:
                self._call(pv.delete, cal, series_id)
                self.store.remove_event(cal, series_id)
                self._written[series_id] = time.time()
        else:
            target = occ["id"] if series_id else occ["event"]
            self._call(pv.delete, cal, target)
            self._written[target] = time.time()
            if series_id:                                    # kept as a cancelled occurrence, as Google keeps it
                self.sync()
            else:
                self.store.remove_event(cal, target)
        self.tell_panels({"kind": "changed"})

    def rsvp(self, oid: str, response: str, scope: str = "this") -> dict:
        if response not in ("accepted", "declined", "tentative"):
            raise Invalid("response: accepted, declined or tentative")
        occ = self.find(oid)
        cal = occ["cal"]
        target = occ["series"] if (occ["series"] and scope == "all") else (occ["id"] if occ["series"] else occ["event"])
        base = self.store.event(cal, target) or self.store.event(cal, occ["series"] or occ["event"]) or {}
        people = json.loads(json.dumps(base.get("attendees") or []))
        me = self.account.get("email", "").lower()
        mine = [a for a in people if a.get("self") or (a.get("email") or "").lower() == me]
        if not mine:
            raise Refused("You aren't a guest of this event.")
        for a in mine:
            a["responseStatus"] = response
        got = self._call(self._pv().patch, cal, target, {"attendees": people}, True, False)
        self._wrote(cal, got)
        self.tell_panels({"kind": "changed"})
        self.answered_invite(occ)
        return self.find(occ["id"])

    def answered_invite(self, occ: dict) -> None:
        """Hook (assist.py): an invitation answered, its notification cleared."""

    def freebusy(self, emails: List[str], t0: int, t1: int) -> dict:
        """Busy times of the user and `emails` -> {busy: {who: [[s, e]]}, errors: {who: why}}; "me" is the user."""
        me = self.account.get("email", "") or self.primary()
        ids = [me] + [e for e in emails if e and e.lower() != me.lower()]
        got = self._call(self._pv().freebusy, ids, t0, t1)
        busy, errors = {}, {}
        for i in ids:
            g = got.get(i) or {"busy": [], "error": "not found"}
            busy["me" if i == me else i] = g.get("busy") or []
            if g.get("error"):
                errors[i] = g["error"]
        return {"busy": busy, "errors": errors}

    def open_slots(self, emails: List[str], minutes: int, t0: int, t1: int, working: bool = True,
                   most: int = 12, per_day: int = 3) -> Tuple[List[Tuple[int, int]], dict]:
        """Times of `minutes` free for the user and `emails` between t0 and t1 (ms), on the half hour, within
        working hours (and days) if `working` -> ([(start, end)], freebusy's answer)."""
        fb = self.freebusy(emails, t0, t1)
        busy = sorted(b for v in fb["busy"].values() for b in v)
        s = self.settings()
        tz = self.tz()
        h0, m0 = (int(x) for x in s["work_start"].split(":"))
        h1, m1 = (int(x) for x in s["work_end"].split(":"))
        out: List[Tuple[int, int]] = []
        day = from_ms(t0, tz).date()
        end_day = from_ms(t1, tz).date()
        step = 30 * 60000
        dur = minutes * 60000
        while day <= end_day and len(out) < most:
            wd = (day.weekday() + 1) % 7
            if working and wd not in s["work_days"]:
                day += timedelta(days=1)
                continue
            a = ms(datetime(day.year, day.month, day.day, h0, m0, tzinfo=tz)) if working else \
                ms(at_midnight(day, tz))
            b = ms(datetime(day.year, day.month, day.day, h1, m1, tzinfo=tz)) if working else \
                ms(at_midnight(day + timedelta(days=1), tz))
            a, b = max(a, t0), min(b, t1)
            a = -(-a // step) * step
            taken = 0
            t = a
            while t + dur <= b and taken < per_day and len(out) < most:
                clash = next((x for x in busy if x[0] < t + dur and x[1] > t), None)
                if clash is None:
                    out.append((t, t + dur))
                    taken += 1
                    t += max(dur, 60 * 60000)
                else:
                    t = max(t + step, -(-clash[1] // step) * step)
            day += timedelta(days=1)
        return out, fb


def video_of(e: dict) -> Optional[dict]:
    """An event's video call: {url, kind: meet | zoom | teams | other, label} from its conference data, its Meet
    link, or a link in its place or description."""
    cd = e.get("conferenceData") or {}
    for ep in cd.get("entryPoints") or []:
        if ep.get("entryPointType") == "video" and str(ep.get("uri", "")).startswith("https://"):
            return _video(ep["uri"], (cd.get("conferenceSolution") or {}).get("name") or "")
    if str(e.get("hangoutLink") or "").startswith("https://"):
        return _video(e["hangoutLink"], "Google Meet")
    for text in (e.get("location") or "", e.get("description") or ""):
        m = VIDEO.search(text)
        if m:
            return _video(m.group(0), "")
    return None


def _video(url: str, name: str) -> dict:
    low = url.lower()
    kind = "meet" if "meet.google.com" in low else "zoom" if "zoom.us" in low else \
        "teams" if "teams.microsoft.com" in low else "other"
    label = name or {"meet": "Google Meet", "zoom": "Zoom", "teams": "Microsoft Teams"}.get(kind, "Video call")
    return {"url": url, "kind": kind, "label": label}


def _moment(v, tz) -> datetime:
    """A time the panel (ms) or an agent (ISO text) gives -> aware datetime."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return from_ms(v, UTC)
    try:
        got, day = parse_given(str(v), tz)
    except ValueError:
        raise Invalid(f"{v!r}: a time, such as 2026-12-08T10:00") from None
    if day:
        return at_midnight(got, tz)
    return got


def _day(v, tz) -> date:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return from_ms(v, tz).date()
    try:
        got, day = parse_given(str(v), tz)
    except ValueError:
        raise Invalid(f"{v!r}: a day, YYYY-MM-DD") from None
    return got if day else got.astimezone(tz).date()


def span_words(o: dict, tz) -> str:
    return said_span(from_ms(o["start"], tz), from_ms(o["end"], tz), o["all_day"], tz) if not o["all_day"] else \
        said_span(date.fromisoformat(o["day0"]), date.fromisoformat(o["day1"]), True, tz)
