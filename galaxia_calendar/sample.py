"""A made-up calendar, rich enough to show every feature (GALAXIA_CALENDAR_PROVIDER=sample): for trying the app on a
scratch platform and for its browser tests. Its people and places are invented (example.com and the like). Its
events are placed around "now" when it is first made -- this week's meetings, a series with a changed occurrence, a
conflict, a back-to-back stretch, an invitation waiting for an answer, all-day and multi-day events -- and kept in the
app's data folder (sample.json), so what the user changes in it stays."""

import json
import os
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from galaxia_calendar import recur
from galaxia_calendar.providers import Provider, ProviderError, SyncReset
from galaxia_calendar.times import UTC, local_zone_name, moment, ms, zone

FILE = "sample.json"
ME = "alex.rivera@example.com"
PEOPLE = {
    ME: "Alex Rivera",
    "maya.chen@example.com": "Maya Chen",
    "leo.park@example.com": "Leo Park",
    "priya.natarajan@example.com": "Priya Natarajan",
    "sam.okafor@example.com": "Sam Okafor",
    "ana.souza@example.com": "Ana Souza",
    "jordan.lee@northwind.example": "Jordan Lee",
    "theo.brandt@contoso.example": "Theo Brandt",
}
TEAM = "team.product@group.example.com"
PERSONAL = "personal.alex@group.example.com"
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
}


def _att(email: str, status: str = "accepted", **more) -> dict:
    a = {"email": email, "displayName": PEOPLE.get(email, ""), "responseStatus": status, **more}
    if email == ME:
        a["self"] = True
    return a


class Sample(Provider):
    name = "sample"

    def __init__(self, folder: str):
        self.path = os.path.join(folder, FILE)
        self._lock = threading.RLock()
        self.tz_name = local_zone_name() or "UTC"
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = self._seed()
            self._save()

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
        return {"email": ME, "name": PEOPLE[ME], "timezone": self.tz_name, "week_start": 0}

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
            e["organizer"] = e.get("organizer") or {"email": ME, "self": True}
            e["creator"] = {"email": ME, "self": True}
            e["htmlLink"] = f"https://calendar.google.com/calendar/event?eid={e['id']}"
            if e.get("attendees") and not any(a.get("email") == ME for a in e["attendees"]):
                e["attendees"] = [_att(ME, organizer=True)] + list(e["attendees"])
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
                if who not in PEOPLE and who not in self.data["events"]:
                    out[who] = {"busy": [], "error": "not shared"}
                    continue
                busy = []
                for cal, evs in self.data["events"].items():
                    for e in evs.values():
                        if e.get("status") == "cancelled" or e.get("transparency") == "transparent":
                            continue
                        mine = cal == who or (who == ME and cal in (ME, PERSONAL))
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

    # -- the made-up calendar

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
            {"id": PERSONAL, "summary": "Personal", "backgroundColor": "#8e24aa", "foregroundColor": "#ffffff",
             "selected": True, "accessRole": "owner", "defaultReminders": [], "timeZone": self.tz_name},
            {"id": HOLIDAYS, "summary": "Holidays", "backgroundColor": "#0b8043", "foregroundColor": "#ffffff",
             "selected": True, "accessRole": "reader", "defaultReminders": [], "timeZone": self.tz_name},
            {"id": RUNNING, "summary": "Running club", "backgroundColor": "#f4511e", "foregroundColor": "#ffffff",
             "selected": False, "accessRole": "reader", "defaultReminders": [], "timeZone": self.tz_name},
        ]
        events: Dict[str, Dict[str, dict]] = {c["id"]: {} for c in cals}
        v = [0]

        def at(day: date, h: float) -> dict:
            hh, mm = int(h), int(round((h - int(h)) * 60))
            return {"dateTime": datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz).isoformat(),
                    "timeZone": self.tz_name}

        def add(cal: str, eid: str, title: str, day: date, h0: float, h1: float, **more) -> dict:
            v[0] += 1
            e = {"kind": "calendar#event", "id": eid, "status": "confirmed", "summary": title,
                 "start": at(day, h0), "end": at(day, h1), "organizer": {"email": ME, "self": True},
                 "creator": {"email": ME, "self": True}, "reminders": {"useDefault": True},
                 "htmlLink": f"https://calendar.google.com/calendar/event?eid={eid}", "_v": v[0],
                 "updated": "2026-01-01T00:00:00.000Z", **more}
            events[cal][eid] = e
            return e

        def all_day(cal: str, eid: str, title: str, day: date, days: int = 1, **more) -> dict:
            v[0] += 1
            e = {"kind": "calendar#event", "id": eid, "status": "confirmed", "summary": title,
                 "start": {"date": day.isoformat()}, "end": {"date": (day + timedelta(days=days)).isoformat()},
                 "organizer": {"email": ME, "self": True}, "transparency": "transparent",
                 "reminders": {"useDefault": False}, "_v": v[0], "updated": "2026-01-01T00:00:00.000Z", **more}
            events[cal][eid] = e
            return e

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
        add(PERSONAL, "gym", "Gym", mon - timedelta(weeks=10), 7, 8,
            recurrence=["RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR"], location="Harbor Fitness, 210 Pier Ave",
            reminders={"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]})
        add(RUNNING, "longrun", "Saturday long run", mon - timedelta(weeks=4) + timedelta(days=5), 8, 9.5,
            recurrence=["RRULE:FREQ=WEEKLY;BYDAY=SA"], location="Lakeside trailhead",
            organizer={"email": RUNNING, "displayName": "Running club"})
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
        add(PERSONAL, "dentist", "Dentist", d + timedelta(days=2), 8, 8.75, location="Bright Smile Dental, 88 Oak St",
            reminders={"useDefault": False, "overrides": [{"method": "popup", "minutes": 60}]})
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
        add(PERSONAL, "dinner", "Dinner with Sam and Jo", mon + timedelta(days=5), 19, 21,
            location="Olive & Ash, 5 Elm St")
        add(ME, "q-review", "Quarterly business review", mon - timedelta(days=5), 10, 12,
            attendees=[_att(ME)] + [_att(p) for p in team], location="Room 4B, 3rd floor",
            organizer={"email": "ana.souza@example.com", "displayName": "Ana Souza"})

        # all-day and several days
        all_day(TEAM, "offsite", "Team offsite", mon + timedelta(days=8), 2, location="Redwood Lodge",
                description="Two days of planning. Bus leaves at 8:00.")
        all_day(HOLIDAYS, "holiday", "Company holiday", mon + timedelta(days=11),
                organizer={"email": HOLIDAYS, "displayName": "Holidays"})
        all_day(PERSONAL, "bday", "Maya's birthday", mon + timedelta(days=2),
                recurrence=["RRULE:FREQ=YEARLY"])
        all_day(ME, "ooo", "Out of office", mon - timedelta(days=3), 1, eventType="outOfOffice")
        return {"v": 1000, "calendars": cals, "events": events}
