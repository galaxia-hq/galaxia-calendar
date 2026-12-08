"""Other people's calendars beside the user's own (mixed into the backend with Assist and Core):

- someone looked up in the panel's "Search for people" (look): their events, read only, if they share them with the
  account reading; else their busy times if they share those; else nothing, and the panel says they don't share;
- a calendar shared as free/busy only (Google's accessRole freeBusyReader), subscribed or looked up: its events can't
  be read, so its busy times are (busy_blocks), drawn as "Busy" blocks;
- Keep: a looked-up calendar added to the account's calendar list (Google's "Other calendars"), so it stays across
  reloads and in Google Calendar too; Remove from list: a subscribed calendar taken off it, nothing of theirs changed;
- agents: calendar_list with a person (an address, or a name met before) as `calendar` (list_other).

None of it is the user's own time: Core.users_time keeps it out of Find a time, the brief's conflicts and reminders.

Which account reads a person's calendar: the one whose domain is theirs, else the one the panel names, else the
default account. What is fetched of others is kept a day at a time (calendar.db's peeks) for the range shown and a
margin, fetched again at most every BUSY_FRESH seconds; offline, or with the sign-in lapsed, the last fetched shows."""

import json
import threading
import time
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from galaxia_app import GalaxiaError, Invalid, NotFound, Refused

from galaxia_calendar.assist import _end_of, _start_of
from galaxia_calendar.core import PENDING, Account, ckey, span_words, split
from galaxia_calendar.providers import AuthError, NotShared, OfflineError, ProviderError
from galaxia_calendar.times import at_midnight, from_ms, moment, ms, said_day

BUSY_FRESH = 300.0         # seconds what was fetched of someone's calendar is used before it's asked again
MARGIN_DAYS = 7            # days fetched each side of the range shown: the next week needs no call
MOST_DAYS = 56             # days asked of Google in one call (free/busy takes a few weeks at a time)
KEEP_PEEKS = 21 * 86400    # seconds a fetched day is kept, for offline
ACCESS_FRESH = 3600.0      # seconds a person found to share free/busy only (or nothing) isn't asked for events again
MOST_PEOPLE = 8            # people looked up at once


