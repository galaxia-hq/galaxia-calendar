"""Calendar's Python tests: the recurrence rules, the cache, the Google provider and sign-in against a fake Google
(fake_google.py: OAuth's token endpoint and the Calendar API over HTTP, in this process -- never Google's servers), the
sample calendar, and the backend through galaxia_app's FakeGalaxia: its routes, every tool, the agents' proposals
(proposed -> the user accepts, edits or discards -> the agent told), its own agent's asks, reminders, invitations and
what agents are told of changes made by others."""
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from urllib.request import urlopen
from zoneinfo import ZoneInfo

from galaxia_app.manifest import load
from galaxia_app.testing import FakeGalaxia

from fake_google import ME, TEAM, FakeGoogle
from galaxia_calendar import backend as be
from galaxia_calendar import assist, recur
from galaxia_calendar.google import Google, credentials_of
from galaxia_calendar.oauth import ClientError, SignIn, check_client
from galaxia_calendar.providers import AuthError, OfflineError, SyncReset
from galaxia_calendar.sample import Sample
from galaxia_calendar.store import Store
from galaxia_calendar.times import UTC, ms

FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NY = ZoneInfo("America/New_York")


def until(fn, seconds=10.0):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return fn()


def at(day: date, h: float, tz=NY) -> str:
    return datetime(day.year, day.month, day.day, int(h), int(round((h % 1) * 60)), tzinfo=tz).isoformat()


class ManifestTest(unittest.TestCase):
    def test_it_loads_with_its_tools_messages_and_capabilities(self):
        m = load(FOLDER)
        self.assertEqual((m.name, m.label, m.access), ("calendar", "Calendar", "task"))
        self.assertEqual([t.name for t in m.tools], ["list", "event", "free", "propose", "note"])
        self.assertTrue(m.capabilities.message_agents and m.capabilities.notify and m.capabilities.context)
        self.assertEqual({x.kind for x in m.messages}, {"quick_add", "find_time", "brief", "prep"})
        self.assertEqual([lk.form for lk in m.links], ["event/<id>", "day/<day>", "week/<day>"])


