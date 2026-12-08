"""Signing in to Google: the installed-app OAuth flow (google-auth-oauthlib's Flow) with PKCE and a loopback redirect,
run by the backend. `SignIn.start()` opens a listener on 127.0.0.1 at a free port and gives the consent page's URL,
which the panel opens in a browser tab; Google sends the browser back to the listener with a code, which is exchanged
for tokens (the refresh token among them), handed to `done`."""

import html
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")   # Google may grant scopes in another order or more of them

from google_auth_oauthlib.flow import Flow  # noqa: E402

from galaxia_calendar.google_home import granted  # noqa: E402

WAIT = 600.0              # seconds the listener waits for Google's redirect before it closes


class ClientError(ValueError):
    """The pasted client JSON isn't a Desktop app OAuth client."""


def check_client(config) -> dict:
    """The client JSON the user pasted (Google Cloud console > Credentials > OAuth client ID > Desktop app > Download
    JSON) -> it, checked. ClientError: not one."""
    if not isinstance(config, dict):
        raise ClientError("Paste the JSON file Google gave you for the OAuth client.")
    if "web" in config and "installed" not in config:
        raise ClientError("This is a Web application client. Create one of type \"Desktop app\" instead.")
    inner = config.get("installed")
    if not isinstance(inner, dict):
        raise ClientError("This doesn't look like an OAuth client file: it has no \"installed\" section. Download the "
                          "JSON of a \"Desktop app\" OAuth client.")
    for k in ("client_id", "client_secret"):
        if not inner.get(k):
            raise ClientError(f"The client file has no {k}.")
    return {"installed": {"auth_uri": "https://accounts.google.com/o/oauth2/auth",
                          "token_uri": "https://oauth2.googleapis.com/token", **inner}}


class SignIn:
    def __init__(self, client: dict, scopes, done: Callable[[Optional[dict], str], None], hint: str = ""):
        """`done(saved, error)`: called once, with the sign-in to keep ({client, token, refresh_token, expiry,
        scopes}) or why it failed. `hint`: the account's address, when signing in to one again (Google offers it
        first)."""
        self.client, self.scopes, self._done, self.hint = client, list(scopes), done, hint
        self.server: Optional[HTTPServer] = None
        self.flow: Optional[Flow] = None
        self._finished = threading.Event()

    def start(self) -> str:
        """The listener opened -> the consent page's URL."""
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - http.server's name
                q = parse_qs(urlparse(self.path).query)
                if not q.get("code") and not q.get("error"):
                    self.send_response(404)
                    self.end_headers()
                    return
                ok, said = me._take(q)
                body = _page(ok, said).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        port = self.server.server_address[1]
        self.flow = Flow.from_client_config(self.client, scopes=self.scopes, redirect_uri=f"http://127.0.0.1:{port}/",
                                            autogenerate_code_verifier=True)
        more = {"login_hint": self.hint} if self.hint else {}
        url, self.state = self.flow.authorization_url(access_type="offline", prompt="consent select_account",
                                                      include_granted_scopes="true", **more)
        threading.Thread(target=self._serve, name="calendar-signin", daemon=True).start()
        return url

    def _serve(self) -> None:
        srv = self.server
        srv.timeout = 1.0
        waited = 0.0
        while not self._finished.is_set() and waited < WAIT:
            srv.handle_request()
            waited += 1.0
        srv.server_close()
        if not self._finished.is_set():
            self._finish(None, "The sign-in wasn't finished in time. Try again.")

    def _take(self, q: dict):
        if self._finished.is_set():
            return False, "This sign-in is over. Go back to the Calendar panel."
        if q.get("error"):
            why = q["error"][0]
            self._finish(None, "You didn't allow access." if why == "access_denied" else f"Google said: {why}")
            return False, "Calendar wasn't given access."
        if (q.get("state") or [""])[0] != self.state:
            return False, "This sign-in link doesn't match. Start again from the Calendar panel."
        try:
            self.flow.fetch_token(code=q["code"][0])
        except Exception as exc:  # noqa: BLE001 - said to the user
            self._finish(None, f"Google didn't give the tokens: {exc}")
            return False, "Signing in failed."
        c = self.flow.credentials
        if not c.refresh_token:
            self._finish(None, "Google gave no refresh token. Remove Calendar's access in your Google account and try "
                               "again.")
            return False, "Signing in failed."
        self._finish({"client": self.client, "token": c.token, "refresh_token": c.refresh_token,
                      "expiry": c.expiry.isoformat() + "Z" if c.expiry else None,
                      "scopes": granted(self.flow, self.scopes)}, "")
        return True, "Calendar is connected."

    def _finish(self, saved: Optional[dict], error: str) -> None:
        if self._finished.is_set():
            return
        self._finished.set()
        self._done(saved, error)

    def cancel(self) -> None:
        self._finished.set()


def _page(ok: bool, said: str) -> str:
    color = "#1a7f37" if ok else "#b42318"
    return ("<!doctype html><meta charset=utf-8><title>Calendar</title>"
            "<body style=\"font:16px system-ui;margin:15vh auto;max-width:420px;text-align:center;color:#222\">"
            f"<h1 style=\"font-size:20px;color:{color}\">{html.escape(said)}</h1>"
            "<p>You can close this tab and go back to Galaxia.</p></body>")
