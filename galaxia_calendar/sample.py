"""Made-up calendars, rich enough to show every feature (GALAXIA_CALENDAR_PROVIDER=sample): for trying the app on a
scratch platform and for its browser tests. Its people and places are invented (example.com and the like).

Three made-up accounts (ACCOUNTS): work and personal, added when the app first starts, and a third the panel's "Add
account" adds. The work account has colleagues (COLLEAGUES) who share their calendars with it more or less: one full
details, two free/busy only (one of them in its calendar list already), one nothing -- for "Search for people" and the
busy blocks. Their events are placed around "now" when each is first made -- this week's meetings, a series with a
changed occurrence, a conflict, a back-to-back stretch, an invitation waiting for an answer, all-day and multi-day
events, a clash between work and personal, and a dinner both accounts have (the work account invited the personal
one) -- and kept in the app's data folder (sample.json for work, sample-<name>.json for the others), so what the user
changes in them stays."""

import json
import os
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from galaxia_calendar import recur
from galaxia_calendar.providers import NotShared, Provider, ProviderError, SyncReset
from galaxia_calendar.times import UTC, local_zone_name, moment, ms, zone

FILE = "sample.json"
ME = "alex.rivera@example.com"                 # the work account
HOME = "alex.rivera@personal.example"          # the personal account
STUDIO = "alex@studio.example"                 # a third, for adding an account
ACCOUNTS = {
    ME: {"label": "Work", "file": FILE},
    HOME: {"label": "Personal", "file": "sample-personal.json"},
    STUDIO: {"label": "Studio", "file": "sample-studio.json"},
}
PEOPLE = {
    ME: "Alex Rivera",
    HOME: "Alex Rivera",
    STUDIO: "Alex Rivera",
    "jo.rivera@personal.example": "Jo Rivera",
    "maya.chen@example.com": "Maya Chen",
    "leo.park@example.com": "Leo Park",
    "priya.natarajan@example.com": "Priya Natarajan",
    "sam.okafor@example.com": "Sam Okafor",
    "ana.souza@example.com": "Ana Souza",
    "jordan.lee@northwind.example": "Jordan Lee",
    "theo.brandt@contoso.example": "Theo Brandt",
    "nina.patel@example.com": "Nina Patel",
    "omar.haddad@example.com": "Omar Haddad",
    "lucia.ferraro@example.com": "Lucia Ferraro",
    "kai.tanaka@example.com": "Kai Tanaka",
}
# the work account's colleagues: how much each shares of their calendar with it (Google's access role), as "Search
# for people" finds them. Kai's calendar is in the work account's list already (free/busy only).
NINA = "nina.patel@example.com"
OMAR = "omar.haddad@example.com"
LUCIA = "lucia.ferraro@example.com"
KAI = "kai.tanaka@example.com"
COLLEAGUES = {NINA: "reader", OMAR: "freeBusyReader", LUCIA: "none", KAI: "freeBusyReader"}
# Nina's own week, which she shares in full: (weekday 0=Mon, start hour, end hour, title, place), every week
NINA_WEEK = [(0, 10, 11, "Design crit", "Studio 2"), (1, 13, 14.5, "Customer interviews", ""),
             (2, 9, 10, "Hiring panel", "Room 3A"), (2, 15, 16, "Roadmap workshop", "Room 4B, 3rd floor"),
             (3, 11, 12, "Partner sync", ""), (3, 14, 15, "Writing time", ""), (4, 10, 11.5, "Sprint demo prep", "")]
SUBSCRIBED_COLORS = ["#7986cb", "#e67c73", "#f4511e", "#009688", "#795548", "#9e69af"]
TEAM = "team.product@group.example.com"
PERSONAL = "personal.alex@group.example.com"   # (the work account's own "Personal" calendar, in samples made before)
FAMILY = "family.rivera@group.example.com"
HOLIDAYS = "holidays@group.example.com"
RUNNING = "running.club@group.example.com"
MEET = "https://meet.google.com/kpd-wqrt-nzb"
ZOOM = "https://northwind.zoom.us/j/81234567890"
# extra busy times of the people, beyond the events they're in: {address: [(weekday 0=Mon, start hour, end hour)]}
BUSY = {
    "maya.chen@example.com": [(d, 15, 16) for d in range(5)] + [(1, 9, 11), (3, 9, 11)],
    "leo.park@example.com": [(0, 13, 15), (2, 13, 15), (4, 9, 12)],
    "priya.natarajan@example.com": [(d, 12, 13) for d in range(5)] + [(1, 15, 17)],
    "sam.okafor@example.com": [(2, 10, 12), (3, 14, 16)],
    "ana.souza@example.com": [(0, 9, 10), (4, 14, 17)],
    OMAR: [(0, 9, 12), (1, 14, 16), (2, 10, 11), (2, 13, 15), (3, 9, 11), (3, 13, 17), (4, 9, 12)],
    KAI: [(0, 13, 15), (1, 9, 11), (2, 11, 13), (3, 10, 11), (3, 15, 17), (4, 13, 14)],
}