class RecurTest(unittest.TestCase):
    def series(self, rule, start="2026-01-05T09:30:00", end="2026-01-05T10:00:00", tz="America/New_York", more=()):
        return {"id": "s1", "start": {"dateTime": start, "timeZone": tz}, "end": {"dateTime": end, "timeZone": tz},
                "recurrence": [f"RRULE:{rule}", *more]}

    def days(self, e, a="2026-01-01", b="2026-03-01"):
        t0 = datetime.fromisoformat(a).replace(tzinfo=NY)
        t1 = datetime.fromisoformat(b).replace(tzinfo=NY)
        return [s.astimezone(NY).strftime("%Y-%m-%d %H:%M") for _, s, _ in recur.expand(e, t0, t1, NY)]

    def test_weekdays_keep_their_wall_time_across_the_clock_change(self):
        got = self.days(self.series("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"), "2026-03-06", "2026-03-11")
        self.assertEqual(got, ["2026-03-06 09:30", "2026-03-09 09:30", "2026-03-10 09:30"])

    def test_monthly_by_nth_and_last_weekday_count_and_until(self):
        self.assertEqual(self.days(self.series("FREQ=MONTHLY;BYDAY=2TU"), "2026-01-01", "2026-04-01"),
                         ["2026-01-13 09:30", "2026-02-10 09:30", "2026-03-10 09:30"])
        self.assertEqual(self.days(self.series("FREQ=MONTHLY;BYDAY=-1FR"), "2026-01-01", "2026-03-01"),
                         ["2026-01-30 09:30", "2026-02-27 09:30"])
        self.assertEqual(len(self.days(self.series("FREQ=DAILY;COUNT=3"))), 3)
        self.assertEqual(self.days(self.series("FREQ=WEEKLY;UNTIL=20260113T000000Z")),
                         ["2026-01-05 09:30", "2026-01-12 09:30"])

    def test_every_other_week_exdate_and_instance_ids(self):
        e = self.series("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO", more=("EXDATE;TZID=America/New_York:20260119T093000",))
        self.assertEqual(self.days(e, "2026-01-01", "2026-02-10"), ["2026-01-05 09:30", "2026-02-02 09:30"])
        iid = recur.expand(e, datetime(2026, 1, 1, tzinfo=NY), datetime(2026, 1, 6, tzinfo=NY), NY)[0][0]
        self.assertEqual(iid, "s1_20260105T143000Z")              # Google's: the original start in UTC

    def test_all_day_yearly_and_describe_and_until_before(self):
        e = {"id": "b", "start": {"date": "2025-03-03"}, "end": {"date": "2025-03-04"}, "recurrence": ["RRULE:FREQ=YEARLY"]}
        got = recur.expand(e, datetime(2026, 1, 1, tzinfo=NY), datetime(2027, 12, 31, tzinfo=NY), NY)
        self.assertEqual([i for i, _, _ in got], ["b_20260303", "b_20270303"])
        self.assertEqual(recur.describe(self.series("FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")), "Every weekday")
        self.assertEqual(recur.describe(self.series("FREQ=MONTHLY;BYDAY=2TU")), "Monthly on the second Tuesday")
        self.assertEqual(recur.describe(self.series("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO;COUNT=4")),
                         "Every 2 weeks on Monday, 4 times")
        cut = recur.until_before(self.series("FREQ=DAILY;COUNT=10"), datetime(2026, 1, 8, 9, 30, tzinfo=NY))
        self.assertEqual(cut, ["RRULE:FREQ=DAILY;UNTIL=20260108T142959Z"])


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.s = Store(os.path.join(self.dir, "c.db"))
        self.addCleanup(self.s.close)

    def test_events_kept_by_span_series_apart_cancelled_removed(self):
        spans = lambda e: (e["a"], e["b"])  # noqa: E731
        self.s.put_events("c", [{"id": "x", "a": 10, "b": 20}, {"id": "y", "a": 30, "b": 40, "recurrence": ["RRULE:FREQ=DAILY"]}], spans)
        self.assertEqual([e["id"] for _, e in self.s.singles(["c"], 0, 25)], ["x"])
        self.assertEqual([e["id"] for _, e in self.s.series(["c"], 100)], ["y"])
        self.s.put_events("c", [{"id": "x", "status": "cancelled", "a": 0, "b": 0}], spans)
        self.assertIsNone(self.s.event("c", "x"))

    def test_proposals_asks_notes_and_marks(self):
        p = self.s.add_proposal({"action": "create"}, "a1")
        self.assertEqual(self.s.proposals()[0]["id"], p["id"])
        self.s.set_proposal(p["id"], status="discarded")
        self.assertEqual(self.s.proposals(), [])
        a = self.s.add_ask("brief", {"day": "2026-01-01"})
        self.assertEqual(self.s.asks()[0]["id"], a["id"])
        self.s.put_note("brief:2026-01-01", "brief", {"text": "- busy"})
        self.assertEqual(self.s.note("brief:2026-01-01")["text"], "- busy")
        self.assertTrue(self.s.mark("k"))
        self.assertFalse(self.s.mark("k"))


