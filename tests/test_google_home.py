"""The Google sign-in Mail and Calendar share (google_home.py, the same file in both apps; so is this test): the shared
folder's files and modes, the scopes every sign-in asks for, an account taken up by another app, removed from one app
(kept for the other) and from the last (revoked), what an app kept before moved in, a client file found in the
downloads (matched on content; the Browser's copy deleted, the user's Downloads only read), and "Set it up for me":
its steps, the user's turns, cancel, and the client picked up from the downloads -- never a secret in what the panel
or the agent is given. Against a fake revoke endpoint on 127.0.0.1; never Google's servers."""
import http.server
import json
import os
import shutil
import stat
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

try:
    from galaxia_mail import google_home as gh
except ImportError:                                    # (the same test in Calendar's repository)
    from galaxia_calendar import google_home as gh

MAIL = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.compose",
        "https://www.googleapis.com/auth/gmail.send"]
CAL = ["https://www.googleapis.com/auth/calendar"]
SECRET = "very-secret-value"


class Revoker:
    """Google's revoke endpoint, faked: what was revoked."""

    def __init__(self):
        me = self
        self.revoked = []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                form = dict(urllib.parse.parse_qsl(self.rfile.read(n).decode()))
                me.revoked.append(form.get("token"))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.token_uri = f"http://127.0.0.1:{self.server.server_address[1]}/token"

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def client(cid="123-abc.apps.googleusercontent.com", token_uri="https://oauth2.googleapis.com/token"):
    return {"installed": {"client_id": cid, "client_secret": SECRET, "project_id": "galaxia-mail-and-calendar",
                          "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": token_uri,
                          "redirect_uris": ["http://localhost"]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="gh-home-")
        self.addCleanup(shutil.rmtree, self.home, True)
        self.downloads = tempfile.mkdtemp(prefix="gh-dl-")
        self.addCleanup(shutil.rmtree, self.downloads, True)
        env = mock.patch.dict(os.environ, {gh.DOWNLOADS_ENV: self.downloads})
        env.start()
        self.addCleanup(env.stop)
        self.rev = Revoker()
        self.addCleanup(self.rev.stop)
        self.mail = gh.Shared(self.home, "mail", MAIL)
        self.cal = gh.Shared(self.home, "calendar", CAL)
        self.mail.register()
        self.cal.register()

    def mode(self, *parts):
        return stat.S_IMODE(os.stat(os.path.join(self.home, "google", *parts)).st_mode)

    def browser_downloads(self):
        d = os.path.join(self.home, "apps", "browser", "data", "downloads")
        os.makedirs(d, exist_ok=True)
        return d

    def drop(self, folder, name, value, ago=0.0):
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write(value if isinstance(value, str) else json.dumps(value))
        if ago:
            t = time.time() - ago
            os.utime(path, (t, t))
        return path


class SharedTest(Base):
    def test_one_sign_in_asks_for_every_apps_scopes_and_the_files_are_the_users_only(self):
        self.assertEqual(self.mail.ask_scopes(), MAIL + CAL)
        self.assertEqual(self.cal.ask_scopes(), CAL + MAIL)
        with open(os.path.join(self.home, "google", "apps.json")) as f:
            self.assertEqual(json.load(f)["calendar"]["scopes"], CAL)
        self.mail.set_client(client(token_uri=self.rev.token_uri))
        f = self.mail.save("Dana@Example.com", "rt-1", MAIL + CAL, self.mail.client())
        self.assertEqual((f["address"], f["apps"], f["left"], f["client_id"]),
                         ("dana@example.com", ["mail"], [], "123-abc.apps.googleusercontent.com"))
        self.assertEqual((self.mode(), self.mode("accounts"), self.mode("client.json"),
                          self.mode("accounts", "dana@example.com.json")), (0o700, 0o700, 0o600, 0o600))
        # Calendar takes it up: its scopes were granted too
        g = self.cal.account("dana@example.com")
        self.assertTrue(self.cal.covers(g) and not self.cal.uses(g))
        self.assertEqual(self.cal.join("dana@example.com")["apps"], ["mail", "calendar"])
        self.assertEqual(self.cal.others(self.cal.account("dana@example.com")), ["mail"])
        # a sign-in again of an account it has asks for what it was granted, too
        self.cal.save("kim@example.com", "rt-2", CAL + ["https://www.googleapis.com/auth/drive.file"], self.mail.client())
        self.assertIn("https://www.googleapis.com/auth/drive.file", self.mail.ask_scopes("kim@example.com"))
        self.assertFalse(self.mail.covers(self.mail.account("kim@example.com")))       # (Mail: "Connect")
        sig = self.mail.signature()
        self.mail.token_changed("kim@example.com", "rt-3")                               # (Google gave a new one)
        self.assertEqual(self.cal.account("kim@example.com")["refresh_token"], "rt-3")
        self.assertNotEqual(self.mail.signature(), sig)

    def test_removed_from_one_app_it_stays_for_the_other_and_the_last_revokes_it(self):
        self.mail.set_client(client(token_uri=self.rev.token_uri))
        self.mail.save("dana@example.com", "rt-1", MAIL + CAL, self.mail.client())
        self.cal.join("dana@example.com")
        self.assertEqual(self.mail.leave("dana@example.com"), (["calendar"], False))
        f = self.cal.account("dana@example.com")
        self.assertEqual((f["apps"], f["left"]), (["calendar"], ["mail"]))
        self.assertTrue(self.mail.left(f))                       # (Mail won't take it up again by itself)
        self.assertEqual(self.rev.revoked, [])
        self.assertEqual(self.cal.leave("dana@example.com"), ([], True))
        self.assertIsNone(self.cal.account("dana@example.com"))
        self.assertEqual(self.rev.revoked, ["rt-1"])
        # the user signs in from Mail again: Mail uses it, no longer among those who left it
        self.mail.save("ana@example.com", "rt-9", MAIL, self.mail.client())
        self.mail.leave("ana@example.com")
        self.assertEqual(self.rev.revoked, ["rt-1", "rt-9"])
        self.mail.forget_client()
        self.assertIsNone(self.mail.client())

    def test_what_an_app_kept_before_moves_in(self):
        self.assertEqual(self.mail.take_over(client(), {"dana@example.com": {"refresh_token": "rt-m", "scopes": MAIL[:1]},
                                                       "": {"refresh_token": "rt-x"}}), ["dana@example.com"])
        f = self.mail.account("dana@example.com")
        self.assertEqual((f["refresh_token"], f["apps"], f["scopes"]), ("rt-m", ["mail"], sorted(MAIL)))
        # Calendar's, with another client: kept beside the shared one, for its accounts
        other = client("999-other.apps.googleusercontent.com")
        self.cal.take_over(other, {"dana@example.com": {"refresh_token": "rt-c", "scopes": CAL},
                                   "kim@example.com": {"refresh_token": "rt-k", "scopes": CAL}})
        self.assertEqual(gh.client_id(self.cal.client()), "123-abc.apps.googleusercontent.com")
        f = self.cal.account("dana@example.com")              # (its scopes no wider: the first token stays)
        self.assertEqual((f["refresh_token"], f["apps"]), ("rt-m", ["mail", "calendar"]))
        k = self.cal.account("kim@example.com")
        self.assertEqual(gh.client_id(self.cal.client_of(k)), "999-other.apps.googleusercontent.com")
        self.assertEqual(self.mode("clients", "999-other.apps.googleusercontent.com.json"), 0o600)

    def test_a_client_file_in_the_downloads_is_found_by_its_content(self):
        self.assertIsNone(self.mail.found())
        self.drop(self.downloads, "galaxia-google-client.json", client(), ago=60)            # (any name)
        self.drop(self.downloads, "client_secret_web.json", {"web": client()["installed"]})   # a web client: no
        self.drop(self.downloads, "notes.json", {"installed": {"client_id": "x.apps.example", "client_secret": "s"}})
        self.drop(self.downloads, "big.json", {**client(), "pad": "x" * gh.MOST})              # too big to be one
        self.drop(self.downloads, "client.txt", client())                                       # not a .json
        os.symlink(os.path.join(self.downloads, "galaxia-google-client.json"), os.path.join(self.downloads, "link.json"))
        self.assertEqual(self.mail.found(), {"name": "galaxia-google-client.json", "where": "Downloads"})
        newer = self.drop(self.browser_downloads(), "client_secret_123-abc.apps.googleusercontent.com.json", client())
        self.assertEqual(self.mail.found()["where"], "Browser")                               # (the newest first)
        got = self.mail.take_found("client_secret_123-abc.apps.googleusercontent.com.json", "Browser")
        self.assertEqual(got["installed"]["client_secret"], SECRET)
        self.assertFalse(os.path.exists(newer))                     # the Browser's copy deleted ...
        self.assertTrue(os.path.exists(os.path.join(self.downloads, "galaxia-google-client.json")))  # ... never the user's
        self.assertIsNone(self.mail.found())                         # (a client is kept now)
        self.assertEqual(self.mode("client.json"), 0o600)
        with self.assertRaises(gh.ClientError):
            self.mail.take_found("gone.json", "Downloads")


class AutoSetupTest(Base):
    def setUp(self):
        super().setUp()
        self.asked, self.stopped, self.changes = [], [], []
        self.ok = True
        self.auto = gh.AutoSetup(self.mail, "Mail", "mail_setup", lambda text, said: self.asked.append((text, said)) or self.ok,
                                 lambda: self.stopped.append(1), lambda: self.changes.append(1))

    def report(self, step, state, **more):
        return self.auto.report({"request": self.auto.public()["request"], "step": step, "state": state, **more})

    def test_the_agent_makes_the_client_the_user_does_their_turns_and_the_download_is_picked_up(self):
        self.drop(self.browser_downloads(), "old.json", client("old-1.apps.googleusercontent.com"), ago=3600)
        st = self.auto.start()
        (text, said), = self.asked
        self.assertTrue(text.startswith(f"(Mail · setup: Make a Google sign-in client in the Browser) request {st['request']}"))
        self.assertIn("mail_setup", text)
        self.assertIn('Never tick Google\'s "I agree', text)
        self.assertIn("Download JSON", text.replace("download json", "Download JSON"))
        self.assertNotIn("{tool}", text)
        self.assertEqual(said["kind"], "setup")
        self.assertEqual([s["state"] for s in st["steps"]][:2], ["now", "todo"])
        self.assertIn("Go on", self.report("browser", "done"))
        self.assertIn("Wait in the Browser", self.report("login", "your_turn"))
        self.assertEqual(self.auto.public()["steps"][1]["state"], "your_turn")
        self.report("login", "done", account="dana@example.com")
        self.report("project", "done", project="galaxia-mail-and-calendar-123")
        self.report("apis", "done")
        self.report("consent", "your_turn")
        self.report("consent", "done")
        got = self.report("publish", "your_turn", need="addresses")
        self.assertIn("End your turn", got)
        self.assertEqual(self.auto.public()["need"], "addresses")
        self.auto.answer(["dana@example.com", "dana@home.example"])
        self.assertIn("dana@example.com, dana@home.example", self.asked[-1][0])
        self.report("publish", "done")
        self.report("client", "done")
        self.assertFalse(self.auto.poll())                                       # (the old file isn't its)
        self.assertTrue(self.auto.running())
        self.drop(self.browser_downloads(), "client_secret_123-abc.apps.googleusercontent.com.json", client())
        self.assertIn("has the client now", self.report("download", "done"))
        st = self.auto.public()
        self.assertEqual((st["running"], st["result"], st["account"], st["project"]),
                         (False, "ready", "dana@example.com", "galaxia-mail-and-calendar-123"))
        self.assertTrue(all(s["state"] == "done" for s in st["steps"]))
        self.assertEqual(gh.client_id(self.mail.client()), "123-abc.apps.googleusercontent.com")
        self.assertEqual(sorted(os.listdir(self.browser_downloads())), ["old.json"])
        # the secret is in client.json alone: never in what the panel or the agent was given
        said_all = json.dumps(self.auto.public()) + "".join(t for t, _ in self.asked)
        self.assertNotIn(SECRET, said_all)
        self.assertIn("you're done", self.report("download", "done"))

    def test_cancel_no_browser_failure_and_bad_reports(self):
        self.auto.start()
        self.assertIn("isn't the setup", self.auto.report({"request": "nope", "step": "login", "state": "done"}))
        self.assertIn("step: one of", self.report("everything", "done"))
        self.auto.cancel()
        self.assertEqual(self.stopped, [1])
        self.assertIn("cancelled", self.report("login", "done"))
        self.assertEqual(self.auto.public()["result"], "cancelled")
        self.drop(self.browser_downloads(), "client_secret_x.json", client())
        self.assertFalse(self.auto.poll())                                       # (not taken once cancelled)
        self.auto.start()
        self.report("browser", "failed", note="no_browser")
        st = self.auto.public()
        self.assertEqual((st["running"], st["result"], st["no_browser"]), (False, "failed", True))
        self.auto.dismiss()
        self.assertIsNone(self.auto.public())
        self.ok = False                                                          # the agent can't be reached
        st = self.auto.start()
        self.assertEqual((st["running"], st["result"]), (False, "failed"))
        with self.assertRaises(ValueError):
            self.auto.answer(["dana@example.com"])                               # (nothing is asked)


if __name__ == "__main__":
    unittest.main()
