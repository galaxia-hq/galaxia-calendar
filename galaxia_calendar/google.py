"""Google Calendar, through its REST API (v3), with the user's own OAuth client: google-auth's Credentials refreshed by
its AuthorizedSession, the calls made with that session (no client library). Scope: calendar (events, calendar list,
free/busy).

GALAXIA_CALENDAR_GOOGLE (tests only): the origin of a fake Google, in place of www.googleapis.com."""

import os
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials

from galaxia_calendar.providers import AuthError, NotShared, OfflineError, Provider, ProviderError, SyncReset
from galaxia_calendar.times import UTC, ms

SCOPES = ["https://www.googleapis.com/auth/calendar"]
API = "https://www.googleapis.com/calendar/v3"
BASE_ENV = "GALAXIA_CALENDAR_GOOGLE"
TIMEOUT = 30
PAGE = 2500


def api_base() -> str:
    base = os.environ.get(BASE_ENV, "").rstrip("/")
    return f"{base}/calendar/v3" if base else API


def credentials_of(saved: dict) -> Credentials:
    """The saved sign-in (credentials.json) -> google-auth Credentials."""
    client = saved["client"].get("installed") or saved["client"].get("web") or {}
    expiry = None
    if saved.get("expiry"):
        try:
            expiry = datetime.fromisoformat(saved["expiry"].replace("Z", "+00:00")).astimezone(UTC).replace(tzinfo=None)
        except ValueError:
            expiry = None
    return Credentials(token=saved.get("token"), refresh_token=saved.get("refresh_token"),
                       token_uri=client.get("token_uri") or "https://oauth2.googleapis.com/token",
                       client_id=client.get("client_id"), client_secret=client.get("client_secret"),
                       scopes=saved.get("scopes") or SCOPES, expiry=expiry)