class GoogleTest(unittest.TestCase):
    """The provider itself against the fake: requests, sync tokens, refresh, revoked sign-in, offline."""

    def setUp(self):
        self.g = FakeGoogle().start()
        self.addCleanup(self.g.stop)
        self.kept = []
        self.pv = Google(credentials_of(self.g.saved()), on_token=self.kept.append, base=f"{self.g.origin}/calendar/v3")
        self.addCleanup(self.pv.close)

    def test_account_calendars_and_changes_by_token(self):
        self.assertEqual(self.pv.account()["email"], ME)
        self.assertEqual([c["id"] for c in self.pv.calendars()], [ME, TEAM])
        self.g.add(ME, {"id": "e1", "summary": "Plan", "start": {"dateTime": "2026-01-05T15:00:00Z"},
                        "end": {"dateTime": "2026-01-05T16:00:00Z"}})
        items, tok = self.pv.changes(ME, None, 0)
        self.assertEqual([e["id"] for e in items], ["e1"])
        self.assertEqual(self.pv.changes(ME, tok, 0)[0], [])
        self.g.change(ME, "e1", summary="Plan v2")
        self.assertEqual([e["summary"] for e in self.pv.changes(ME, tok, 0)[0]], ["Plan v2"])
        with self.assertRaises(SyncReset):
            self.pv.changes(ME, "gone", 0)

    def test_an_expired_token_is_refreshed_and_kept(self):
        self.g.expire_tokens()
        self.assertEqual(len(self.pv.calendars()), 2)
        self.assertEqual(len(self.kept), 1)                     # the new token handed back to be saved

    def test_a_revoked_sign_in_says_to_sign_in_again(self):
        self.g.revoke()
        with self.assertRaises(AuthError) as got:
            self.pv.calendars()
        self.assertIn("sign in again", str(got.exception))

    def test_offline(self):
        self.g.offline = True
        with self.assertRaises(OfflineError):
            self.pv.calendars()

    def test_writes_and_freebusy(self):
        e = self.pv.insert(ME, {"summary": "Sync", "start": {"dateTime": "2026-01-05T15:00:00Z"},
                                "end": {"dateTime": "2026-01-05T16:00:00Z"},
                                "conferenceData": {"createRequest": {"requestId": "r"}}}, True, True)
        self.assertTrue(e["hangoutLink"].startswith("https://meet.google.com/"))
        self.assertEqual(self.pv.patch(ME, e["id"], {"summary": "Sync 2"})["summary"], "Sync 2")
        self.pv.delete(ME, e["id"])
        self.assertEqual(self.g.events[ME][e["id"]]["status"], "cancelled")
        self.g.busy["ana@example.com"] = [("2026-01-05T15:00:00Z", "2026-01-05T16:00:00Z")]
        got = self.pv.freebusy([ME, "ana@example.com", "nobody@example.com"], 0, 2 ** 41)
        self.assertEqual(len(got["ana@example.com"]["busy"]), 1)
        self.assertEqual(got["nobody@example.com"]["error"], "not found")


class SignInTest(unittest.TestCase):
    """The installed-app flow: PKCE, a loopback listener, the code exchanged for a refresh token."""

    def setUp(self):
        self.g = FakeGoogle().start()
        self.addCleanup(self.g.stop)
        os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")   # (the fake's token endpoint is plain http)

    def sign_in(self):
        done = []
        s = SignIn(check_client(self.g.client()), ["https://www.googleapis.com/auth/calendar"],
                   lambda saved, err: done.append((saved, err)))
        url = s.start()
        self.addCleanup(s.cancel)
        return s, url, done

    def test_the_loopback_takes_the_code_and_keeps_a_refresh_token(self):
        s, url, done = self.sign_in()
        q = self.g.consent(url)
        self.assertTrue(q["redirect_uri"].startswith("http://127.0.0.1:"))
        self.assertTrue(q["code_challenge"])                    # PKCE
        self.assertEqual(q["access_type"], "offline")
        page = urlopen(f"{q['redirect_uri']}?state={q['state']}&code={q['code']}").read().decode()
        self.assertIn("Calendar is connected", page)
        self.assertTrue(until(lambda: done))
        saved, err = done[0]
        self.assertEqual((err, saved["refresh_token"]), ("", "rt-good"))

    def test_a_wrong_state_and_a_refusal(self):
        s, url, done = self.sign_in()
        q = self.g.consent(url)
        page = urlopen(f"{q['redirect_uri']}?state=forged&code={q['code']}").read().decode()
        self.assertIn("link doesn&#x27;t match", page)
        self.assertEqual(done, [])
        urlopen(f"{q['redirect_uri']}?error=access_denied").read()
        self.assertTrue(until(lambda: done))
        self.assertEqual(done[0], (None, "You didn't allow access."))

    def test_the_client_json_is_checked(self):
        with self.assertRaises(ClientError):
            check_client({"web": {"client_id": "x"}})
        with self.assertRaises(ClientError):
            check_client({"installed": {"client_id": "x"}})


