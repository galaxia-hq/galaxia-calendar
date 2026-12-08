"""A fake Google for Calendar's tests: OAuth's token endpoint and the parts of the Calendar API the app uses, served
over HTTP on 127.0.0.1 in the test's process, so the app's real Google provider (google.py: google-auth's
AuthorizedSession) and sign-in (oauth.py: google-auth-oauthlib's Flow) run against it unchanged. Never Google's servers.

    g = FakeGoogle().start()          # g.origin: http://127.0.0.1:<port>
    g.client()                        # a Desktop app client's JSON, its auth_uri and token_uri here
    g.saved()                         # a kept sign-in (credentials.json's), its tokens valid
    g.expire_tokens()                 # every access token refused from now on (401): refreshed by the app
    g.revoke()                        # the refresh token refused too (invalid_grant): sign in again
    g.offline = True                  # every request fails to connect
    g.add(cal, event) / g.change(cal, eid, **fields) / g.cancel(cal, eid)   # someone else's change
    g.calls                           # [(method, path)] of every API call

Several Google accounts, as Google has them: g.add_account(OTHER, "Dana at home") adds one, with its own primary
calendar and calendar list; g.saved(email=OTHER), g.consent(url, email=OTHER), g.revoke(OTHER) and
g.expire_tokens(OTHER) act on one. An access token is its account's: the calendar list and settings are that
account's. Events are kept by calendar id, as Google keeps calendars: an invitation to two accounts is a copy in each
one's primary calendar, by the same id (g.invite).

Other people's calendars, shared with the accounts more or less: g.share(address, name, role, events) with role reader
(their events read with events.list, which says accessRole), freeBusyReader (events.list refused, 403; free/busy from
g.busy) or none (events.list 404, free/busy notFound). calendarList insert (POST) adds one to an account's list,
calendarList delete (DELETE) takes one off.

Run on its own, for the browser tests of signing in (`python tests/fake_google.py --port N`, playwright.config.ts):
two accounts with a few events, and Google's consent page played -- /o/oauth2/auth sends the browser straight back
to the app's listener with a code, as the account its login_hint names, else as the one /_fake/as chose -- plus
what a test turns: POST /_fake/as?email=, /_fake/revoke?email=, /_fake/offline?on=1|0, /_fake/hold?on=1|0 (the
consent page then waits, as a user who hasn't chosen yet), and GET /_fake/client (the client's JSON).
"""
import copy
import json
import secrets
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

ME = "dana.reyes@example.com"
TEAM = "team@group.example.com"
OTHER = "dana@home.example"