class Google(Provider):
    name = "google"

    def __init__(self, creds: Credentials, on_token: Optional[Callable[[Credentials], None]] = None,
                 base: Optional[str] = None):
        self.creds = creds
        self.base = (base or api_base()).rstrip("/")
        self.session = AuthorizedSession(creds)
        self._on_token = on_token
        self._token = creds.token

    # -- the requests

    def _call(self, method: str, path: str, params: Optional[dict] = None, body: Optional[dict] = None,
              others: bool = False) -> dict:
        """One request -> its JSON. `others`: a calendar of someone else's, its 403 and 404 NotShared."""
        url = path if path.startswith("http") else f"{self.base}/{path.lstrip('/')}"
        try:
            r = self.session.request(method, url, params=params, json=body, timeout=TIMEOUT)
        except RefreshError as exc:
            raise AuthError(_refresh_why(exc)) from None
        except (requests.ConnectionError, requests.Timeout, TransportError) as exc:
            raise OfflineError(f"Google Calendar can't be reached ({type(exc).__name__})") from None
        if self.creds.token != self._token:              # refreshed: kept, so a restart doesn't refresh again
            self._token = self.creds.token
            if self._on_token:
                self._on_token(self.creds)
        if r.status_code == 401:
            raise AuthError("Google refused the sign-in: sign in again")
        if r.status_code == 410:
            raise SyncReset("sync token expired")
        if others and r.status_code in (403, 404) and "insufficient" not in r.text.lower():
            raise NotShared("not shared with this account")
        if r.status_code >= 400:
            raise ProviderError(_error_text(r))
        if r.status_code == 204 or not r.content:
            return {}
        return r.json()

    # -- Provider

    def account(self) -> Dict[str, str]:
        tz = self._call("GET", "users/me/settings/timezone").get("value") or ""
        try:
            ws = int(self._call("GET", "users/me/settings/weekStart").get("value") or 0)
        except (ProviderError, ValueError):
            ws = 0
        prim = next((c for c in self.calendars() if c.get("primary")), {})
        return {"email": prim.get("id", ""), "name": prim.get("summaryOverride") or prim.get("summary") or "",
                "timezone": tz or prim.get("timeZone") or "", "week_start": ws}

    def calendars(self) -> List[dict]:
        out, page = [], None
        while True:
            got = self._call("GET", "users/me/calendarList", {"maxResults": 250, **({"pageToken": page} if page else {})})
            out += got.get("items") or []
            page = got.get("nextPageToken")
            if not page:
                return out

    def changes(self, cal: str, token: Optional[str], since_ms: int) -> Tuple[List[dict], Optional[str]]:
        params = {"maxResults": PAGE, "showDeleted": "true", "singleEvents": "false"}
        if token:
            params["syncToken"] = token
        else:
            params["timeMin"] = datetime.fromtimestamp(since_ms / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        items, page = [], None
        while True:
            got = self._call("GET", f"calendars/{quote(cal, safe='')}/events",
                             {**params, **({"pageToken": page} if page else {})})
            items += got.get("items") or []
            page = got.get("nextPageToken")
            if not page:
                return items, got.get("nextSyncToken")

    def insert(self, cal: str, event: dict, notify: bool = True, conference: bool = False) -> dict:
        return self._call("POST", f"calendars/{quote(cal, safe='')}/events",
                          {"sendUpdates": "all" if notify else "none", "conferenceDataVersion": 1}, event)

    def patch(self, cal: str, eid: str, fields: dict, notify: bool = True, conference: bool = False) -> dict:
        return self._call("PATCH", f"calendars/{quote(cal, safe='')}/events/{quote(eid, safe='')}",
                          {"sendUpdates": "all" if notify else "none", "conferenceDataVersion": 1}, fields)

    def delete(self, cal: str, eid: str, notify: bool = True) -> None:
        self._call("DELETE", f"calendars/{quote(cal, safe='')}/events/{quote(eid, safe='')}",
                   {"sendUpdates": "all" if notify else "none"})

    def move(self, cal: str, eid: str, to: str) -> dict:
        return self._call("POST", f"calendars/{quote(cal, safe='')}/events/{quote(eid, safe='')}/move",
                          {"destination": to})

    def read(self, cal: str, t0_ms: int, t1_ms: int) -> dict:
        params = {"timeMin": _iso(t0_ms), "timeMax": _iso(t1_ms), "singleEvents": "true", "orderBy": "startTime",
                  "maxResults": PAGE}
        items, page = [], None
        while True:
            got = self._call("GET", f"calendars/{quote(cal, safe='')}/events",
                             {**params, **({"pageToken": page} if page else {})}, others=True)
            items += got.get("items") or []
            page = got.get("nextPageToken")
            if not page:
                return {"access": got.get("accessRole") or "reader", "name": got.get("summary") or "", "events": items}

    def subscribe(self, cal: str) -> dict:
        return self._call("POST", "users/me/calendarList", body={"id": cal, "selected": True}, others=True)

    def unsubscribe(self, cal: str) -> None:
        self._call("DELETE", f"users/me/calendarList/{quote(cal, safe='')}", others=True)

    def freebusy(self, ids: List[str], t0_ms: int, t1_ms: int) -> Dict[str, dict]:
        iso = _iso
        got = self._call("POST", "freeBusy", body={"timeMin": iso(t0_ms), "timeMax": iso(t1_ms),
                                                   "items": [{"id": i} for i in ids]})
        out = {}
        for i in ids:
            c = (got.get("calendars") or {}).get(i) or {}
            errs = [e.get("reason", "") for e in c.get("errors") or []]
            busy = [[ms(_parse(b["start"])), ms(_parse(b["end"]))] for b in c.get("busy") or []]
            out[i] = {"busy": busy, "error": _busy_why(errs) if errs else ""}
        return out

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:  # noqa: BLE001 - closing only
            pass


def _iso(v: int) -> str:
    return datetime.fromtimestamp(v / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _busy_why(reasons: List[str]) -> str:
    if "notFound" in reasons:
        return "not found"
    if "groupTooBig" in reasons or "tooManyCalendarsRequested" in reasons:
        return "too many"
    return "not shared"


def _refresh_why(exc: RefreshError) -> str:
    text = str(exc)
    if "invalid_grant" in text:
        return "Your Google sign-in expired or was revoked: sign in again"
    if "invalid_client" in text or "unauthorized_client" in text:
        return "Google no longer accepts this OAuth client: sign in again with a new one"
    return f"Google refused to refresh the sign-in ({text[:120]}): sign in again"


def _error_text(r) -> str:
    try:
        err = r.json().get("error") or {}
        msg = err.get("message") if isinstance(err, dict) else str(err)
    except ValueError:
        msg = r.text[:200]
    if r.status_code == 403 and msg and "insufficient" in msg.lower():
        return "The sign-in lacks Calendar access: sign in again and allow it"
    if r.status_code == 404:
        return "Google Calendar has no such event or calendar (it may have been deleted)"
    if r.status_code == 429 or (r.status_code == 403 and msg and "rate" in msg.lower()):
        return "Google Calendar asked to slow down: try again in a minute"
    return f"Google Calendar: {msg or r.status_code}"