class SampleTest(unittest.TestCase):
    def test_rich_enough_to_show_every_feature_and_kept_across_starts(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        s = Sample(d)
        evs = {cal: s.changes(cal, None, 0)[0] for cal in [c["id"] for c in s.calendars()]}
        flat = [e for v in evs.values() for e in v]
        self.assertTrue(any(e.get("recurrence") for e in flat))
        self.assertTrue(any(e.get("recurringEventId") for e in flat))            # a changed occurrence
        self.assertTrue(any("date" in e["start"] for e in flat))                   # all day
        self.assertTrue(any(a.get("self") and a["responseStatus"] == "needsAction"
                            for e in flat for a in e.get("attendees") or []))      # an invitation
        self.assertFalse(next(c for c in s.calendars() if c["summary"] == "Running club")["selected"])
        made = s.insert(s.calendars()[0]["id"], {"summary": "Mine", "start": {"date": "2026-01-01"}, "end": {"date": "2026-01-02"}})
        self.assertIn(made["id"], [e["id"] for e in Sample(d).changes(s.calendars()[0]["id"], None, 0)[0]])


class Host:
    """The backend on FakeGalaxia, against the fake Google (GALAXIA_CALENDAR_GOOGLE), signed in already: its instance
    open, agent c1 attached, a panel open."""

    def __init__(self, test, sample=False):
        self.g = FakeGoogle().start()
        test.addCleanup(self.g.stop)
        today = datetime.now(NY).date()
        self.today = today
        self.g.add(ME, {"id": "review", "summary": "Design review", "start": {"dateTime": at(today, 15)},
                        "end": {"dateTime": at(today, 16)}, "organizer": {"email": ME, "self": True},
                        "attendees": [{"email": ME, "self": True, "organizer": True, "responseStatus": "accepted"},
                                      {"email": "ana@example.com", "displayName": "Ana Lima", "responseStatus": "tentative"}],
                        "hangoutLink": "https://meet.google.com/xyz-abcd-efg", "description": "Agenda: screens",
                        "reminders": {"useDefault": True}})
        self.g.add(ME, {"id": "standup", "summary": "Standup", "start": {"dateTime": at(today - timedelta(days=14), 9.5), "timeZone": "America/New_York"},
                        "end": {"dateTime": at(today - timedelta(days=14), 9.75), "timeZone": "America/New_York"},
                        "recurrence": ["RRULE:FREQ=DAILY"], "organizer": {"email": ME, "self": True}})
        self.g.add(ME, {"id": "invite", "summary": "Vendor pitch", "start": {"dateTime": at(today + timedelta(days=1), 11)},
                        "end": {"dateTime": at(today + timedelta(days=1), 12)},
                        "organizer": {"email": "ben@vendor.example", "displayName": "Ben Ortiz"},
                        "attendees": [{"email": "ben@vendor.example", "organizer": True, "responseStatus": "accepted"},
                                      {"email": ME, "self": True, "responseStatus": "needsAction"}]})
        self.g.add(TEAM, {"id": "offsite", "summary": "Offsite", "start": {"date": (today + timedelta(days=3)).isoformat()},
                          "end": {"date": (today + timedelta(days=5)).isoformat()}})
        self.data = tempfile.mkdtemp(prefix="cal-data-")
        test.addCleanup(shutil.rmtree, self.data, True)
        with open(os.path.join(self.data, "credentials.json"), "w") as f:
            json.dump(self.g.saved(), f)
        env = mock.patch.dict(os.environ, {"GALAXIA_CALENDAR_GOOGLE": self.g.origin, "GALAXIA_CALENDAR_PROVIDER": "",
                                           "GALAXIA_CALENDAR_AGENTS": "", "OAUTHLIB_INSECURE_TRANSPORT": "1"})
        env.start()
        test.addCleanup(env.stop)
        made = []
        self.fake = FakeGalaxia(lambda g: made.append(be.setup(g)), folder=FOLDER, data=self.data)
        self.app = made[0]
        test.addCleanup(self.close)
        self.inst = self.fake.open()
        self.fake.attach(self.inst, "c1")
        self.panel = self.fake.panel_open(self.inst)
        test.assertTrue(until(lambda: self.app.status == "connected"), (self.app.status, self.app.error))

    def close(self):
        self.app.stop()
        self.fake.close()

    def get(self, path, **q):
        status, body = self.fake.json(self.inst, "GET", path, query={k: str(v) for k, v in q.items()})
        assert status == 200, (status, body)
        return body

    def post(self, path, body=None, ok=True):
        status, got = self.fake.json(self.inst, "POST", path, body or {}, panel=self.panel)
        if ok:
            assert status == 200, (status, got)
        return got if ok else (status, got)

    def tool(self, name, args, caller="c1"):
        return self.fake.text(self.inst, name, args, caller)

    def told(self, channel="c1"):
        return [r["payload"]["text"] for r in self.fake.platform.rows
                if r["type"] == "context_stream" and r["properties"].get("channel") == channel]

    def calls(self, name):
        return [a for c, a in self.fake.platform.calls if c == name]


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.h = Host(self)
        self.today = self.h.today

    def range(self, days=7):
        a = datetime(self.today.year, self.today.month, self.today.day, tzinfo=NY)
        return ms(a - timedelta(days=1)), ms(a + timedelta(days=days))

    def test_state_and_a_week_of_occurrences(self):
        st = self.h.get("state")
        self.assertEqual((st["setup"]["status"], st["setup"]["account"], st["tz"]), ("connected", ME, "America/New_York"))
        self.assertEqual([c["name"] for c in st["calendars"]], ["Dana Reyes", "Team"])
        self.assertEqual([o["title"] for o in st["invitations"]], ["Vendor pitch"])
        a, b = self.range()
        evs = self.h.get("events", start=a, end=b)["events"]
        titles = [o["title"] for o in evs]
        self.assertEqual(titles.count("Standup"), 8)                       # a daily series, expanded
        review = next(o for o in evs if o["title"] == "Design review")
        self.assertEqual((review["video"]["kind"], review["rsvp"]), ("meet", "accepted"))
        self.assertTrue(next(o for o in evs if o["title"] == "Offsite")["all_day"])

    def test_list_event_and_free_tools(self):
        text = self.h.tool("list", {})
        self.assertIn("The user's Calendar panel", text)
        self.assertIn("Design review", text)
        self.assertIn("[event review]", text)
        self.assertIn("Ana Lima", self.h.tool("event", {"id": "review"}))
        self.assertIn("Vendor pitch", self.h.tool("list", {"query": "vendor"}))
        self.g_busy()
        free = self.h.tool("free", {"duration": 30, "guests": ["ana@example.com"],
                                    "start": (self.today + timedelta(days=7)).isoformat(),
                                    "end": (self.today + timedelta(days=8)).isoformat()})
        self.assertIn("Open 30-minute times", free)
        self.assertNotIn("9:00 AM - 9:30 AM", free.split("\n")[1])         # standup at 9:30, Ana busy 9-12

    def g_busy(self):
        d = self.today + timedelta(days=7)
        self.h.g.busy["ana@example.com"] = [(at(d, 9), at(d, 12))]

    def test_view_told_to_agents_after_it_settles_and_open_names_it(self):
        with mock.patch.object(assist, "VIEW_SETTLE", 0.05):
            self.h.post("view", {"view": "week", "date": self.today.isoformat(), "event": "review"})
            self.assertTrue(until(lambda: any("The user opened the event \"Design review\"" in t for t in self.h.told())))
        self.h.fake.platform.panels[self.h.inst.id] = 1
        self.assertIn("Agenda: screens", self.h.tool("event", {"id": "open"}))

    def test_proposal_accepted_creates_and_tells_the_agent(self):
        got = self.h.tool("propose", {"action": "create", "title": "Lunch with Ana", "start": at(self.today + timedelta(days=2), 12.5),
                                      "guests": ["Ana Lima"], "video": True, "why": "you asked"})
        self.assertIn("Nothing was written", got)
        self.assertEqual(len([e for e in self.h.g.events[ME].values() if e.get("summary") == "Lunch with Ana"]), 0)
        (p,) = self.h.get("state")["proposals"]
        self.assertEqual(p["fields"]["attendees"], [{"email": "ana@example.com"}])
        self.h.post("proposal", {"id": p["id"], "action": "accept"})
        made = [e for e in self.h.g.events[ME].values() if e.get("summary") == "Lunch with Ana"]
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0]["attendees"][0]["email"], "ana@example.com")
        self.assertTrue(made[0]["hangoutLink"])
        self.assertTrue(any("accepted your Calendar proposal" in t for t in self.h.told()))
        self.assertEqual([e["outcome"] for e in self.h.fake.events("calendar.settled")], ["accepted"])

    def test_proposal_discarded_and_edited_are_told(self):
        self.h.tool("propose", {"action": "change", "event": "review", "start": at(self.today, 17), "why": "clash"})
        (p,) = self.h.get("state")["proposals"]
        self.h.post("proposal", {"id": p["id"], "action": "discard"})
        self.assertTrue(any("declined your Calendar proposal" in t for t in self.h.told()))
        self.assertEqual(self.h.g.events[ME]["review"]["start"]["dateTime"], at(self.today, 15))
        self.h.tool("propose", {"action": "create", "title": "Focus", "start": at(self.today + timedelta(days=1), 14)})
        (p,) = self.h.get("state")["proposals"]
        self.h.post("create", {"cal": ME, "proposal": p["id"], "changed": True,
                               "event": {"title": "Deep focus", "start": at(self.today + timedelta(days=1), 15),
                                         "end": at(self.today + timedelta(days=1), 16)}})
        self.assertTrue(any("changed your Calendar proposal" in t and "Deep focus" in t for t in self.h.told()))

    def test_rsvp_and_delete_proposals_and_never_a_write_before_accept(self):
        self.h.tool("propose", {"action": "rsvp", "event": "invite", "response": "no"})
        self.h.tool("propose", {"action": "delete", "event": "review"})
        props = self.h.get("state")["proposals"]
        self.assertEqual([p["action"] for p in props], ["rsvp", "delete"])
        self.assertEqual([c for c in self.h.g.calls if c[0] != "GET"], [])
        for p in props:
            self.h.post("proposal", {"id": p["id"], "action": "accept"})
        me = next(a for a in self.h.g.events[ME]["invite"]["attendees"] if a.get("self"))
        self.assertEqual(me["responseStatus"], "declined")
        self.assertEqual(self.h.g.events[ME]["review"]["status"], "cancelled")

    def test_a_series_changed_this_following_all(self):
        a, b = self.range(4)
        occ = [o for o in self.h.get("events", start=a, end=b)["events"] if o["title"] == "Standup"]
        one, later = occ[1], occ[3]
        self.h.post("update", {"id": one["id"], "scope": "this", "event": {"title": "Standup (short)"}})
        self.assertEqual(self.h.g.events[ME][one["id"]]["summary"], "Standup (short)")       # an exception
        self.h.post("update", {"id": later["id"], "scope": "following",
                               "event": {"start": later["start"] + 1800000, "end": later["end"] + 1800000}})
        self.assertIn("UNTIL=", self.h.g.events[ME]["standup"]["recurrence"][0])
        new = [e for e in self.h.g.events[ME].values() if e.get("recurrence") and e["id"] != "standup"]
        self.assertEqual(len(new), 1)
        self.assertTrue(new[0]["start"]["dateTime"].startswith(at(self.today + timedelta(days=2), 10)[:16]))
        self.h.post("update", {"id": occ[0]["id"], "scope": "all", "event": {"location": "Room 2"}})
        self.assertEqual(self.h.g.events[ME]["standup"]["location"], "Room 2")

    def test_delete_waits_for_undo_then_deletes(self):
        with mock.patch("galaxia_calendar.core.UNDO_WAIT", 0.2):
            pass
        got = self.h.post("delete", {"id": "review", "scope": "this"})
        self.assertTrue(self.h.post("undo_delete", {"pending": got["pending"]})["undone"])
        self.assertEqual(self.h.g.events[ME]["review"]["status"], "confirmed")
        self.h.post("delete", {"id": "review", "scope": "this", "now": True})
        self.assertEqual(self.h.g.events[ME]["review"]["status"], "cancelled")

    def test_changes_by_others_told_once_and_invitations_notified(self):
        self.h.g.change(ME, "review", start={"dateTime": at(self.today, 16)}, end={"dateTime": at(self.today, 17)},
                        organizer={"email": "ana@example.com", "displayName": "Ana Lima"})
        self.h.g.add(ME, {"id": "inv2", "summary": "Budget", "start": {"dateTime": at(self.today + timedelta(days=2), 10)},
                          "end": {"dateTime": at(self.today + timedelta(days=2), 11)},
                          "organizer": {"email": "ana@example.com", "displayName": "Ana Lima"},
                          "attendees": [{"email": ME, "self": True, "responseStatus": "needsAction"}]})
        self.h.app.sync()
        told = self.h.told()
        self.assertTrue(any('Changed by Ana Lima: "Design review" moved to' in t for t in told), told)
        self.assertTrue(any('New invitation from Ana Lima: "Budget"' in t for t in told), told)
        self.assertTrue(any(n["key"] == "invite:inv2" for n in self.h.fake.platform.notices))
        self.h.app.sync()
        self.assertEqual(len(self.h.told()), len(told))                    # never told twice
        self.h.post("rsvp", {"id": "inv2", "response": "accepted"})
        self.assertIn((self.h.inst.id, "invite:inv2"), self.h.fake.platform.cleared)

    def test_tell_agents_none_and_own_writes_not_told(self):
        self.h.post("settings", {"tell_agents": "none"})
        self.h.g.change(ME, "review", summary="Design review v2")
        self.h.app.sync()
        self.assertFalse(any("Design review v2" in t for t in self.h.told()))
        self.h.post("settings", {"tell_agents": "changes"})
        self.h.post("update", {"id": "review", "event": {"title": "Mine"}})
        self.h.app.sync()
        self.assertFalse(any('"Mine"' in t for t in self.h.told()))

    def test_reminders_notified_once_with_join(self):
        soon = datetime.now(NY) + timedelta(minutes=8)
        self.h.g.add(ME, {"id": "soon", "summary": "Sync with Ana", "start": {"dateTime": soon.isoformat()},
                          "end": {"dateTime": (soon + timedelta(minutes=30)).isoformat()},
                          "hangoutLink": "https://meet.google.com/aaa-bbbb-ccc", "reminders": {"useDefault": True}})
        self.h.app.sync()
        self.h.app.remind()
        self.h.app.remind()
        got = [n for n in self.h.fake.platform.notices if n["key"] == "event:soon"]
        self.assertEqual(len(got), 1)
        self.assertRegex(got[0]["title"], r"^Sync with Ana in [78] min$")
        self.assertIn("Join Google Meet", got[0]["text"])
        self.assertEqual(got[0]["where"]["event"], "soon")

    def test_expired_sign_in_and_offline_shown_honestly(self):
        self.h.g.revoke()
        self.assertFalse(self.h.app.sync())
        self.assertEqual(self.h.get("state")["setup"]["status"], "expired")
        self.h.g.refresh_tokens.add("rt-good")
        self.h.g.offline = True
        self.h.app.sync()
        self.assertEqual(self.h.app.status, "offline")
        self.assertTrue(self.h.get("events", start=self.range()[0], end=self.range()[1])["events"])   # the cache still read
        self.h.g.offline = False
        self.assertTrue(self.h.app.sync())
        self.assertEqual(self.h.app.status, "connected")

    def test_settings_checked_and_disconnect_forgets(self):
        status, got = self.h.post("settings", {"work_start": "9am"}, ok=False)
        self.assertEqual(status, 400)
        self.assertEqual(self.h.post("settings", {"week_start": 1, "second_tz": "Europe/Lisbon", "ai_brief": False})["settings"]["week_start"], 1)
        self.h.post("settings", {"shown": {TEAM: False}})
        self.assertNotIn("Offsite", [o["title"] for o in self.h.get("events", start=self.range()[0], end=self.range()[1])["events"]])
        self.h.post("disconnect")
        self.assertFalse(os.path.exists(os.path.join(self.h.data, "credentials.json")))
        self.assertEqual(self.h.get("state")["calendars"], [])

    def test_search_and_people(self):
        self.assertEqual([o["title"] for o in self.h.get("search", q="design")["events"]], ["Design review"])
        self.assertEqual(self.h.get("people", q="an")["people"][0]["email"], "ana@example.com")