class People:
    def _people_init(self) -> None:
        self._peek_lock = threading.Lock()
        self._shown_range: Optional[Tuple[int, int]] = None      # the range the panel last asked about
        self._others_said = ""
        self._access: Dict[Tuple[str, str], Tuple[str, float]] = {}   # (account, person) -> (what they share, when)

    # -- what is kept of others, a day at a time

    def _days(self, t0: int, t1: int) -> List:
        tz = self.tz()
        d0, d1 = from_ms(t0, tz).date(), from_ms(max(t0, t1 - 1), tz).date()
        return [d0 + timedelta(days=i) for i in range(min((d1 - d0).days + 1, 400))]

    def _peek(self, a: Account, whos: List[str], t0: int, t1: int,
              fetch: Callable[[Account, List[str], int, int], Dict[str, dict]],
              force: bool = False) -> Tuple[Dict[str, Optional[dict]], str]:
        """What is kept of `whos` (calendars or people, as account `a` reads them) over [t0, t1): fetched again with
        `fetch(a, whos, start, end)` -> {who: {access: full | busy | none, name, events, busy}} if any of their days
        is missing or older than BUSY_FRESH -> ({who: {access, name, events, busy, at} or None}, why a fetch
        failed or "")."""
        days = self._days(t0, t1)
        keys = {w: [f"{a.email}|{w}|{d.isoformat()}" for d in days] for w in whos}
        every = [k for ks in keys.values() for k in ks]
        kept = self.store.peeks(every)
        now = time.time()
        stale = [w for w in whos if force or any(k not in kept or now - kept[k][0] > BUSY_FRESH for k in keys[w])]
        error = ""
        if stale and (a.pv is None or a.email.startswith(PENDING)):
            error = f"{a.said()} isn't connected"
        elif stale:
            with self._peek_lock:
                tz = self.tz()
                first, last = days[0] - timedelta(days=MARGIN_DAYS), days[-1] + timedelta(days=MARGIN_DAYS + 1)
                got: Dict[str, dict] = {}
                try:
                    d = first
                    while d < last:                          # (a long range: a few weeks at a time)
                        e = min(last, d + timedelta(days=MOST_DAYS))
                        part = fetch(a, stale, ms(at_midnight(d, tz)), ms(at_midnight(e, tz)))
                        for w, x in part.items():
                            have = got.setdefault(w, {"access": x["access"], "name": x.get("name") or "",
                                                      "events": [], "busy": []})
                            have["events"] += x.get("events") or []
                            have["busy"] += x.get("busy") or []
                        d = e
                except AuthError as exc:
                    self._set_status(a, "expired", str(exc))
                    error = str(exc)
                except OfflineError as exc:
                    self._set_status(a, "offline", str(exc))
                    error = str(exc)
                except ProviderError as exc:
                    error = str(exc)
                else:
                    rows = {}
                    d = first
                    while d < last:
                        lo, hi = ms(at_midnight(d, tz)), ms(at_midnight(d + timedelta(days=1), tz))
                        for w, x in got.items():
                            rows[f"{a.email}|{w}|{d.isoformat()}"] = {
                                "access": x["access"], "name": x["name"],
                                "events": [e for e in x["events"] if e["_s"] < hi and e["_e"] > lo],
                                "busy": [b for b in x["busy"] if b[0] < hi and b[1] > lo]}
                        d += timedelta(days=1)
                    self.store.put_peeks(rows, time.time())
                    kept = self.store.peeks(every)
        out: Dict[str, Optional[dict]] = {}
        for w in whos:
            have = [kept[k] for k in keys[w] if k in kept]
            if not have:
                out[w] = None
                continue
            latest = max(have, key=lambda x: x[0])[1]
            events, seen = [], set()
            for _, x in have:
                for e in x["events"]:
                    if e["id"] not in seen:
                        seen.add(e["id"])
                        events.append(e)
            busy = sorted({(b[0], b[1]) for _, x in have for b in x["busy"]})
            out[w] = {"access": latest["access"], "name": latest.get("name") or "", "events": events,
                      "busy": [list(b) for b in busy if b[0] < t1 and b[1] > t0], "at": min(x[0] for x in have)}
        return out, error

    def _fetch_busy(self, a: Account, ids: List[str], t0: int, t1: int) -> Dict[str, dict]:
        got = a.pv.freebusy(ids, t0, t1)
        out = {}
        for i in ids:
            r = got.get(i) or {"busy": [], "error": "not found"}
            out[i] = {"access": "none" if r.get("error") else "busy", "busy": r.get("busy") or [], "events": []}
        return out

    def _fetch_person(self, a: Account, whos: List[str], t0: int, t1: int) -> Dict[str, dict]:
        """A person's calendar: its events if the account may read them, else its busy times, else none."""
        tz = self.tz()
        out = {}
        for w in whos:
            known, at = self._access.get((a.email, w), ("", 0.0))
            r = None
            if known == "full" or time.time() - at > ACCESS_FRESH:   # (free/busy only, lately: not asked again)
                try:
                    r = a.pv.read(w, t0, t1)
                except NotShared:
                    r = None
            if r is not None and r.get("access") != "freeBusyReader":
                self._access[(a.email, w)] = ("full", time.time())
                evs = []
                for e in r.get("events") or []:
                    if e.get("status") == "cancelled" or not e.get("start"):
                        continue
                    evs.append({**e, "_s": ms(moment(e["start"], tz)), "_e": ms(moment(e.get("end") or e["start"], tz))})
                out[w] = {"access": "full", "name": r.get("name") or "", "events": evs, "busy": []}
                continue
            fb = self._fetch_busy(a, [w], t0, t1)[w]
            out[w] = {**fb, "name": (r or {}).get("name") or ""}
            if not known or known == "full":
                self._access[(a.email, w)] = (fb["access"], time.time())
        return out

    # -- busy-only calendars

    def busy_blocks(self, t0: int, t1: int, cals: Optional[List[str]] = None, force: bool = False) -> Dict[str, dict]:
        """The busy times of the calendars shared as free/busy only (keys; default: those shown) over [t0, t1) ->
        {key: {busy: [[start, end]], error, at}}: `error` says why they couldn't be fetched now (the last fetched
        shown) or that free/busy isn't shared after all."""
        want = [c for c in self.calendars() if c["busy_only"] and (c["shown"] if cals is None else c["id"] in cals)]
        out: Dict[str, dict] = {}
        for email in {c["account"] for c in want}:
            a = self.accts.get(email)
            if a is None:
                continue
            mine = [c for c in want if c["account"] == email]
            got, err = self._peek(a, [c["cal_id"] for c in mine], t0, t1, self._fetch_busy, force)
            for c in mine:
                g = got.get(c["cal_id"])
                out[c["id"]] = {"busy": g["busy"] if g else [], "at": g["at"] if g else 0,
                                "error": err or ("Free/busy isn't shared with this account" if g and g["access"] == "none"
                                                 else "")}
        return out

    # -- people

    def person_of(self, who: str) -> str:
        """Someone named by address or by a name met before -> their address. Invalid: neither."""
        who = str(who or "").strip()
        if "@" in who:
            email = who.strip("<>").lower()
            if email.count("@") != 1 or "." not in email.rsplit("@", 1)[1] or " " in email:
                raise Invalid(f"{who}: not an email address")
            return email
        return self.resolve_guest(who)

    def person_name(self, email: str, given: str = "") -> str:
        known = next((p["name"] for p in self.people(email, 20) if p["email"] == email and p["name"]), "")
        kept = (self.store.get("names") or {}).get(email, "")
        return known or kept or (given if given and given.lower() != email else "") or email

    def reader_of(self, email: str, account: Optional[str] = None) -> Account:
        """The account that reads a person's calendar: the one of their domain, else `account`, else the default."""
        accts = [a for a in self.accts.values() if not a.email.startswith(PENDING)]
        if not accts:
            raise Refused("Calendar isn't connected to an account yet")
        dom = email.rsplit("@", 1)[-1].lower()
        same = next((a for a in accts if a.email.lower().rsplit("@", 1)[-1] == dom), None)
        if same is not None:
            return same
        if account and account in self.accts:
            return self.accts[account]
        return self.accts.get(self.default_account()) or accts[0]

    def look(self, who: str, t0: int, t1: int, account: Optional[str] = None) -> dict:
        """A person's calendar over [t0, t1), as the account reading it sees it -> {email, name, account, access:
        full | busy | none | unknown (never fetched), events (occurrences, read only), busy, kept (its calendar's key,
        if in the account's list already), error (why it couldn't be fetched now), at}."""
        email = self.person_of(who)
        a = self.reader_of(email, account)
        kept = next((c for c in self.calendars(a.email) if c["cal_id"].lower() == email), None)
        got, err = self._peek(a, [email], t0, t1, self._fetch_person)
        g = got.get(email)
        name = self.person_name(email, (g or {}).get("name") or "")
        access = g["access"] if g else "unknown"
        events = [self._other_occ(a, email, name, e) for e in g["events"]] if access == "full" else []
        return {"email": email, "name": name, "account": a.email, "account_said": a.said(), "access": access,
                "events": [o for o in events if o["end"] > t0 and o["start"] < t1],
                "busy": g["busy"] if access == "busy" else [], "kept": kept["id"] if kept else "",
                "error": err, "at": g["at"] if g else 0}

    def _other_occ(self, a: Account, email: str, name: str, e: dict) -> dict:
        """One of a person's events as the panel and agents read occurrences: read only, never the user's time."""
        tz = self.tz()
        e = {k: v for k, v in e.items() if not k.startswith("_")}
        if not e.get("summary") and e.get("visibility") == "private":
            e["summary"] = "Busy"
        o = self.shown(ckey(a.email, email), e, moment(e["start"], tz), moment(e.get("end") or e["start"], tz),
                       f"p:{email}:{e.get('id', '')}", {"backgroundColor": "#9aa0a6", "accessRole": "reader"})
        o.update({"other": {"kind": "person", "email": email, "name": name, "account": a.email},
                  "copies": [], "rsvp": "", "series": "", "writable": False, "can_edit": False})
        return o

    def overlay(self, q: dict) -> dict:
        """The panel's other people over a range: the busy blocks of the free/busy-only calendars shown, and each
        person looked up (`people`, addresses or names, comma separated) -> {busy: [{cal, blocks, error}], people}."""
        try:
            t0, t1 = int(q.get("start") or 0), int(q.get("end") or 0)
        except ValueError:
            raise Invalid("start, end: milliseconds") from None
        if not t0 or t1 <= t0 or t1 - t0 > 120 * 86400000:
            raise Invalid("start and end: a range of at most 120 days")
        self._shown_range = (t0, t1)
        busy = self.busy_blocks(t0, t1)
        people = []
        whos = [w.strip() for w in str(q.get("people") or "").split(",") if w.strip()][:MOST_PEOPLE]
        for who in whos:
            try:
                people.append(self.look(who, t0, t1, str(q.get("account") or "") or None))
            except GalaxiaError as exc:
                people.append({"email": who, "name": who, "access": "unknown", "events": [], "busy": [], "kept": "",
                               "error": str(exc), "account": "", "account_said": "", "at": 0})
        return {"busy": [{"cal": k, **v} for k, v in busy.items()], "people": people}

    def refresh_others(self) -> None:
        """The sync's round, while a panel is open: the busy blocks of the range it shows fetched again once BUSY_FRESH
        has passed (not every 30 s sync), the panels told if they changed; days fetched long ago let go."""
        if self._shown_range is None or not self.live() or not self._panel_open():
            return
        try:
            got = self.busy_blocks(*self._shown_range)
        except GalaxiaError:
            return
        said = json.dumps({k: v["busy"] for k, v in sorted(got.items())})
        if said != self._others_said:
            if self._others_said:
                self.tell_panels({"kind": "others"})
            self._others_said = said
        self.store.forget_peeks(older_than=time.time() - KEEP_PEEKS)

    def _panel_open(self) -> bool:
        for here in self.instances():
            try:
                if here.panels.count():
                    return True
            except GalaxiaError:
                continue
        return False

    # -- the account's list: Keep, Remove from list

    def keep_person(self, who: str, account: Optional[str] = None) -> dict:
        """A person's calendar added to the reading account's calendar list (Google's "Other calendars"), shown ->
        {calendar (its key), busy_only, name}. Refused: they share nothing with that account."""
        email = self.person_of(who)
        a = self.reader_of(email, account)
        name = self.person_name(email)
        if a.pv is None:
            raise Refused(f"{a.said()} isn't connected: sign in to it again first")
        try:
            entry = a.pv.subscribe(email)
        except NotShared:
            raise Refused(f"{name} doesn't share their calendar with {a.email}, so there's nothing to keep.") from None
        except AuthError as exc:
            self._set_status(a, "expired", str(exc))
            raise Refused(f"{a.said()}: {exc}") from None
        except OfflineError as exc:
            raise GalaxiaError(f"{exc}. Nothing was changed; try again when you're back online.") from None
        except ProviderError as exc:
            raise Invalid(str(exc)) from None
        key = ckey(a.email, entry.get("id") or email)
        if name != email:
            names = self.store.get("names") or {}
            names[email] = name
            self.store.put("names", names)
        s = dict(self.store.get("settings") or {})
        s["shown"] = {**(s.get("shown") or {}), key: True}
        self.store.put("settings", s)
        self.sync(email=a.email)                             # its calendar listed, its events fetched
        self.tell_panels({"kind": "changed"})
        return {"calendar": key, "busy_only": entry.get("accessRole") == "freeBusyReader", "name": name}

    def remove_calendar(self, key: str) -> dict:
        """A calendar shared with the user taken off its account's list; nothing of it changes in Google."""
        c = next((x for x in self.calendars() if x["id"] == key), None)
        if c is None:
            raise NotFound(f"{key or '(none)'}: no such calendar")
        if not c["removable"]:
            raise Refused(f"{c['name']} is your own calendar: only a calendar shared with you can be removed.")
        a = self._acct_of(key)
        if a.pv is None:
            raise Refused(f"{a.said()} isn't connected: sign in to it again first")
        try:
            a.pv.unsubscribe(c["cal_id"])
        except NotShared:
            pass                                             # (not in Google's list any more: let go here too)
        except AuthError as exc:
            self._set_status(a, "expired", str(exc))
            raise Refused(f"{a.said()}: {exc}") from None
        except OfflineError as exc:
            raise GalaxiaError(f"{exc}. Nothing was changed; try again when you're back online.") from None
        except ProviderError as exc:
            raise Invalid(str(exc)) from None
        rest = [{k: v for k, v in x.items() if k != "_key"} for x in self.store.calendars(a.email)
                if x["id"] != c["cal_id"]]
        self.store.put_calendars(a.email, rest)              # (its events and sync token let go with it)
        s = dict(self.store.get("settings") or {})
        s["shown"] = {k: v for k, v in (s.get("shown") or {}).items() if k != key}
        self.store.put("settings", s)
        self._synced_once.discard(key)
        self.store.put("synced_cals", sorted(self._synced_once))
        self.store.forget_peeks(f"{a.email}|{c['cal_id']}|")
        self.tell_panels({"kind": "changed"})
        return {"removed": key}

    # -- agents: calendar_list on someone else's calendar

    def list_other(self, args: dict) -> Optional[str]:
        """calendar_list's answer when `calendar` names a calendar shared as free/busy only, or a person (an address,
        or a name met before) rather than one of the user's calendars; None: one of theirs, read as always."""
        ref = str(args.get("calendar") or "").strip()
        if not ref:
            return None
        account = self._account_arg(args)
        low = ref.lower()
        cals = [c for c in self.calendars(account) if low in (c["id"].lower(), c["cal_id"].lower(), c["name"].lower())]
        if cals and not all(c["busy_only"] for c in cals):
            return None
        tz = self.tz()
        now = datetime.fromtimestamp(time.time(), tz)
        t0 = _start_of(args.get("start"), tz) if args.get("start") else at_midnight(now.date(), tz)
        t1 = _end_of(args.get("end"), tz) if args.get("end") else t0 + timedelta(days=7)
        if t1 <= t0:
            raise Invalid("end: after start")
        if t1 - t0 > timedelta(days=62):
            raise Invalid("At most two months at a time for someone else's calendar.")
        head = f"{said_day(t0)} - {said_day(t1 - timedelta(seconds=1))}, {(t1 - timedelta(seconds=1)).year}"
        out: List[str] = []
        if cals:
            got = self.busy_blocks(ms(t0), ms(t1), [c["id"] for c in cals])
            for c in cals:
                g = got.get(c["id"]) or {"busy": [], "error": ""}
                out.append(f"Busy times of {c['name']} ({c['cal_id']}), {head} ({self.tz_name() or 'UTC'}): only "
                           f"free/busy is shared with {c['account']}, so no titles. Not the user's own time.")
                out += self._busy_lines(g["busy"], tz) or ["- none: free all that time"]
                if g.get("error"):
                    out.append(f"({g['error']}; these are the last fetched.)")
            return "\n".join(out)
        try:
            r = self.look(ref, ms(t0), ms(t1), account)
        except Invalid:
            names = ", ".join(c["name"] for c in self.calendars(account))
            raise Invalid(f"{ref}: neither one of the user's calendars ({names}) nor a person met before: give "
                          "their email address") from None
        who = f"{r['name']} <{r['email']}>" if r["name"] != r["email"] else r["email"]
        via = f"read with the user's account {r['account']}"
        if r["access"] == "full":
            out.append(f"Events of {who}, {head} ({self.tz_name() or 'UTC'}), {via}: their calendar, read only -- "
                       "not the user's own time.")
            out += [self._other_line(o, tz) for o in r["events"]] or ["- nothing on their calendar"]
        elif r["access"] == "busy":
            out.append(f"Busy times of {who}, {head} ({self.tz_name() or 'UTC'}), {via}: they share only free/busy, "
                       "so no titles. Not the user's own time.")
            out += self._busy_lines(r["busy"], tz) or ["- none: free all that time"]
        elif r["access"] == "none":
            out.append(f"{who} doesn't share their calendar with the user's account {r['account']}: neither their "
                       "events nor their free/busy can be seen.")
        else:
            return f"Couldn't read {who}'s calendar ({via}): {r['error'] or 'not fetched'}."
        if r["error"]:
            out.append(f"(Couldn't fetch it now: {r['error']}; this is what was fetched last.)")
        if r["kept"]:
            out.append("(Their calendar is in the user's list.)")
        return "\n".join(out)

    @staticmethod
    def _busy_lines(busy: List[List[int]], tz) -> List[str]:
        merged: List[List[int]] = []
        for s, e in sorted(busy):
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        return [f"- {span_words({'start': s, 'end': e, 'all_day': False}, tz)}" for s, e in merged]

    @staticmethod
    def _other_line(o: dict, tz) -> str:
        more = [o["location"]] if o["location"] else []
        guests = [a["name"] or a["email"] for a in o["attendees"] if not a["resource"]][:4]
        if guests:
            more.append("with " + ", ".join(guests))
        return f"- {span_words(o, tz)}: {o['title'] or '(no title)'}" + (" · " + " · ".join(more) if more else "")


__all__ = ["People", "split"]