class FakeGoogle:
    def __init__(self):
        self.lock = threading.RLock()
        self.v = 1
        self.calendars = [
            {"id": ME, "summary": ME, "summaryOverride": "Dana Reyes", "primary": True, "accessRole": "owner",
             "backgroundColor": "#039be5", "foregroundColor": "#ffffff", "selected": True, "timeZone": "America/New_York",
             "defaultReminders": [{"method": "popup", "minutes": 10}]},
            {"id": TEAM, "summary": "Team", "accessRole": "reader", "backgroundColor": "#33b679",
             "foregroundColor": "#ffffff", "selected": True, "timeZone": "America/New_York", "defaultReminders": []},
        ]
        self.events = {ME: {}, TEAM: {}}
        self.lists = {ME: self.calendars}    # account -> its calendar list
        self.zones = {ME: "America/New_York"}
        self.busy = {}                       # address -> [(start iso, end iso)]
        self.shared = {}                     # someone else's calendar (their address) -> {name, role}
        self.tokens = {}                     # access token -> expires at
        self.owner = {}                      # access token -> its account
        self.refresh_tokens = {"rt-good"}
        self.rt_owner = {"rt-good": ME}
        self.codes = {}                      # code -> code_challenge
        self.code_owner = {}                 # code -> the account that consented
        self.code_scopes = {}                # code -> the scopes its consent page asked for (granted, as Google does)
        self.revoked = []                    # refresh tokens revoked (POST /revoke), in order
        self.calls = []
        self.offline = False
        self.server = None
        self.sent_updates = []

    # -- running

    def start(self):
        g = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _go(self, method):
                u = urlparse(self.path)
                if g.offline and not u.path.startswith("/_fake/"):
                    self.connection.close()
                    return
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                if u.path.startswith("/_fake/") or u.path == "/o/oauth2/auth":
                    return g.play(self, method, u.path, parse_qs(u.query))
                status, body = g.handle(method, u.path, parse_qs(u.query), raw, self.headers)
                data = json.dumps(body).encode() if body is not None else b""
                self.send_response(status)
                if data:
                    self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._go("GET")

            def do_POST(self):
                self._go("POST")

            def do_PATCH(self):
                self._go("PATCH")

            def do_DELETE(self):
                self._go("DELETE")

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), H)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    # -- played for the browser tests (module doc)

    port = 0
    consent_as = ME
    hold = False

    def play(self, h, method, path, q):
        def reply(status, body=b"", kind="text/plain", where=None):
            h.send_response(status)
            if where:
                h.send_header("Location", where)
            h.send_header("Content-Type", kind)
            h.send_header("Content-Length", str(len(body)))
            h.end_headers()
            h.wfile.write(body)
        one = lambda k: (q.get(k) or [""])[0]  # noqa: E731
        if path == "/o/oauth2/auth":
            if self.hold:
                return reply(200, b"<!doctype html><title>Sign in</title><p>Choose an account (held by the test)", "text/html")
            who = one("login_hint") if one("login_hint") in self.lists else self.consent_as
            code = "code-" + secrets.token_hex(4)
            self.codes[code] = one("code_challenge")
            self.code_owner[code] = who
            self.code_scopes[code] = one("scope")
            sep = "&" if "?" in one("redirect_uri") else "?"
            return reply(302, where=f"{one('redirect_uri')}{sep}code={code}&state={one('state')}"
                                    f"&scope=https://www.googleapis.com/auth/calendar")
        if path == "/_fake/client":
            return reply(200, json.dumps(self.client()).encode(), "application/json")
        if method != "POST":
            return reply(404)
        if path == "/_fake/as":
            self.consent_as = one("email") or ME
        elif path == "/_fake/revoke":
            self.revoke(one("email") or None)
        elif path == "/_fake/offline":
            self.offline = one("on") == "1"
        elif path == "/_fake/hold":
            self.hold = one("on") == "1"
        else:
            return reply(404)
        return reply(200, b"ok")

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def client(self):
        return {"installed": {"client_id": "cid.apps.example", "client_secret": "csecret", "project_id": "demo",
                              "auth_uri": f"{self.origin}/o/oauth2/auth", "token_uri": f"{self.origin}/token",
                              "redirect_uris": ["http://localhost"]}}

    def add_account(self, email, name, tz="America/New_York", more_calendars=()):
        """Another Google account: its primary calendar (by its address) and calendar list."""
        with self.lock:
            prim = {"id": email, "summary": email, "summaryOverride": name, "primary": True, "accessRole": "owner",
                    "backgroundColor": "#0b8043", "foregroundColor": "#ffffff", "selected": True, "timeZone": tz,
                    "defaultReminders": [{"method": "popup", "minutes": 10}]}
            self.lists[email] = [prim, *more_calendars]
            self.events.setdefault(email, {})
            for c in more_calendars:
                self.events.setdefault(c["id"], {})
            self.zones[email] = tz
            rt = f"rt-{email}"
            self.refresh_tokens.add(rt)
            self.rt_owner[rt] = email
        return self

    def saved(self, token=None, email=ME):
        tok = token or self.issue(email)
        rt = "rt-good" if email == ME else f"rt-{email}"
        return {"client": self.client(), "token": tok, "refresh_token": rt,
                "expiry": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + 3000)) + "Z",
                "scopes": ["https://www.googleapis.com/auth/calendar"]}

    def issue(self, email=ME):
        t = "at-" + secrets.token_hex(8)
        self.tokens[t] = time.time() + 3600
        self.owner[t] = email
        return t

    def expire_tokens(self, email=None):
        for t in [t for t, e in self.owner.items() if email is None or e == email]:
            self.tokens.pop(t, None)

    def revoke(self, email=None):
        self.expire_tokens(email)
        for rt in [rt for rt, e in self.rt_owner.items() if email is None or e == email]:
            self.refresh_tokens.discard(rt)

    def share(self, email, name, role, events=()):
        """Someone else's calendar, shared with every account here as `role`: reader | freeBusyReader | none."""
        with self.lock:
            self.shared[email] = {"name": name, "role": role}
            if role != "none":
                self.events.setdefault(email, {})
                for e in events:
                    x = copy.deepcopy(e)
                    x.setdefault("status", "confirmed")
                    x.setdefault("organizer", {"email": email, "displayName": name})
                    self.events[email][x["id"]] = self._bump(x)
        return self

    def invite(self, cals, event):
        """One event in several calendars (an invitation to two accounts): a copy in each, by the same id."""
        with self.lock:
            e = copy.deepcopy(event)
            e.setdefault("id", "g" + uuid.uuid4().hex[:10])
            e.setdefault("iCalUID", f"{e['id']}@google.com")
            for cal in cals:
                x = copy.deepcopy(e)
                for a in x.get("attendees") or []:
                    if a.get("email") == cal:
                        a["self"] = True
                if (x.get("organizer") or {}).get("email") == cal:
                    x["organizer"] = {**x["organizer"], "self": True}
                self.events[cal][x["id"]] = self._bump(x)
            return e

    # -- someone else's changes

    def _bump(self, e):
        self.v += 1
        e["_v"] = self.v
        e["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()) + f"#{self.v}"
        e["etag"] = f'"{self.v}"'
        return e

    def add(self, cal, event):
        with self.lock:
            e = copy.deepcopy(event)
            e.setdefault("id", "g" + uuid.uuid4().hex[:10])
            e.setdefault("status", "confirmed")
            self.events[cal][e["id"]] = self._bump(e)
            return e

    def change(self, cal, eid, **fields):
        with self.lock:
            e = self.events[cal][eid]
            e.update(fields)
            self._bump(e)

    def cancel(self, cal, eid):
        self.change(cal, eid, status="cancelled")

    # -- requests

    def handle(self, method, path, q, raw, headers):
        if path == "/token":
            return self._token(parse_qs(raw.decode()))
        if path == "/revoke":
            tok = (parse_qs(raw.decode()).get("token") or [""])[0]
            with self.lock:
                self.revoked.append(tok)
                self.refresh_tokens.discard(tok)
            return 200, {}
        with self.lock:
            self.calls.append((method, path))
        auth = headers.get("Authorization", "")
        tok = auth[7:] if auth.startswith("Bearer ") else ""
        if self.tokens.get(tok, 0) < time.time():
            return 401, {"error": {"code": 401, "message": "Request had invalid authentication credentials."}}
        if not path.startswith("/calendar/v3/"):
            return 404, {"error": {"message": "not found"}}
        parts = [unquote(p) for p in path[len("/calendar/v3/"):].split("/")]
        body = json.loads(raw) if raw else {}
        with self.lock:
            return self._api(method, parts, q, body, self.owner.get(tok, ME))

    def _token(self, form):
        grant = (form.get("grant_type") or [""])[0]
        if grant == "authorization_code":
            code = (form.get("code") or [""])[0]
            if code not in self.codes or not form.get("code_verifier"):
                return 400, {"error": "invalid_grant"}
            del self.codes[code]
            who = self.code_owner.pop(code, ME)
            scope = self.code_scopes.pop(code, "") or "https://www.googleapis.com/auth/calendar"
            rt = "rt-good" if who == ME else f"rt-{who}"
            self.refresh_tokens.add(rt)
            self.rt_owner[rt] = who
            return 200, {"access_token": self.issue(who), "refresh_token": rt, "expires_in": 3599,
                         "scope": scope, "token_type": "Bearer"}
        if grant == "refresh_token":
            rt = (form.get("refresh_token") or [""])[0]
            if rt not in self.refresh_tokens:
                return 400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
            return 200, {"access_token": self.issue(self.rt_owner.get(rt, ME)), "expires_in": 3599,
                         "token_type": "Bearer", "scope": "https://www.googleapis.com/auth/calendar"}
        return 400, {"error": "unsupported_grant_type"}

    def consent(self, auth_url, email=ME):
        """The user allowing access on the consent page, as `email` -> the redirect's query: {code, state} (a code
        issued)."""
        q = parse_qs(urlparse(auth_url).query)
        code = "code-" + secrets.token_hex(4)
        self.codes[code] = q.get("code_challenge", [""])[0]
        self.code_owner[code] = email
        self.code_scopes[code] = q.get("scope", [""])[0]
        return {"code": code, "state": q["state"][0], "redirect_uri": q["redirect_uri"][0],
                "code_challenge": q.get("code_challenge", [""])[0], "access_type": q.get("access_type", [""])[0],
                "prompt": q.get("prompt", [""])[0], "login_hint": q.get("login_hint", [""])[0]}

    @staticmethod
    def _out(e):
        return {k: v for k, v in e.items() if not k.startswith("_")}

    def _api(self, method, p, q, body, who=ME):
        if p[:3] == ["users", "me", "calendarList"]:
            mine = self.lists.setdefault(who, [])
            if method == "POST" and len(p) == 3:             # calendarList.insert: someone else's calendar added
                cid = body.get("id") or ""
                have = next((c for c in mine if c["id"] == cid), None)
                if have is not None:
                    return 200, copy.deepcopy(have)
                s = self.shared.get(cid)
                if s is None or s["role"] == "none":
                    return 404, {"error": {"code": 404, "message": "Not Found"}}
                entry = {"id": cid, "summary": cid, "accessRole": s["role"], "backgroundColor": "#9e69af",
                         "foregroundColor": "#ffffff", "selected": bool(body.get("selected")),
                         "timeZone": "America/New_York", "defaultReminders": []}
                mine.append(entry)
                return 200, copy.deepcopy(entry)
            if method == "DELETE" and len(p) == 4:           # calendarList.delete
                at = next((i for i, c in enumerate(mine) if c["id"] == p[3]), None)
                if at is None:
                    return 404, {"error": {"code": 404, "message": "Not Found"}}
                if mine[at].get("primary"):
                    return 400, {"error": {"code": 400, "message": "Cannot remove the primary calendar"}}
                del mine[at]
                return 204, None
            return 200, {"items": copy.deepcopy(mine)}
        if p[:3] == ["users", "me", "settings"]:
            return 200, {"value": {"timezone": self.zones.get(who, "America/New_York"), "weekStart": "0"}.get(p[3], "")}
        if p == ["freeBusy"]:
            out = {}
            for item in body.get("items") or []:
                i = item["id"]
                if (i not in self.busy and i not in self.events) or (self.shared.get(i) or {}).get("role") == "none":
                    out[i] = {"busy": [], "errors": [{"domain": "global", "reason": "notFound"}]}
                else:
                    out[i] = {"busy": [{"start": s, "end": e} for s, e in self.busy.get(i, [])]}
            return 200, {"calendars": out}
        if p[0] == "calendars" and len(p) >= 3 and p[2] == "events":
            cal = p[1]
            s = self.shared.get(cal)
            if s is not None and s["role"] != "reader":      # someone's calendar not shared in full: 403 / 404
                return (403, {"error": {"code": 403, "message": "Forbidden"}}) if s["role"] == "freeBusyReader" \
                    else (404, {"error": {"code": 404, "message": "Not Found"}})
            if cal not in self.events:
                return 404, {"error": {"code": 404, "message": "Not Found"}}
            evs = self.events[cal]
            if len(p) == 3 and method == "GET":
                token = (q.get("syncToken") or [None])[0]
                if token == "gone":
                    return 410, {"error": {"code": 410, "message": "Sync token is no longer valid"}}
                if token is not None:
                    items = [self._out(e) for e in evs.values() if e.get("_v", 0) > int(token)]
                else:
                    items = [self._out(e) for e in evs.values() if e.get("status") != "cancelled"]
                if s is not None and token is None and q.get("timeMax"):   # (someone's calendar read for a range)
                    lo, hi = q["timeMin"][0], q["timeMax"][0]
                    items = [e for e in items if _utc(e["end"]) > lo and _utc(e["start"]) < hi]
                return 200, {"items": items, "nextSyncToken": str(self.v),
                             "accessRole": s["role"] if s else "owner", "summary": cal}
            if len(p) == 3 and method == "POST":
                e = copy.deepcopy(body)
                e["id"] = "g" + uuid.uuid4().hex[:10]
                e.setdefault("status", "confirmed")
                e["organizer"] = {"email": who, "self": True}
                if (e.get("conferenceData") or {}).get("createRequest"):
                    e["hangoutLink"] = "https://meet.google.com/abc-defg-hij"
                    e["conferenceData"] = {"entryPoints": [{"entryPointType": "video", "uri": e["hangoutLink"]}],
                                           "conferenceSolution": {"name": "Google Meet"}}
                self.sent_updates.append((q.get("sendUpdates") or [""])[0])
                evs[e["id"]] = self._bump(e)
                return 200, self._out(e)
            eid = p[3]
            if len(p) == 5 and p[4] == "move":
                dest = q["destination"][0]
                e = evs.pop(eid)
                self.events[dest][eid] = self._bump(e)
                gone = copy.deepcopy(e)
                gone["status"] = "cancelled"
                evs[eid + "_moved"] = self._bump({"id": eid, "status": "cancelled"})
                return 200, self._out(e)
            e = evs.get(eid)
            if e is None and "_" in eid and eid.rsplit("_", 1)[0] in evs:          # an occurrence: made an exception
                series = evs[eid.rsplit("_", 1)[0]]
                stamp = eid.rsplit("_", 1)[1]
                e = {k: copy.deepcopy(v) for k, v in series.items() if k not in ("recurrence", "id", "_v")}
                orig = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}T{stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}Z"
                e.update({"id": eid, "recurringEventId": series["id"], "originalStartTime": {"dateTime": orig}})
                evs[eid] = e
            if e is None:
                return 404, {"error": {"code": 404, "message": "Not Found"}}
            if method == "GET":
                return 200, self._out(e)
            if method == "PATCH":
                for k, v in body.items():
                    if v is None:
                        e.pop(k, None)
                    else:
                        e[k] = v
                self.sent_updates.append((q.get("sendUpdates") or [""])[0])
                self._bump(e)
                return 200, self._out(e)
            if method == "DELETE":
                e["status"] = "cancelled"
                self._bump(e)
                return 204, None
        return 404, {"error": {"message": f"no route {method} {'/'.join(p)}"}}