class OwnAgentTest(unittest.TestCase):
    """The app's own agent: started with the first ask, sent the next ones with their kind; its answers through the
    tools close the asks."""

    def setUp(self):
        self.h = Host(self)

    def test_quick_add_starts_the_agent_and_its_proposal_answers_the_ask(self):
        ask = self.h.post("ask", {"kind": "quick_add", "text": "drinks with the design team sometime thursday"})["ask"]
        (started,) = self.h.fake.platform.started
        self.assertEqual(started["name"], "Calendar")
        self.assertTrue(started["text"].startswith("(Calendar · quick add: drinks with the design team"))
        ch = started["channel"]
        self.h.tool("propose", {"action": "create", "title": "Drinks", "start": at(self.h.today + timedelta(days=3), 17.5),
                                "request": ask["id"]}, caller=ch)
        st = self.h.get("state")
        self.assertEqual(st["asks"], [])
        self.assertEqual(st["proposals"][0]["ask"], ask["id"])
        self.assertEqual(st["proposals"][0]["by"], "Calendar")
        self.h.post("ask", {"kind": "find_time", "text": "30 min with Ana next week, mornings"})
        send = self.h.calls("agents.send")[-1]
        self.assertEqual((send["channel"], send["kind"]), (ch, "find_time"))
        self.assertTrue(send["text"].startswith("(Calendar · find a time: 30 min with Ana"))

    def test_brief_and_prep_notes(self):
        ask = self.h.post("ask", {"kind": "brief", "day": self.h.today.isoformat()})["ask"]
        ch = self.h.fake.platform.started[0]["channel"]
        self.assertIn("What the app found:", self.h.fake.platform.started[0]["text"])
        self.h.tool("note", {"kind": "brief", "day": self.h.today.isoformat(), "text": "- Design review at 3\n- Answer Ben",
                             "request": ask["id"]}, caller=ch)
        got = self.h.get("brief", day=self.h.today.isoformat())
        self.assertEqual(got["note"]["text"], "- Design review at 3\n- Answer Ben")
        ask = self.h.post("ask", {"kind": "prep", "event": "review"})["ask"]
        self.assertEqual(self.h.calls("agents.send")[-1]["fields"]["id"], "review")
        self.h.tool("note", {"kind": "prep", "event": "review", "text": "- Ana cares about the empty states",
                             "request": ask["id"]}, caller=ch)
        self.assertIn("empty states", self.h.get("event", id="review")["note"]["text"])
        self.assertIn("Prep note", self.h.tool("event", {"id": "review"}))

    def test_the_morning_brief_is_asked_once_and_notified(self):
        self.h.post("settings", {"brief_time": "00:00"})
        with mock.patch("galaxia_calendar.assist.datetime") as dt:
            dt.fromtimestamp.side_effect = lambda t, tz=None: datetime(2026, 1, 5, 8, 0, tzinfo=tz)
            dt.side_effect = datetime
            self.h.app.brief_due()
            self.h.app.brief_due()
        self.assertEqual(len(self.h.fake.platform.started), 1)
        (a,) = [x for x in self.h.get("state")["asks"] if x["kind"] == "brief"]
        self.h.tool("note", {"kind": "brief", "day": a["day"], "text": "- A light day", "request": a["id"]},
                    caller=self.h.fake.platform.started[0]["channel"])
        self.assertTrue(any(n["key"] == "brief" and n["text"] == "A light day" for n in self.h.fake.platform.notices))

    def test_an_ai_feature_turned_off_is_refused_and_held_agents_never_start(self):
        self.h.post("settings", {"ai_prep": False})
        status, got = self.h.post("ask", {"kind": "prep", "event": "review"}, ok=False)
        self.assertEqual(status, 403)
        with mock.patch.dict(os.environ, {"GALAXIA_CALENDAR_AGENTS": "held"}):
            self.h.post("ask", {"kind": "quick_add", "text": "something vague"})
        self.assertEqual(self.h.fake.platform.started, [])
        self.assertEqual(len(self.h.get("state")["asks"]), 1)

    def test_proposals_off_refuses_other_agents(self):
        self.h.post("settings", {"ai_proposals": False})
        self.assertIn("turned off", self.h.tool("propose", {"action": "delete", "event": "review"}))


class SampleBackendTest(unittest.TestCase):
    def test_the_sample_calendar_needs_no_sign_in(self):
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        with mock.patch.dict(os.environ, {"GALAXIA_CALENDAR_PROVIDER": "sample", "GALAXIA_CALENDAR_AGENTS": "held"}):
            made = []
            fake = FakeGalaxia(lambda g: made.append(be.setup(g)), folder=FOLDER, data=data)
            self.addCleanup(fake.close)
            self.addCleanup(made[0].stop)
            inst = fake.open()
            self.assertTrue(until(lambda: made[0].status == "connected"))
            status, st = fake.json(inst, "GET", "state")
            self.assertEqual((st["setup"]["provider"], st["setup"]["account"]), ("sample", "alex.rivera@example.com"))
            self.assertEqual(fake.json(inst, "POST", "signin", {"client": {}})[0], 403)


if __name__ == "__main__":
    unittest.main()
