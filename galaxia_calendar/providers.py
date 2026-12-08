"""The provider layer: one interface in front of the calendar service, so another (CalDAV, Outlook) can be added later.

Two providers now: `google` (google.py: Google Calendar's REST API, signed in with the user's own OAuth client) and
`sample` (sample.py: a made-up calendar with "now"-relative events, for trying the app on a scratch platform and for
its browser tests; chosen by GALAXIA_CALENDAR_PROVIDER=sample, never offered in the panel).

Events and calendars keep Google Calendar's JSON shape (its Events and CalendarList resources) whatever the provider:
the rest of the app reads that one shape."""

import os
from typing import Dict, List, Optional, Tuple

PROVIDER_ENV = "GALAXIA_CALENDAR_PROVIDER"


class ProviderError(Exception):
    """The service refused or failed a request; `str()` says why, in words the panel can show."""


class AuthError(ProviderError):
    """The sign-in no longer works (token expired and not refreshable, or revoked): the user signs in again."""


class OfflineError(ProviderError):
    """The service can't be reached (no network, the computer just woke): tried again later."""


class SyncReset(ProviderError):
    """A sync token the service no longer takes (Google's 410): the calendar is fetched whole again."""


class NotShared(ProviderError):
    """Someone else's calendar the account can't read: not shared with it, or no such calendar (Google's 403, 404).
    Its free/busy may still be shared."""


class Provider:
    """What every provider gives (each method may raise a ProviderError)."""
    name = ""

    def account(self) -> Dict[str, str]:
        """{email, name, timezone, week_start}: who is signed in, their time zone (IANA) and week start (0 Sunday, 1
        Monday, 6 Saturday)."""
        raise NotImplementedError

    def calendars(self) -> List[dict]:
        """The user's calendars, Google's CalendarList entries: {id, summary, backgroundColor, foregroundColor,
        selected, primary, accessRole, defaultReminders, timeZone}."""
        raise NotImplementedError

    def changes(self, cal: str, token: Optional[str], since_ms: int) -> Tuple[List[dict], Optional[str]]:
        """A calendar's events changed since `token` (None: all of them from `since_ms` on, series whole), and the
        token for next time. Cancelled ones come with status "cancelled". SyncReset: start again without a token."""
        raise NotImplementedError

    def insert(self, cal: str, event: dict, notify: bool = True, conference: bool = False) -> dict:
        raise NotImplementedError

    def patch(self, cal: str, eid: str, fields: dict, notify: bool = True, conference: bool = False) -> dict:
        """`fields` of event `eid` (a series, a single event, or one occurrence by its instance id) changed."""
        raise NotImplementedError

    def delete(self, cal: str, eid: str, notify: bool = True) -> None:
        raise NotImplementedError

    def move(self, cal: str, eid: str, to: str) -> dict:
        """The event moved to calendar `to`."""
        raise NotImplementedError

    def freebusy(self, ids: List[str], t0_ms: int, t1_ms: int) -> Dict[str, dict]:
        """Busy times of people (their addresses) or calendars between two moments: {id: {busy: [[start_ms, end_ms]],
        error}} -- `error` when the service can't say (not shared, unknown)."""
        raise NotImplementedError

    def read(self, cal: str, t0_ms: int, t1_ms: int) -> dict:
        """Someone else's calendar (a person's address, or a calendar's id) between two moments, its series expanded
        into their occurrences: {access: owner | writer | reader | freeBusyReader, name, events: [Google's events]}.
        NotShared: the account can't see its events."""
        raise NotImplementedError

    def subscribe(self, cal: str) -> dict:
        """Someone else's calendar added to the account's calendar list (Google's "Other calendars") -> its
        CalendarList entry. NotShared: nothing of it is shared with the account."""
        raise NotImplementedError

    def unsubscribe(self, cal: str) -> None:
        """A calendar taken off the account's calendar list; nothing in it changes. NotShared: not in the list."""
        raise NotImplementedError

    def close(self) -> None:
        pass


def chosen() -> str:
    """The provider the environment names: "sample" (for trying the app, and its tests), else "google"."""
    return "sample" if os.environ.get(PROVIDER_ENV, "").strip().lower() == "sample" else "google"
