"""Calendar against a real platform (galaxia.testing): its backend a process of its own, on the sample calendar
(GALAXIA_CALENDAR_PROVIDER=sample) with asks of its own agent held (GALAXIA_CALENDAR_AGENTS=held: nothing started) --
its state read from its panel's route, an agent's proposal told to its panels and accepted, the app's events in the
group, and the "tick" schedule run by the platform."""
import os
import unittest
import unittest.mock

from galaxia.testing import NOW, HomeBase, Panel, Platform, until

FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PlatformTest(HomeBase):
    def setUp(self):
        super().setUp()
        env = unittest.mock.patch.dict(os.environ, {"GALAXIA_CALENDAR_PROVIDER": "sample", "GALAXIA_CALENDAR_AGENTS": "held"})
        env.start()
        self.addCleanup(env.stop)
        self.d = Platform(apps=[FOLDER]).within(self)
        self.inst = self.d.open("calendar", "g")

    def ask(self, method, path, body=None):
        status, got, _ = self.d.app_ask("calendar", self.inst, method, path, body)
        self.assertLess(status, 400, got)
        return got

    def test_a_proposal_told_to_its_panels_accepted_and_recorded(self):
        self.assertTrue(until(lambda: self.ask("GET", "state")["setup"]["status"] == "connected", 20))
        self.assertTrue(self.d.in_task(self.inst, "c2"))
        panel = Panel(self.d, "calendar", self.inst)
        self.addCleanup(panel.close)
        told_to = panel.call("ui.on_message")["stream"]
        got = self.d.tool("calendar", self.inst, "propose", {"action": "create", "title": "Planning lunch",
                                                             "start": "2026-10-02T12:00", "why": "asked"}, caller="c2")
        self.assertFalse(got["isError"], got)
        (p,) = self.ask("GET", "state")["proposals"]
        told = []
        self.assertTrue(until(lambda: told.append(panel.item(told_to)) or any(v.get("kind") == "proposals" for v in told), 10))
        made = self.ask("POST", "proposal", {"id": p["id"], "action": "accept"})["event"]
        self.assertEqual(made["title"], "Planning lunch")
        listed = self.d.tool("calendar", self.inst, "list", {"start": "2026-10-02", "end": "2026-10-02"}, caller="c2")
        self.assertIn("Planning lunch", listed["content"][0]["text"])

        def recorded():
            return [e["type"] for e in self.d.events("calendar", self.inst, ["calendar.proposed", "calendar.settled"])]
        self.assertTrue(until(lambda: recorded() == ["calendar.proposed", "calendar.settled"], 10), recorded())

    def test_the_tick_schedule_runs_in_its_process(self):
        s = self.d.schedules()
        s.tick(NOW)
        self.assertIn("calendar/tick", s.tick(NOW + 61))
        self.assertTrue(s.state["calendar/tick"]["last"]["ok"], s.state["calendar/tick"])


if __name__ == "__main__":
    unittest.main()


class OwnAgentTest(HomeBase):
    """(1.17, Galaxia's DESIGN.md step 44) A new Calendar on a real platform, its asks sent (the stub in every
    harness's place): its own agent made as it opens -- named "Calendar", attached to it -- and Calendar's first ask
    sent to it, no other agent started."""

    def setUp(self):
        super().setUp()
        env = unittest.mock.patch.dict(os.environ, {"GALAXIA_CALENDAR_PROVIDER": "sample", "GALAXIA_CALENDAR_AGENTS": ""})
        env.start()
        self.addCleanup(env.stop)
        self.d = Platform(apps=[FOLDER]).within(self)
        self.inst = self.d.open("calendar", "g")

    def named(self):
        """The group's agents named "Calendar", as the page lists them."""
        home = self.d.get("/api/home")
        g = next(x for x in home["gatherers"] if x["name"] == "g")
        name = lambda a: a.get("name").get("text") if isinstance(a.get("name"), dict) else a.get("name")  # noqa: E731
        return [a["channel"] for a in g["agents"] if name(a) == "Calendar"]

    def test_made_as_it_opens_and_asked_first(self):
        (own,) = self.d.agents_of(self.inst)
        self.assertEqual(self.named(), [own])
        status, got, _ = self.d.app_ask("calendar", self.inst, "POST", "ask", {"kind": "quick_add", "text": "drinks thursday"})
        self.assertLess(status, 400, got)
        self.assertTrue(until(lambda: self.d.app_ask("calendar", self.inst, "GET", "state")[1]["agent"]["channel"] == own, 10))
        self.assertEqual(self.d.agents_of(self.inst), [own])          # no other agent started for it
        self.assertEqual(self.named(), [own])