def _att(email: str, status: str = "accepted", me: str = ME, **more) -> dict:
    a = {"email": email, "displayName": PEOPLE.get(email, ""), "responseStatus": status, **more}
    if email == me:
        a["self"] = True
    return a


class Sample(Provider):
    name = "sample"

    def __init__(self, folder: str, email: str = ME):
        self.me = email if email in ACCOUNTS else ME
        self.folder = folder
        self.path = os.path.join(folder, ACCOUNTS[self.me]["file"])
        self._lock = threading.RLock()
        self.tz_name = local_zone_name() or "UTC"
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {ME: self._seed, HOME: self._seed_personal, STUDIO: self._seed_studio}[self.me]()
            self._save()
        self._add_colleagues()

    # -- what it holds

    def _save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)

    def _bump(self, e: dict) -> dict:
        self.data["v"] += 1
        e["_v"] = self.data["v"]
        e["updated"] = datetime.fromtimestamp(time.time(), UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        e["etag"] = f'"{self.data["v"]}"'
        return e

    def _events(self, cal: str) -> Dict[str, dict]:
        if cal not in self.data["events"]:
            raise ProviderError("Google Calendar has no such event or calendar (it may have been deleted)")
        return self.data["events"][cal]

    @staticmethod
    def _out(e: dict) -> dict:
        return {k: v for k, v in e.items() if not k.startswith("_")}

    # -- Provider

    def account(self) -> Dict[str, str]:
        return {"email": self.me, "name": PEOPLE[self.me], "timezone": self.tz_name, "week_start": 0}

    def calendars(self) -> List[dict]:
        with self._lock:
            return [dict(c) for c in self.data["calendars"]]

    def changes(self, cal: str, token: Optional[str], since_ms: int) -> Tuple[List[dict], Optional[str]]:
        with self._lock:
            evs = self._events(cal)
            if token is not None:
                try:
                    after = int(token)
                except ValueError:
                    raise SyncReset("bad token") from None
                got = [self._out(e) for e in evs.values() if e.get("_v", 0) > after]
            else:
                got = [self._out(e) for e in evs.values() if e.get("status") != "cancelled"]
            return got, str(self.data["v"])

    def insert(self, cal: str, event: dict, notify: bool = True, conference: bool = False) -> dict:
        with self._lock:
            evs = self._events(cal)
            e = json.loads(json.dumps(event))
            e["id"] = e.get("id") or "s" + uuid.uuid4().hex[:12]
            if e["id"] in evs:
                raise ProviderError("Google Calendar: The requested identifier already exists.")
            e.setdefault("status", "confirmed")
            e["kind"] = "calendar#event"
            e["organizer"] = e.get("organizer") or {"email": self.me, "self": True}
            e["creator"] = {"email": self.me, "self": True}
            e["htmlLink"] = f"https://calendar.google.com/calendar/event?eid={e['id']}"
            e.setdefault("iCalUID", f"{e['id']}@google.com")
            if e.get("attendees") and not any(a.get("email") == self.me for a in e["attendees"]):
                e["attendees"] = [_att(self.me, me=self.me, organizer=True)] + list(e["attendees"])
            self._conference(e)
            evs[e["id"]] = self._bump(e)
            self._save()
            return self._out(e)

    def _conference(self, e: dict) -> None:
        req = (e.get("conferenceData") or {}).get("createRequest")
        if req:
            code = uuid.uuid4().hex
            link = f"https://meet.google.com/{code[:3]}-{code[3:7]}-{code[7:10]}"
            e["conferenceData"] = {"conferenceSolution": {"name": "Google Meet", "key": {"type": "hangoutsMeet"}},
                                   "entryPoints": [{"entryPointType": "video", "uri": link,
                                                    "label": link.split("//")[1]}],
                                   "conferenceId": link.rsplit("/", 1)[1]}
            e["hangoutLink"] = link

    def _instance(self, cal: str, eid: str) -> Optional[Tuple[dict, str]]:
        """An occurrence's id (<series>_<stamp>) not kept as an exception yet -> (its series, the stamp)."""
        evs = self._events(cal)
        if eid in evs or "_" not in eid:
            return None
        sid, stamp = eid.rsplit("_", 1)
        s = evs.get(sid)
        return (s, stamp) if s and s.get("recurrence") else None

    def _exception(self, cal: str, eid: str) -> dict:
        """The occurrence `eid` as an exception event of its own (made from its series), kept."""
        evs = self._events(cal)
        if eid in evs:
            return evs[eid]
        got = self._instance(cal, eid)
        if got is None:
            raise ProviderError("Google Calendar has no such event or calendar (it may have been deleted)")
        series, stamp = got
        tz = zone(self.tz_name)
        if "date" in series["start"]:
            d = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))
            span = (date.fromisoformat(series["end"]["date"]) - date.fromisoformat(series["start"]["date"])).days
            start, end = {"date": d.isoformat()}, {"date": (d + timedelta(days=span)).isoformat()}
            orig = {"date": d.isoformat()}
        else:
            s = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            ztz = zone(series["start"].get("timeZone") or self.tz_name)
            span = moment(series["end"], tz) - moment(series["start"], tz)
            st = s.astimezone(ztz)
            start = {"dateTime": st.isoformat(), "timeZone": series["start"].get("timeZone") or self.tz_name}
            end = {"dateTime": (st + span).isoformat(), "timeZone": start["timeZone"]}
            orig = dict(start)
        e = {k: json.loads(json.dumps(v)) for k, v in series.items() if k not in ("recurrence", "id", "_v")}
        e.update({"id": eid, "recurringEventId": series["id"], "originalStartTime": orig, "start": start, "end": end})
        evs[eid] = e
        return e

    def patch(self, cal: str, eid: str, fields: dict, notify: bool = True, conference: bool = False) -> dict:
        with self._lock:
            e = self._exception(cal, eid)
            for k, v in json.loads(json.dumps(fields)).items():
                if v is None:
                    e.pop(k, None)
                else:
                    e[k] = v
            self._conference(e)
            self._bump(e)
            self._save()
            return self._out(e)

    def delete(self, cal: str, eid: str, notify: bool = True) -> None:
        with self._lock:
            evs = self._events(cal)
            e = self._exception(cal, eid) if eid not in evs else evs[eid]
            if e.get("status") == "cancelled":
                raise ProviderError("Google Calendar: Resource has been deleted")
            e["status"] = "cancelled"
            self._bump(e)
            for x in evs.values():
                if x.get("recurringEventId") == eid and x.get("status") != "cancelled":
                    x["status"] = "cancelled"
                    self._bump(x)
            self._save()

    def move(self, cal: str, eid: str, to: str) -> dict:
        with self._lock:
            evs, dest = self._events(cal), self._events(to)
            e = evs.get(eid)
            if e is None:
                raise ProviderError("Google Calendar has no such event or calendar (it may have been deleted)")
            moved = json.loads(json.dumps(e))
            e["status"] = "cancelled"
            self._bump(e)
            dest[eid] = self._bump(moved)
            self._save()
            return self._out(moved)

    def freebusy(self, ids: List[str], t0_ms: int, t1_ms: int) -> Dict[str, dict]:
        tz = zone(self.tz_name)
        t0, t1 = datetime.fromtimestamp(t0_ms / 1000, UTC), datetime.fromtimestamp(t1_ms / 1000, UTC)
        out = {}
        with self._lock:
            for who in ids:
                if (who not in PEOPLE and who not in self.data["events"] and who not in ACCOUNTS) or \
                        COLLEAGUES.get(who) == "none":
                    out[who] = {"busy": [], "error": "not found" if who in COLLEAGUES else "not shared"}
                    continue
                busy = [[ms(s), ms(en)] for x in (self._colleague_week(who) if who == NINA else [])   # (her events)
                        for _, s, en in recur.expand(x, t0, t1, tz)]
                for cal, evs in self.data["events"].items():
                    for e in evs.values():
                        if e.get("status") == "cancelled" or e.get("transparency") == "transparent":
                            continue
                        mine = cal == who or (who == self.me and cal in (self.me, PERSONAL, FAMILY))
                        if not mine and not any(a.get("email") == who and a.get("responseStatus") != "declined"
                                                for a in e.get("attendees") or []):
                            continue
                        if e.get("recurrence"):
                            busy += [[ms(s), ms(en)] for _, s, en in recur.expand(e, t0, t1, tz)]
                        elif not e.get("recurringEventId"):
                            s, en = moment(e["start"], tz), moment(e["end"], tz)
                            if en > t0 and s < t1:
                                busy.append([ms(s), ms(en)])
                d = t0.astimezone(tz).date()
                while datetime(d.year, d.month, d.day, tzinfo=tz) < t1:
                    for wd, h0, h1 in BUSY.get(who, []):
                        if d.weekday() == wd:
                            busy.append([ms(datetime(d.year, d.month, d.day, h0, tzinfo=tz)),
                                         ms(datetime(d.year, d.month, d.day, h1, tzinfo=tz))])
                    d += timedelta(days=1)
                busy = sorted(b for b in busy if b[1] > t0_ms and b[0] < t1_ms)
                out[who] = {"busy": busy, "error": ""}
        return out

    def read(self, cal: str, t0_ms: int, t1_ms: int) -> dict:
        """A colleague's calendar, if they share its details with this account (Nina, of the work account's)."""
        if self.me != ME or COLLEAGUES.get(cal) != "reader":
            raise NotShared("not shared with this account")
        tz = zone(self.tz_name)
        t0, t1 = datetime.fromtimestamp(t0_ms / 1000, UTC), datetime.fromtimestamp(t1_ms / 1000, UTC)
        out = []
        for series in self._colleague_week(cal):
            for iid, s, en in recur.expand(series, t0, t1, tz):
                e = {k: json.loads(json.dumps(v)) for k, v in series.items() if k != "recurrence"}
                when = {"timeZone": series["start"]["timeZone"]}
                e.update({"id": iid, "recurringEventId": series["id"], "start": {"dateTime": s.isoformat(), **when},
                          "end": {"dateTime": en.isoformat(), **when},
                          "originalStartTime": {"dateTime": s.isoformat(), **when}})
                out.append(e)
        out.sort(key=lambda e: e["start"]["dateTime"])
        return {"access": "reader", "name": cal, "events": out}

    def subscribe(self, cal: str) -> dict:
        with self._lock:
            have = next((c for c in self.data["calendars"] if c["id"] == cal), None)
            if have is not None:
                return dict(have)
            role = COLLEAGUES.get(cal, "none") if self.me == ME else "none"
            if role == "none":
                raise NotShared("not shared with this account")
            used = {c.get("backgroundColor") for c in self.data["calendars"]}
            color = next((x for x in SUBSCRIBED_COLORS if x not in used), SUBSCRIBED_COLORS[0])
            entry = self._cal(cal, cal, color, role)
            self.data["calendars"].append(entry)
            self.data["events"][cal] = {e["id"]: self._bump(json.loads(json.dumps(e)))
                                        for e in self._colleague_week(cal)} if role == "reader" else {}
            self.data["v"] += 1
            self._save()
            return dict(entry)

    def unsubscribe(self, cal: str) -> None:
        with self._lock:
            i = next((i for i, c in enumerate(self.data["calendars"]) if c["id"] == cal), None)
            if i is None:
                raise NotShared("not in the calendar list")
            if self.data["calendars"][i].get("primary"):
                raise ProviderError("Google Calendar: the primary calendar can't be removed from the list")
            del self.data["calendars"][i]
            if cal in COLLEAGUES:
                self.data["events"].pop(cal, None)
            self.data["v"] += 1
            self._save()

    def _colleague_week(self, who: str) -> List[dict]:
        """A colleague's repeating week as Google keeps series: Nina's events (each a weekly series, from a Monday long
        before now), or the weekly busy times of the others."""
        tz = zone(self.tz_name)
        base = date(2025, 1, 6)

        def at(day: date, h: float) -> dict:
            hh, mm = int(h), int(round((h - int(h)) * 60))
            return {"dateTime": datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).isoformat(),
                    "timeZone": self.tz_name}
        if who not in COLLEAGUES:
            return []
        out = []
        week = NINA_WEEK if who == NINA else [(wd, h0, h1, "Busy", "") for wd, h0, h1 in BUSY.get(who, [])]
        for i, (wd, h0, h1, title, where) in enumerate(week):
            d = base + timedelta(days=wd)
            eid = f"{who.split('.')[0]}{i}"
            e = {"kind": "calendar#event", "id": eid, "status": "confirmed", "summary": title,
                 "start": at(d, h0), "end": at(d, h1), "recurrence": ["RRULE:FREQ=WEEKLY"],
                 "organizer": {"email": who, "displayName": PEOPLE.get(who, "")},
                 "creator": {"email": who}, "iCalUID": f"{eid}@example.com", "updated": "2026-01-01T00:00:00.000Z",
                 "htmlLink": f"https://calendar.google.com/calendar/event?eid={eid}"}
            if where:
                e["location"] = where
            out.append(e)
        return out

    def _add_colleagues(self) -> None:
        """The work account's colleagues, added once (to a sample made before them too): Kai's free/busy calendar in
        its list, and last week's meeting with them all, so "Search for people" suggests them."""
        if self.me != ME or self.data.get("colleagues"):
            return
        with self._lock:
            tz = zone(self.tz_name)
            today, mon = self._days()
            if not any(c["id"] == KAI for c in self.data["calendars"]):
                self.data["calendars"].append(self._cal(KAI, "Kai Tanaka", SUBSCRIBED_COLORS[0], "freeBusyReader"))
                self.data["events"][KAI] = {}                # (its events can't be read: none)
            d = mon - timedelta(days=5)
            at = lambda h: {"dateTime": datetime(d.year, d.month, d.day, h, tzinfo=tz).isoformat(),  # noqa: E731
                            "timeZone": self.tz_name}
            evs = self.data["events"].setdefault(ME, {})
            if "crossteam" not in evs:
                evs["crossteam"] = self._bump({
                    "kind": "calendar#event", "id": "crossteam", "status": "confirmed", "summary": "Cross-team planning",
                    "start": at(14), "end": at(15), "location": "Room 2A", "iCalUID": "crossteam@google.com",
                    "organizer": {"email": ME, "self": True}, "creator": {"email": ME, "self": True},
                    "reminders": {"useDefault": True},
                    "htmlLink": "https://calendar.google.com/calendar/event?eid=crossteam",
                    "attendees": [_att(ME, organizer=True)] + [_att(p) for p in (NINA, OMAR, LUCIA, KAI)]})
            self.data["colleagues"] = 1
            self._save()

    # -- the made-up calendar

    def _maker(self, cals: List[dict]):
        """What the seeds build with: the events by calendar, and helpers that add a timed or an all-day event."""
        tz = zone(self.tz_name)
        events: Dict[str, Dict[str, dict]] = {c["id"]: {} for c in cals}
        v = [0]
        me = self.me

        def at(day: date, h: float) -> dict:
            hh, mm = int(h), int(round((h - int(h)) * 60))
            return {"dateTime": datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).isoformat(),
                    "timeZone": self.tz_name}

        def add(cal: str, eid: str, title: str, day: date, h0: float, h1: float, **more) -> dict:
            v[0] += 1
            e = {"kind": "calendar#event", "id": eid, "status": "confirmed", "summary": title,
                 "start": at(day, h0), "end": at(day, h1), "organizer": {"email": me, "self": True},
                 "creator": {"email": me, "self": True}, "reminders": {"useDefault": True},
                 "htmlLink": f"https://calendar.google.com/calendar/event?eid={eid}", "_v": v[0],
                 "iCalUID": f"{eid}@google.com", "updated": "2026-01-01T00:00:00.000Z", **more}
            events[cal][eid] = e
            return e

        def all_day(cal: str, eid: str, title: str, day: date, days: int = 1, **more) -> dict:
            v[0] += 1
            e = {"kind": "calendar#event", "id": eid, "status": "confirmed", "summary": title,
                 "start": {"date": day.isoformat()}, "end": {"date": (day + timedelta(days=days)).isoformat()},
                 "organizer": {"email": me, "self": True}, "transparency": "transparent",
                 "reminders": {"useDefault": False}, "_v": v[0], "iCalUID": f"{eid}@google.com",
                 "updated": "2026-01-01T00:00:00.000Z", **more}
            events[cal][eid] = e
            return e
        return events, at, add, all_day

    def _days(self):
        tz = zone(self.tz_name)
        today = datetime.fromtimestamp(time.time(), tz).date()
        return today, today - timedelta(days=today.weekday())

    def _cal(self, cid: str, summary: str, color: str, role: str = "owner", **more) -> dict:
        return {"id": cid, "summary": summary, "backgroundColor": color, "foregroundColor": "#ffffff", "selected": True,
                "accessRole": role, "defaultReminders": [], "timeZone": self.tz_name, **more}

    def _seed(self) -> dict:
        tz = zone(self.tz_name)
        today = datetime.fromtimestamp(time.time(), tz).date()
        mon = today - timedelta(days=today.weekday())
        cals = [
            {"id": ME, "summary": ME, "summaryOverride": "Alex Rivera", "backgroundColor": "#039be5",
             "foregroundColor": "#ffffff", "selected": True, "primary": True, "accessRole": "owner",
             "defaultReminders": [{"method": "popup", "minutes": 10}], "timeZone": self.tz_name},
            {"id": TEAM, "summary": "Product team", "backgroundColor": "#33b679", "foregroundColor": "#ffffff",
             "selected": True, "accessRole": "writer", "defaultReminders": [{"method": "popup", "minutes": 10}],
             "timeZone": self.tz_name},
            {"id": HOLIDAYS, "summary": "Holidays", "backgroundColor": "#0b8043", "foregroundColor": "#ffffff",
             "selected": True, "accessRole": "reader", "defaultReminders": [], "timeZone": self.tz_name},
        ]
        events, at, add, all_day = self._maker(cals)

        meet = {"hangoutLink": MEET, "conferenceData": {
            "conferenceSolution": {"name": "Google Meet", "key": {"type": "hangoutsMeet"}},
            "entryPoints": [{"entryPointType": "video", "uri": MEET, "label": "meet.google.com/kpd-wqrt-nzb"}],
            "conferenceId": "kpd-wqrt-nzb"}}
        team = ["maya.chen@example.com", "leo.park@example.com", "priya.natarajan@example.com",
                "sam.okafor@example.com"]

        # a series: every weekday, run by Maya; this week's Friday moved to 10:00
        st = add(ME, "standup", "Team standup", mon - timedelta(weeks=3), 9.5, 9.75,
                 recurrence=["RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"],
                 organizer={"email": "maya.chen@example.com", "displayName": "Maya Chen"},
                 attendees=[_att("maya.chen@example.com", organizer=True)] + [_att(p) for p in team[1:]] + [_att(ME)],
                 description="Yesterday, today, blockers. Keep it to 15 minutes.", **meet)
        fri = mon + timedelta(days=4)
        orig = at(fri, 9.5)
        ex = {k: json.loads(json.dumps(x)) for k, x in st.items() if k not in ("recurrence", "id", "_v")}
        stamp = datetime.fromisoformat(orig["dateTime"]).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
        ex.update({"id": f"standup_{stamp}", "recurringEventId": "standup", "originalStartTime": orig,
                   "start": at(fri, 10), "end": at(fri, 10.25), "_v": 900})
        events[ME][ex["id"]] = ex

        add(ME, "oneonone", "1:1 Maya / Alex", mon - timedelta(weeks=6) + timedelta(days=1), 14, 14.5,
            recurrence=["RRULE:FREQ=WEEKLY;BYDAY=TU"], attendees=[_att(ME, organizer=True),
                                                             _att("maya.chen@example.com")],
            description="Running notes: https://docs.example.com/alex-maya-1on1", **meet)
        add(TEAM, "planning", "Weekly planning", mon - timedelta(weeks=8), 11, 12,
            recurrence=["RRULE:FREQ=WEEKLY;BYDAY=MO"], attendees=[_att(ME, organizer=True)] + [_att(p) for p in team],
            description="Agenda:\n1. Last week's goals\n2. This week's priorities\n3. Risks", location="Room 2A",
            **meet)
        add(TEAM, "retro", "Sprint retro", mon - timedelta(weeks=4) + timedelta(days=3), 15, 16,
            recurrence=["RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TH"], attendees=[_att(ME)] + [_att(p) for p in team],
            organizer={"email": "leo.park@example.com", "displayName": "Leo Park"}, **meet)
        add(TEAM, "allhands", "All hands", mon - timedelta(weeks=8) + timedelta(days=3), 16.5, 17.5,
            recurrence=["RRULE:FREQ=MONTHLY;BYDAY=1TH"], location="Main hall",
            organizer={"email": "ana.souza@example.com", "displayName": "Ana Souza"},
            attendees=[_att(ME), _att("ana.souza@example.com", organizer=True)])

        # today: a back-to-back stretch, a conflict, a meeting with no agenda or link
        d = today
        add(ME, "review", "Design review: onboarding flow", d, 10, 11, location="Room 4B, 3rd floor",
            description="We'll walk through the new onboarding screens.\nFigma: https://figma.example.com/onboarding-v3\n"
                        "Come with one thing to keep and one to cut.",
            attendees=[_att(ME, organizer=True), _att("maya.chen@example.com"),
                       _att("leo.park@example.com", "tentative"), _att("priya.natarajan@example.com", "needsAction"),
                       _att("sam.okafor@example.com", "declined"), _att("jordan.lee@northwind.example")],
            guestsCanModify=False, guestsCanInviteOthers=True, **meet)
        add(ME, "northwind", "Customer call: Northwind", d, 11, 12,
            attendees=[_att(ME, organizer=True), _att("jordan.lee@northwind.example"),
                       _att("leo.park@example.com")],
            conferenceData={"conferenceSolution": {"name": "Zoom Meeting"},
                            "entryPoints": [{"entryPointType": "video", "uri": ZOOM, "label": ZOOM}]})
        add(ME, "lunch", "Lunch with Leo", d, 12, 13, location="Cafe Lumen, 12 Market St",
            attendees=[_att(ME, organizer=True), _att("leo.park@example.com")])
        add(ME, "roadmap", "Roadmap sync", d, 13, 14, attendees=[_att(ME), _att("priya.natarajan@example.com",
                                                                                organizer=True)],
            organizer={"email": "priya.natarajan@example.com", "displayName": "Priya Natarajan"},
            description="Q1 roadmap: what moves, what stays.", **meet)
        add(ME, "budget", "Budget check-in", d, 13.5, 14.25, attendees=[_att(ME, organizer=True),
                                                                         _att("ana.souza@example.com")], colorId="6")
        add(ME, "interview", "Interview: senior designer", d, 16, 17, attendees=[
            _att(ME), _att("sam.okafor@example.com", organizer=True)],
            organizer={"email": "sam.okafor@example.com", "displayName": "Sam Okafor"})
        add(ME, "focus", "Focus: write the spec", d + timedelta(days=1), 9, 11, transparency="transparent",
            colorId="5", reminders={"useDefault": False})

        # an invitation waiting for an answer
        tom = d + timedelta(days=1)
        add(ME, "qplanning", "Quarterly planning with Contoso", tom, 13, 14.5,
            organizer={"email": "theo.brandt@contoso.example", "displayName": "Theo Brandt"},
            attendees=[_att("theo.brandt@contoso.example", organizer=True), _att(ME, "needsAction"),
                       _att("maya.chen@example.com", "accepted")],
            description="Let's line up next quarter's milestones. Agenda to follow.",
            location="Contoso office, 400 Harbor Blvd", guestsCanSeeOtherGuests=True)
        add(ME, "hiring", "Hiring sync", d + timedelta(days=2), 15, 15.5,
            attendees=[_att(ME, organizer=True), _att("sam.okafor@example.com")])
        add(ME, "vendor", "Vendor demo: Fabrikam", d + timedelta(days=3), 10, 11,
            attendees=[_att(ME), _att("leo.park@example.com", organizer=True)],
            organizer={"email": "leo.park@example.com", "displayName": "Leo Park"}, location="Room 1C")
        add(ME, "mentor", "Coffee with Ana", d - timedelta(days=1), 15, 15.5, location="Cafe Lumen, 12 Market St",
            attendees=[_att(ME, organizer=True), _att("ana.souza@example.com")])
        add(ME, "launch", "Launch readiness", d - timedelta(days=2), 13, 14, attendees=[_att(ME)] + [_att(p) for p in team],
            organizer={"email": "priya.natarajan@example.com", "displayName": "Priya Natarajan"}, **meet)
        add(ME, "board", "Board prep", mon + timedelta(days=9), 14, 15.5,
            attendees=[_att(ME, organizer=True), _att("ana.souza@example.com")],
            description="Slides: https://docs.example.com/board-deck")
        add(ME, "research", "User research readout", mon + timedelta(days=10), 11, 12,
            attendees=[_att(ME)] + [_att(p) for p in team],
            organizer={"email": "priya.natarajan@example.com", "displayName": "Priya Natarajan"}, **meet)
        add(ME, "q-review", "Quarterly business review", mon - timedelta(days=5), 10, 12,
            attendees=[_att(ME)] + [_att(p) for p in team], location="Room 4B, 3rd floor",
            organizer={"email": "ana.souza@example.com", "displayName": "Ana Souza"})

        # all-day and several days
        all_day(TEAM, "offsite", "Team offsite", mon + timedelta(days=8), 2, location="Redwood Lodge",
                description="Two days of planning. Bus leaves at 8:00.")
        all_day(HOLIDAYS, "holiday", "Company holiday", mon + timedelta(days=11),
                organizer={"email": HOLIDAYS, "displayName": "Holidays"})
        all_day(ME, "ooo", "Out of office", mon - timedelta(days=3), 1, eventType="outOfOffice")

        # a dinner both accounts have: the work account invited the personal one
        add(ME, "teamdinner", "Team dinner", d + timedelta(days=2), 19, 21, **_dinner(ME))
        return {"v": 1000, "calendars": cals, "events": events}

    def _seed_personal(self) -> dict:
        """The personal account: the gym, the dentist, a school pickup that clashes with a work interview, a dinner
        with friends, a birthday, a running club's calendar (not shown), and the work team's dinner it was invited
        to. A work sample made before had the gym and the dentist in its own "Personal" calendar: not twice."""
        today, mon = self._days()
        d = today
        cals = [
            self._cal(HOME, HOME, "#33b679", primary=True, summaryOverride="Alex Rivera",
                      defaultReminders=[{"method": "popup", "minutes": 15}]),
            self._cal(FAMILY, "Family", "#e67c73", "writer"),
            self._cal(RUNNING, "Running club", "#f4511e", "reader", selected=False),
        ]
        events, at, add, all_day = self._maker(cals)
        before = False
        try:
            with open(os.path.join(self.folder, FILE), encoding="utf-8") as f:
                before = PERSONAL in (json.load(f).get("events") or {})
        except (OSError, ValueError):
            before = False
        if not before:
            add(HOME, "p-gym", "Gym", mon - timedelta(weeks=10), 7, 8,
                recurrence=["RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR"], location="Harbor Fitness, 210 Pier Ave",
                reminders={"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]})
            add(HOME, "p-dentist", "Dentist", d + timedelta(days=2), 8, 8.75, location="Bright Smile Dental, 88 Oak St",
                reminders={"useDefault": False, "overrides": [{"method": "popup", "minutes": 60}]})
            add(HOME, "p-dinner", "Dinner with Sam and Jo", mon + timedelta(days=5), 19, 21,
                location="Olive & Ash, 5 Elm St")
            all_day(FAMILY, "p-bday", "Jo's birthday", mon + timedelta(days=2), recurrence=["RRULE:FREQ=YEARLY"])
        add(RUNNING, "p-longrun", "Saturday long run", mon - timedelta(weeks=4) + timedelta(days=5), 8, 9.5,
            recurrence=["RRULE:FREQ=WEEKLY;BYDAY=SA"], location="Lakeside trailhead",
            organizer={"email": RUNNING, "displayName": "Running club"})
        # a clash with work: today's interview is 16:00 - 17:00
        add(FAMILY, "p-pickup", "School pickup", d, 16, 16.75, location="Maple Street School",
            attendees=[_att(HOME, me=HOME, organizer=True), _att("jo.rivera@personal.example", me=HOME)])
        add(HOME, "teamdinner", "Team dinner", d + timedelta(days=2), 19, 21, **_dinner(HOME))
        return {"v": 1000, "calendars": cals, "events": events}

    def _seed_studio(self) -> dict:
        """A third account, added from the panel: a side project's few events."""
        today, mon = self._days()
        cals = [self._cal(STUDIO, STUDIO, "#f6bf26", primary=True, summaryOverride="Alex Rivera")]
        events, at, add, all_day = self._maker(cals)
        add(STUDIO, "st-sync", "Studio sync", today + timedelta(days=1), 18, 18.5,
            attendees=[_att(STUDIO, me=STUDIO, organizer=True), _att("ana.souza@example.com", me=STUDIO)])
        add(STUDIO, "st-print", "Print run review", today + timedelta(days=3), 17.5, 18.5, location="Studio 4")
        return {"v": 1000, "calendars": cals, "events": events}


def _dinner(me: str) -> dict:
    """The team dinner, as it is in each account's calendar: the work account organizes it, the personal account is
    invited -- one event (one iCalUID) in both."""
    org = {"email": ME, "displayName": "Alex Rivera", **({"self": True} if me == ME else {})}
    return {"iCalUID": "teamdinner@google.com", "organizer": org, "location": "Olive & Ash, 5 Elm St",
            "description": "End-of-quarter team dinner. Partners welcome.",
            "attendees": [_att(ME, me=me, organizer=True), _att(HOME, me=me), _att("maya.chen@example.com", me=me),
                          _att("leo.park@example.com", "tentative", me=me)]}
