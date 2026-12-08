"""Calendar's side of the Google sign-in it shares with Mail (google_home.py: <home>/google/), against the tests' fake
Google (fake_google.py; never Google's servers) with "the other app" played by google_home.Shared as Mail: one
sign-in asking for both apps' scopes; an account Mail signed in taken up with no click; one lacking Calendar's access
offered and connected with one click (an incremental consent); removing one keeps it for Mail (and Calendar doesn't
take it up again), the last app's removal revokes it; Mail's sign-in from before needing one consent here; a client
file found in the downloads used with one click; "Set it up for me" with its agent's asks held
(GALAXIA_CALENDAR_AGENTS=held); a lapsed sign-in notified."""
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

from galaxia_app.testing import FakeGalaxia

from fake_google import ME, FakeGoogle
from galaxia_calendar import backend as be
from galaxia_calendar import google_home as gh
from galaxia_calendar.google import SCOPES as CAL

FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIL = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.compose",
        "https://www.googleapis.com/auth/gmail.send"]


def until(fn, seconds=10.0):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return bool(fn())


class Shared(unittest.TestCase):
    held = False

    def setUp(self):
        self.g = FakeGoogle().start()
        self.addCleanup(self.g.stop)
        self.home = tempfile.mkdtemp(prefix="cal-home-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.data = os.path.join(self.home, "apps", "calendar", "data")
        os.makedirs(self.data)
        self.downloads = tempfile.mkdtemp(prefix="cal-dl-")
        self.addCleanup(shutil.rmtree, self.downloads, True)
        env = mock.patch.dict(os.environ, {"GALAXIA_CALENDAR_GOOGLE": self.g.origin, "GALAXIA_CALENDAR_PROVIDER": "",
                                           "GALAXIA_CALENDAR_AGENTS": "held" if self.held else "",
                                           "OAUTHLIB_INSECURE_TRANSPORT": "1", gh.DOWNLOADS_ENV: self.downloads})
        env.start()
        self.addCleanup(env.stop)
        self.mail = gh.Shared(self.home, "mail", MAIL)            # the other app, as Mail uses the folder
        self.mail.register()

    def start(self):
        made = []
        self.fake = FakeGalaxia(lambda g: made.append(be.setup(g)), folder=FOLDER, data=self.data, home=self.home)
        self.app = made[0]
        self.addCleanup(self.fake.close)
        self.addCleanup(self.app.stop)
        self.inst = self.fake.open()
        self.panel = self.fake.panel_open(self.inst)

    def post(self, path, body=None, ok=True):
        status, got = self.fake.json(self.inst, "POST", path, body or {}, panel=self.panel)
        if ok:
            self.assertEqual(status, 200, got)
            return got
        return status, got

    def get(self, path):
        status, got = self.fake.json(self.inst, "GET", path)
        self.assertEqual(status, 200, got)
        return got

    def consent(self, url, email=ME):
        q = self.g.consent(url, email=email)
        urlopen(f"{q['redirect_uri']}?state={q['state']}&code={q['code']}").read()
        return parse_qs(urlparse(url).query)

    def accounts(self):
        return [(a["email"], a["status"]) for a in self.get("state")["accounts"]]

    def connected(self, *emails):
        want = [(e, "connected") for e in emails]
        self.assertTrue(until(lambda: self.accounts() == want), self.accounts())

    def google_client(self):
        c = self.g.client()
        c["installed"]["client_id"] = "123-abc.apps.googleusercontent.com"
        return c


class SignInTest(Shared):
    def test_one_sign_in_asks_for_both_apps_and_mail_takes_the_account_up(self):
        self.start()
        self.assertEqual(self.get("state")["setup"]["google"], {"client": "", "found": None, "offers": [], "auto": None})
        q = self.consent(self.post("signin", {"client": self.g.client()})["url"])
        self.assertEqual(q["scope"][0].split(), CAL + MAIL)               # Calendar's scopes and Mail's
        self.assertEqual(q["include_granted_scopes"], ["true"])
        self.connected(ME)
        f = self.mail.account(ME)
        self.assertEqual((f["apps"], f["refresh_token"]), (["calendar"], "rt-good"))
        self.assertTrue(self.mail.covers(f))                               # Mail has its access: no click there
        self.mail.join(ME)
        self.app.look_shared()
        self.assertEqual(self.get("state")["accounts"][0]["others"], ["Mail"])

    def test_an_account_mail_signed_in_is_taken_up_with_no_click(self):
        self.mail.set_client(self.g.client())
        self.start()
        self.assertEqual(self.accounts(), [])
        self.mail.save(ME, "rt-good", MAIL + CAL, self.mail.client())     # signed in from Mail
        self.app.look_shared()
        self.connected(ME)
        self.assertEqual(self.mail.account(ME)["apps"], ["mail", "calendar"])
        self.assertTrue(until(lambda: any(c["account"] == ME for c in self.get("state")["calendars"])))

    def test_mails_sign_in_without_calendar_is_offered_and_one_click_connects_it(self):
        # (the user's home today: Mail signed in with a client pasted by hand, before Calendar asked for anything)
        self.mail.take_over(self.g.client(), {ME: {"refresh_token": "rt-good", "scopes": MAIL}})
        self.start()
        st = self.get("state")
        self.assertEqual((st["accounts"], st["setup"]["has_client"], st["setup"]["google"]["offers"]), ([], True, [ME]))
        q = self.consent(self.post("signin", {"client": None, "hint": ME})["url"])
        self.assertEqual((q["login_hint"], sorted(q["scope"][0].split())), ([ME], sorted(CAL + MAIL)))
        self.connected(ME)
        f = self.mail.account(ME)
        self.assertEqual((f["apps"], sorted(f["scopes"])), (["mail", "calendar"], sorted(CAL + MAIL)))
        self.assertEqual(self.get("state")["setup"]["google"]["offers"], [])

    def test_removed_from_calendar_it_stays_for_mail_and_the_last_removal_revokes_it(self):
        self.start()
        self.consent(self.post("signin", {"client": self.g.client()})["url"])
        self.connected(ME)
        self.mail.join(ME)
        self.post("remove_account", {"email": ME})
        f = self.mail.account(ME)
        self.assertEqual((f["apps"], f["left"], self.g.revoked), (["mail"], ["calendar"], []))
        self.app.look_shared()
        self.assertEqual((self.accounts(), self.get("state")["setup"]["google"]["offers"]), ([], []))
        self.assertEqual(self.mail.leave(ME), ([], True))
        self.assertEqual(self.g.revoked, ["rt-good"])

    def test_a_client_in_the_downloads_is_used_with_one_click(self):
        self.start()
        folder = os.path.join(self.home, "apps", "browser", "data", "downloads")
        os.makedirs(folder)
        path = os.path.join(folder, "client_secret_123-abc.apps.googleusercontent.com.json")
        with open(path, "w") as f:
            json.dump(self.google_client(), f)
        found = self.get("state")["setup"]["google"]["found"]
        self.assertEqual(found, {"name": "client_secret_123-abc.apps.googleusercontent.com.json", "where": "Browser"})
        got = self.post("google/use_found", found)
        self.assertFalse(os.path.exists(path))                           # (the Browser's copy deleted)
        self.consent(got["url"])
        self.connected(ME)
        self.assertEqual(self.get("state")["setup"]["client"], "123-abc.apps…")
        self.assertNotIn("csecret", json.dumps(self.get("state")))


class SetItUpTest(Shared):
    held = True

    def test_set_it_up_for_me_reports_steps_and_takes_the_download(self):
        self.start()
        auto = self.post("google/auto")["setup"]["google"]["auto"]
        req = auto["request"]
        self.assertTrue(self.app.held_asks[-1]["text"].startswith(
            f"(Calendar · setup: Make a Google sign-in client in the Browser) request {req}"))
        self.assertIn("calendar_setup", self.app.held_asks[-1]["text"])
        tool = lambda **a: self.fake.text(self.inst, "setup", {"request": req, **a}, "cal-agent")  # noqa: E731
        tool(step="login", state="your_turn")
        self.assertEqual(self.get("state")["setup"]["google"]["auto"]["steps"][1]["state"], "your_turn")
        tool(step="login", state="done", account=ME)
        with open(os.path.join(self.downloads, "client_secret_123-abc.apps.googleusercontent.com.json"), "w") as f:
            json.dump(self.google_client(), f)                             # (the user's own Chrome: Downloads)
        self.app.look_shared()
        st = self.get("state")["setup"]
        self.assertEqual((st["google"]["auto"]["result"], st["google"]["auto"]["account"], st["has_client"]),
                         ("ready", ME, True))
        self.assertTrue(os.listdir(self.downloads))                        # (the user's Downloads: only read)
        self.assertNotIn("csecret", json.dumps(st) + json.dumps(self.app.held_asks))

    def test_cancel(self):
        self.start()
        req = self.post("google/auto")["setup"]["google"]["auto"]["request"]
        self.assertEqual(self.post("google/auto/cancel")["setup"]["google"]["auto"]["result"], "cancelled")
        self.assertIn("cancelled", self.fake.text(self.inst, "setup", {"request": req, "step": "login", "state": "done"}, "a"))


class LapsedTest(Shared):
    def test_a_lapsed_sign_in_is_notified_and_signing_in_again_clears_it(self):
        self.start()
        self.consent(self.post("signin", {"client": self.g.client()})["url"])
        self.connected(ME)
        self.g.revoke()
        self.app.sync()
        notes = [n for n in self.fake.platform.notices if n["key"] == f"signin:{ME}"]
        self.assertEqual([(n["title"], n["where"]) for n in notes], [("Calendar: sign in again", {"signin": ME})])
        self.g.refresh_tokens.add("rt-good")
        self.consent(self.post("signin", {"client": None, "hint": ME})["url"])
        self.connected(ME)
        self.assertIn(f"signin:{ME}", [k for _, k in self.fake.platform.cleared])


if __name__ == "__main__":
    unittest.main()