def _utc(when):
    """An event's start or end -> its UTC time, as Google's timeMin / timeMax are written (compared as text)."""
    from datetime import datetime, timezone
    if "date" in when:
        return when["date"] + "T00:00:00Z"
    return datetime.fromisoformat(when["dateTime"].replace("Z", "+00:00")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seeded(port: int) -> "FakeGoogle":
    """The fake the browser tests sign in to: two accounts, a few events around today in each."""
    from datetime import datetime, timedelta, timezone
    g = FakeGoogle()
    g.port = port
    g.add_account(OTHER, "Dana at home")
    try:                                    # the browser tests' clock (the platform's, held), else now
        from galaxia.testing.home import NOW
        now = datetime.fromtimestamp(NOW, timezone.utc).replace(minute=0, second=0, microsecond=0)
    except ImportError:
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    def at(hours):
        return {"dateTime": (now + timedelta(hours=hours)).isoformat()}
    g.add(ME, {"id": "plan", "summary": "Planning", "start": at(2), "end": at(3), "organizer": {"email": ME, "self": True}})
    g.add(TEAM, {"id": "sync", "summary": "Team sync", "start": at(26), "end": at(27)})
    g.add(OTHER, {"id": "piano", "summary": "Piano lesson", "start": at(4), "end": at(5),
                  "organizer": {"email": OTHER, "self": True}})
    return g


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="a fake Google for the browser tests (module doc)")
    ap.add_argument("--port", type=int, required=True)
    g = _seeded(ap.parse_args().port).start()
    print(f"fake Google on {g.origin}", flush=True)
    threading.Event().wait()
