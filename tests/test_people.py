"""Other people's calendars beside the user's (people.py), against the fake Google: a calendar shared as free/busy only
synced into the list and drawn as busy blocks (fetched for the range shown, cached, shown offline), someone looked up
at each sharing level (full details, free/busy only, nothing), Keep and Remove from list, agents reading a person's
calendar with calendar_list, and the rule that none of it is the user's own time (Find a time, the brief's conflicts,
reminders) -- and the sample's made-up colleagues."""
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

from galaxia_app.testing import FakeGalaxia

from fake_google import ME, TEAM
from galaxia_calendar import backend as be
from galaxia_calendar import people
from galaxia_calendar.sample import COLLEAGUES, KAI, LUCIA, NINA, OMAR, Sample
from galaxia_calendar.times import ms
from test_calendar import FOLDER, NY, Host, at, until

NINA_G, OMAR_G, LUCIA_G, KAI_G = "nina@example.com", "omar@example.com", "lucia@example.com", "kai@example.com"


class PeopleTest(unittest.TestCase):
    def setUp(self):
        self.h = Host(self)
        self.g = self.h.g
        self.today = d = self.h.today
        # three colleagues met before (a past meeting's guests), each sharing their calendar differently
        self.g.add(ME, {"id": "kickoff", "summary": "Kickoff", "start": {"dateTime": at(d - timedelta(days=3), 10)},
                        "end": {"dateTime": at(d - timedelta(days=3), 11)}, "organizer": {"email": ME, "self": True},
                        "attendees": [{"email": ME, "self": True, "organizer": True, "responseStatus": "accepted"},
                                      {"email": NINA_G, "displayName": "Nina Park", "responseStatus": "accepted"},
                                      {"email": OMAR_G, "displayName": "Omar Diaz", "responseStatus": "accepted"},
                                      {"email": LUCIA_G, "displayName": "Lucia Rossi", "responseStatus": "accepted"}]})
        # Nina's crit overlaps the user's Design review (15:00 - 16:00 today)
        self.g.share(NINA_G, "Nina Park", "reader", [
            {"id": "crit", "summary": "Design crit", "start": {"dateTime": at(d, 15)}, "end": {"dateTime": at(d, 16)},
             "location": "Studio 2", "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 600}]}},
            {"id": "far", "summary": "Far away", "start": {"dateTime": at(d + timedelta(days=60), 9)},
             "end": {"dateTime": at(d + timedelta(days=60), 10)}}])
        self.g.share(OMAR_G, "Omar Diaz", "freeBusyReader")
        self.g.busy[OMAR_G] = [(at(d, 13), at(d, 14))]
        self.g.share(LUCIA_G, "Lucia Rossi", "none")
        # Kai's calendar, free/busy only, in the user's list already
        self.g.share(KAI_G, "Kai Ito", "freeBusyReader")
        self.g.lists[ME].append({"id": KAI_G, "summary": "Kai Ito", "accessRole": "freeBusyReader", "selected": True,
                                 "backgroundColor": "#7986cb", "foregroundColor": "#ffffff", "timeZone": "America/New_York",
                                 "defaultReminders": []})
        self.g.busy[KAI_G] = [(at(d, 9), at(d, 10.5)), (at(d + timedelta(days=1), 14), at(d + timedelta(days=1), 15))]
        self.assertTrue(self.h.app.sync())

    def range(self, days=7):
        a = datetime(self.today.year, self.today.month, self.today.day, tzinfo=NY)
        return ms(a - timedelta(days=1)), ms(a + timedelta(days=days))

    def overlay(self, *whos, **more):
        a, b = self.range()
        return self.h.get("overlay", start=a, end=b, people=",".join(whos), **more)

    def freebusy_calls(self):
        return len([c for c in self.g.calls if c[1].endswith("/freeBusy")])

    def test_a_free_busy_calendar_is_listed_and_drawn_as_busy_not_skipped(self):
        cals = {c["id"]: c for c in self.h.get("state")["calendars"]}
        kai = cals[f"{ME}|{KAI_G}"]
        self.assertEqual((kai["busy_only"], kai["person"], kai["own"], kai["removable"], kai["name"]),
                         (True, True, False, True, "Kai Ito"))
        self.assertFalse([c for c in self.g.calls if KAI_G in c[1]])                 # its events never asked for
        got = self.overlay()
        (b,) = got["busy"]
        d = self.today
        self.assertEqual((b["cal"], b["error"]), (f"{ME}|{KAI_G}", ""))
        self.assertIn([ms(datetime.fromisoformat(at(d, 9))), ms(datetime.fromisoformat(at(d, 10.5)))], b["busy"])
        self.assertEqual(len(b["busy"]), 2)
        n = self.freebusy_calls()
        self.overlay()                                                              # cached: no call
        self.h.app.refresh_others()                                                 # the sync's round: fresh yet
        self.assertEqual(self.freebusy_calls(), n)
        with mock.patch.object(people, "BUSY_FRESH", 0.0):
            self.h.app.refresh_others()                                             # stale: asked again
        self.assertEqual(self.freebusy_calls(), n + 1)
        self.g.offline = True                                                       # offline: the last fetched
        with mock.patch.object(people, "BUSY_FRESH", 0.0):
            off = self.overlay()["busy"][0]
        self.assertEqual(len(off["busy"]), 2)
        self.assertIn("can't be reached", off["error"])
        self.g.offline = False
        self.h.post("settings", {"shown": {f"{ME}|{KAI_G}": False}})               # hidden: not fetched, not drawn
        self.assertEqual(self.overlay()["busy"], [])

    def test_people_looked_up_at_each_sharing_level(self):
        self.assertIn(NINA_G, [p["email"] for p in self.h.get("people", q="ni")["people"]])   # suggested: met before
        got = {p["email"]: p for p in self.overlay(NINA_G, "Omar Diaz", LUCIA_G, "nobody@else.example")["people"]}
        nina, omar, lucia = got[NINA_G], got[OMAR_G], got[LUCIA_G]
        self.assertEqual((nina["access"], nina["name"], nina["account"]), ("full", "Nina Park", ME))
        (crit,) = nina["events"]                                                    # (the one in the range)
        self.assertEqual((crit["title"], crit["location"], crit["writable"], crit["other"]["kind"]),
                         ("Design crit", "Studio 2", False, "person"))
        self.assertTrue(crit["id"].startswith(f"p:{NINA_G}:"))
        self.assertEqual((omar["access"], omar["name"], len(omar["busy"]), omar["events"]), ("busy", "Omar Diaz", 1, []))
        self.assertEqual((lucia["access"], lucia["events"], lucia["busy"]), ("none", [], []))
        self.assertEqual(got["nobody@else.example"]["access"], "none")             # unknown to Google: shares nothing
        self.assertNotIn("Design crit", [o["title"] for o in self.h.get("events", start=self.range()[0],
                                                                         end=self.range()[1])["events"]])
        n = len(self.g.calls)
        self.overlay(NINA_G, OMAR_G, LUCIA_G)                                       # cached: no new call
        self.assertEqual(len(self.g.calls), n)
        status, _ = self.h.fake.json(self.h.inst, "GET", "overlay", query={"start": "1", "end": "0"})
        self.assertEqual(status, 400)
        bad = self.overlay("Somebody Unknown")["people"][0]
        self.assertEqual(bad["access"], "unknown")
        self.assertIn("email address", bad["error"])

    def test_keep_then_remove_from_list(self):
        got = self.h.post("keep", {"email": NINA_G})
        key = f"{ME}|{NINA_G}"
        self.assertEqual((got["calendar"], got["busy_only"], got["name"]), (key, False, "Nina Park"))
        self.assertIn(NINA_G, [c["id"] for c in self.g.lists[ME]])                  # in Google's list too
        cal = next(c for c in self.h.get("state")["calendars"] if c["id"] == key)
        self.assertEqual((cal["shown"], cal["person"], cal["removable"], cal["name"], cal["writable"]),
                         (True, True, True, "Nina Park", False))
        titles = [o["title"] for o in self.h.get("events", start=self.range()[0], end=self.range()[1])["events"]]
        self.assertIn("Design crit", titles)                                        # synced as a subscribed calendar
        self.assertEqual(self.overlay(NINA_G)["people"][0]["kept"], key)
        omar = self.h.post("keep", {"email": OMAR_G})
        self.assertTrue(omar["busy_only"])
        self.assertIn(f"{ME}|{OMAR_G}", [b["cal"] for b in self.overlay()["busy"]])
        status, why = self.h.post("keep", {"email": LUCIA_G}, ok=False)
        self.assertEqual(status, 403)
        self.assertIn("doesn't share", str(why))
        self.h.post("unsubscribe", {"cal": key})
        self.assertNotIn(NINA_G, [c["id"] for c in self.g.lists[ME]])
        self.assertNotIn(key, [c["id"] for c in self.h.get("state")["calendars"]])
        self.assertNotIn("Design crit", [o["title"] for o in self.h.get("events", start=self.range()[0],
                                                                         end=self.range()[1])["events"]])
        self.assertEqual(self.h.post("unsubscribe", {"cal": f"{ME}|{ME}"}, ok=False)[0], 403)   # the user's own
        self.assertEqual(self.h.post("unsubscribe", {"cal": f"{ME}|{TEAM}"})["removed"], f"{ME}|{TEAM}")   # shared

    def test_agents_read_a_persons_calendar(self):
        a, b = self.today.isoformat(), (self.today + timedelta(days=1)).isoformat()
        text = self.h.tool("list", {"calendar": NINA_G, "start": a, "end": b})
        self.assertIn("Events of Nina Park <nina@example.com>", text)
        self.assertIn("Design crit", text)
        self.assertIn("not the user's own time", text)
        omar = self.h.tool("list", {"calendar": "Omar Diaz", "start": a, "end": b})  # a name met before
        self.assertIn("they share only free/busy", omar)
        self.assertRegex(omar, r"- .*1:00 PM - 2:00 PM")
        self.assertIn("doesn't share their calendar", self.h.tool("list", {"calendar": LUCIA_G}))
        kai = self.h.tool("list", {"calendar": "Kai Ito", "start": a, "end": b})    # a free/busy-only calendar kept
        self.assertIn("Busy times of Kai Ito", kai)
        self.assertRegex(kai, r"9:00 AM - 10:30 AM")
        self.assertIn("Design review", self.h.tool("list", {"calendar": "Dana Reyes", "start": a, "end": b}))
        self.assertIn("email address", self.h.tool("list", {"calendar": "Somebody Unknown"}))

    def test_others_never_count_as_the_users_time(self):
        d = self.today
        a, b = ms(datetime(d.year, d.month, d.day, tzinfo=NY)), ms(datetime(d.year, d.month, d.day, 23, tzinfo=NY))
        before = self.h.app.my_busy(a, b)
        _, facts = self.h.app.day_facts(d)
        self.h.post("keep", {"email": NINA_G})                                      # her crit overlaps the review
        self.h.post("keep", {"email": OMAR_G})
        self.overlay()
        self.assertEqual(self.h.app.my_busy(a, b), before)                          # Find a time: unchanged
        self.assertEqual(self.h.post("freebusy", {"emails": [], "start": a, "end": b})["busy"]["me"], before)
        evs, after = self.h.app.day_facts(d)
        self.assertEqual(after, facts)                                              # no conflict with her crit
        self.assertNotIn("Design crit", [o["title"] for o in evs])                  # nor in the brief's events
        line = next(t for t in self.h.tool("list", {}).split("\n") if "Design crit" in t)
        self.assertIn("someone else's calendar", line)
        # her event's reminder never notifies the user; the user's own one does
        soon = datetime.now(NY) + timedelta(minutes=8)
        for cal, eid, title in ((NINA_G, "hers", "Her sync"), (ME, "mine", "My sync")):
            self.g.add(cal, {"id": eid, "summary": title, "start": {"dateTime": soon.isoformat()},
                             "end": {"dateTime": (soon + timedelta(minutes=30)).isoformat()},
                             "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 10}]}})
        self.h.app.sync()
        self.h.app.remind()
        keys = [n["key"] for n in self.h.fake.platform.notices]
        self.assertIn("event:mine", keys)
        self.assertNotIn("event:hers", keys)
        # an event of a shared group calendar: the user's time only if they're a guest
        self.g.add(TEAM, {"id": "teamonly", "summary": "Team only", "start": {"dateTime": at(d, 19)},
                          "end": {"dateTime": at(d, 20)}})
        self.g.add(TEAM, {"id": "teamme", "summary": "Team with me", "start": {"dateTime": at(d, 20)},
                          "end": {"dateTime": at(d, 21)},
                          "attendees": [{"email": ME, "self": True, "responseStatus": "accepted"}]})
        self.h.app.sync()
        busy = self.h.app.my_busy(a, b)
        self.assertNotIn([ms(datetime.fromisoformat(at(d, 19))), ms(datetime.fromisoformat(at(d, 20)))], busy)
        self.assertIn([ms(datetime.fromisoformat(at(d, 20))), ms(datetime.fromisoformat(at(d, 21)))], busy)


class SampleColleaguesTest(unittest.TestCase):
    def test_the_sample_colleagues_share_more_or_less(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        s = Sample(d)
        self.assertEqual(COLLEAGUES[LUCIA], "none")
        kai = next(c for c in s.calendars() if c["id"] == KAI)
        self.assertEqual(kai["accessRole"], "freeBusyReader")
        now = ms(datetime.now(NY))
        week = s.read(NINA, now, now + 7 * 86400000)
        self.assertEqual(week["access"], "reader")
        self.assertTrue(5 <= len(week["events"]) <= 8)
        fb = s.freebusy([OMAR, LUCIA, KAI], now, now + 7 * 86400000)
        self.assertTrue(fb[OMAR]["busy"] and fb[KAI]["busy"])
        self.assertEqual(fb[LUCIA]["error"], "not found")
        from galaxia_calendar.providers import NotShared
        for who in (OMAR, LUCIA):
            with self.assertRaises(NotShared):
                s.read(who, now, now + 86400000)
        self.assertEqual(s.subscribe(NINA)["accessRole"], "reader")
        self.assertEqual(len(s.changes(NINA, None, 0)[0]), 7)                      # her week, as series
        s.unsubscribe(NINA)
        with self.assertRaises(NotShared):
            s.subscribe(LUCIA)
        # a sample made before the colleagues gets them once
        os.remove(os.path.join(d, "sample.json"))
        fresh = Sample(d)
        fresh.data.pop("colleagues")
        fresh.data["calendars"] = [c for c in fresh.data["calendars"] if c["id"] != KAI]
        fresh._save()
        again = Sample(d)
        self.assertEqual([c["id"] for c in again.calendars()].count(KAI), 1)

    def test_on_the_backend_the_colleagues_are_suggested_and_read(self):
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        with mock.patch.dict(os.environ, {"GALAXIA_CALENDAR_PROVIDER": "sample", "GALAXIA_CALENDAR_AGENTS": "held"}):
            made = []
            fake = FakeGalaxia(lambda g: made.append(be.setup(g)), folder=FOLDER, data=data)
            self.addCleanup(fake.close)
            self.addCleanup(made[0].stop)
            inst = fake.open()
            self.assertTrue(until(lambda: all(a.status == "connected" for a in made[0].accts.values())))
            names = [p["name"] for p in fake.json(inst, "GET", "people", query={"q": "nina"})[1]["people"]]
            self.assertEqual(names, ["Nina Patel"])
            now = ms(datetime.now(NY))
            _, got = fake.json(inst, "GET", "overlay", query={"start": str(now), "end": str(now + 7 * 86400000),
                                                               "people": f"{NINA},{OMAR},{LUCIA}"})
            self.assertEqual([p["access"] for p in got["people"]], ["full", "busy", "none"])
            self.assertEqual([b["cal"] for b in got["busy"]], [f"alex.rivera@example.com|{KAI}"])
            self.assertTrue(got["busy"][0]["busy"])


if __name__ == "__main__":
    unittest.main()
