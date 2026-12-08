"""Calendar's backend core: the user's accounts -- any number of Google accounts, each signed in with the same OAuth
client (kept once) and a token of its own, each syncing and reconnecting on its own, so one expiring or offline never
stops the others -- the sync, what the panel and agents read (occurrences expanded from the cache: every account's
shown calendars in one grid, an event two accounts share drawn once and marked with both), and the writes the user
makes, each through the account its calendar belongs to. The agents' side (asks of its own agent, proposals, notes,
telling) is in assist.py; the routes and tools are registered in backend.py.

A calendar is keyed "<account>|<calendar id>" (ckey): two accounts may hold a calendar of the same id. The one
account kept before there could be several becomes the first account on the first start (Core._migrate).

The OAuth client and each account's refresh token are shared with the other apps that use Google (Mail), in the
Galaxia home (google_home.py: <home>/google/): one consent connects an account in each, an account another app signs
in is taken up here (Core.take_shared), and Calendar's access tokens are its own, in memory. What Calendar kept
itself before (credentials.json) moves in on the first start (Core._take_legacy)."""

import html
import json
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from galaxia_app import GalaxiaError, Here, Invalid, NotFound, Refused

from galaxia_calendar import providers, recur
from galaxia_calendar.google_home import AutoSetup, Shared, client_id, shown_id
from galaxia_calendar.google_home import ClientError as SharedClientError
from galaxia_calendar.oauth import ClientError, SignIn, check_client
from galaxia_calendar.providers import AuthError, OfflineError, Provider, ProviderError, SyncReset
from galaxia_calendar.store import FAR_END, Store
from galaxia_calendar.times import (UTC, at_midnight, from_ms, is_all_day, moment, ms, parse_given, said_span,
                                    zone)

CREDENTIALS = "credentials.json"   # what Calendar kept itself before the shared sign-in (google_home.py): moved
MOVED = "credentials.moved.json"   # into <home>/google on the first start, kept here under this name
SHARED_EVERY = 2.0         # seconds between looks at the shared folder (another app's sign-in)
FOUND_EVERY = 5.0          # ... and, with no client yet, at the downloads (a client file)
APP_NAMES = {"mail": "Mail", "calendar": "Calendar"}
SYNC_EVERY = 30.0          # seconds between syncs while the platform runs
HISTORY_DAYS = 365         # how far back a calendar is fetched the first time
UNDO_WAIT = 6.0            # seconds a deletion waits, so Undo can take it back
WRITTEN_FOR = 180.0        # seconds an event the user wrote here isn't told to agents as someone else's change
SEP = "|"                  # between an account and a calendar's id, in a calendar's key
PENDING = "new:"           # an account signed in whose address isn't known yet (offline): its key until it is
TOKEN_KEYS = ("token", "refresh_token", "expiry", "scopes")
COLORS = {"1": "#7986cb", "2": "#33b679", "3": "#8e24aa", "4": "#e67c73", "5": "#f6bf26", "6": "#f4511e",
          "7": "#039be5", "8": "#616161", "9": "#3f51b5", "10": "#0b8043", "11": "#d50000"}
COLOR_NAMES = {"1": "Lavender", "2": "Sage", "3": "Grape", "4": "Flamingo", "5": "Banana", "6": "Tangerine",
               "7": "Peacock", "8": "Graphite", "9": "Blueberry", "10": "Basil", "11": "Tomato"}
ACCOUNT_COLORS = ["#1a73e8", "#0b8043", "#8e24aa", "#e8710a", "#d81b60", "#3f51b5", "#00897b", "#616161"]
DEFAULTS = {
    "week_start": None,            # None: the first account's (Google's setting)
    "work_start": "09:00", "work_end": "17:00", "work_days": [1, 2, 3, 4, 5],   # 0 = Sunday
    "default_length": 30, "default_reminder": 10,
    "timezone": "", "second_tz": "",
    "ai_quick_add": True, "ai_find_time": True, "ai_brief": True, "ai_proposals": True,
    "brief_time": "07:30", "tell_agents": "changes", "notify_system": True,
    "shown": {},                   # calendar key -> shown (else the calendar list's `selected`)
    "default_account": "",         # where new events go: an account's address, or "" for the account last used
    "default_calendar": "",        # a calendar's key in that account, or "" for its primary calendar
}
LEGACY = ("ai_prep",)      # settings of an older Calendar (meeting prep): dropped when read, ignored when sent
TELL = ("changes", "none")
VIDEO = re.compile(r"https://(?:[\w-]+\.)?(?:meet\.google\.com|zoom\.us|teams\.microsoft\.com|webex\.com|"
                   r"whereby\.com)/[^\s<>\"')]+", re.I)


def ckey(account: str, cal: str) -> str:
    """A calendar's key: its account and its id."""
    return f"{account}{SEP}{cal}"


def split(key: str) -> Tuple[str, str]:
    """A calendar's key -> (its account, its id)."""
    a, _, c = str(key or "").partition(SEP)
    return a, c


class Account:
    """One signed-in account: who (`info`: email, name, label, color, timezone, week_start, last_sync), its provider,
    and its connection's state: off | connecting | connected | offline | expired | error."""

    def __init__(self, email: str, info: dict):
        self.email = email
        self.info = {**info, "email": email}
        self.pv: Optional[Provider] = None
        self.status = "off"
        self.error = ""
        self.sync_lock = threading.Lock()
        self.rt = ""                         # (Google) the shared refresh token and client its provider was opened
        self.cid = ""                        # with: either changed (another app signed in again), connected again

    @property
    def last_sync(self) -> float:
        return float(self.info.get("last_sync") or 0)

    def said(self) -> str:
        """How the account is named to the user and agents: its label, else its address."""
        return self.info.get("label") or self.email


class Core:
    """What the backend keeps (module doc)."""

    def __init__(self, galaxia, make_provider: Optional[Callable[[str, dict], Provider]] = None):
        self.galaxia = galaxia
        self.folder = galaxia.data.folder()
        self.store = Store(os.path.join(self.folder, "calendar.db"))
        self.kind = providers.chosen()
        self._make = make_provider
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._loop: Optional[threading.Thread] = None
        self._signin: Optional[SignIn] = None
        self.signing = False                 # a sign-in waiting for Google
        self.signin_error = ""
        self._deletes: Dict[str, threading.Timer] = {}
        self._written: Dict[str, float] = {}
        self._migrate()
        self.accts: Dict[str, Account] = {}
        for info in self.store.get("accounts") or []:
            if info.get("email"):
                self.accts[info["email"]] = Account(info["email"], info)
        if self.kind == "sample":
            self._seed_sample()
        self._synced_once: set = set(self.store.get("synced_cals") or [])
        self.shared: Optional[Shared] = None             # (Google) the sign-in shared with the other apps
        self.auto: Optional[AutoSetup] = None            # ... "Set it up for me"
        self.offers: List[str] = []                      # ... accounts another app signed in, lacking Calendar's
        self._shared_sig: tuple = ()
        self._legacy_at = 0.0
        self._found: Optional[dict] = None
        self._found_at = 0.0
        self._setup_here: Optional[Here] = None
        if self.kind == "google":
            self._open_shared()

    # -- the accounts

    def first(self) -> Optional[Account]:
        return next(iter(self.accts.values()), None)

    @property
    def account(self) -> dict:
        """The first account's details: its time zone and week start are the calendar's, unless set."""
        a = self.first()
        return a.info if a else {}

    def mine(self) -> set:
        """The user's own addresses: every account's."""
        return {e.lower() for e in self.accts if not e.startswith(PENDING)}

    def multi(self) -> bool:
        return len(self.accts) > 1

    def acct(self, email: str) -> Account:
        """An account by its address. NotFound: none."""
        email = str(email or "").strip()
        got = self.accts.get(email) or next((a for e, a in self.accts.items() if e.lower() == email.lower()), None)
        if got is None:
            raise NotFound(f"{email or '(none)'}: not one of the user's accounts "
                           f"({', '.join(self.accts) or 'none signed in'})")
        return got

    def order(self, email: str) -> int:
        return next((i for i, e in enumerate(self.accts) if e == email), len(self.accts))

    def said_account(self, email: str) -> str:
        a = self.accts.get(email)
        return a.said() if a else email

    def live(self) -> bool:
        """Whether any account is connected (or being connected)."""
        return any(a.pv is not None for a in self.accts.values())

    @property
    def status(self) -> str:
        """The connection's state, all accounts together: connected if any is."""
        if not self.accts:
            return "signing-in" if self.signing else "off"
        states = [a.status for a in self.accts.values()]
        for s in ("connected", "connecting"):
            if s in states:
                return s
        return states[0]

    @property
    def error(self) -> str:
        return next((a.error for a in self.accts.values() if a.error), "") or self.signin_error

    @property
    def last_sync(self) -> float:
        return max([a.last_sync for a in self.accts.values()] or [0])

    def _save_accounts(self) -> None:
        self.store.put("accounts", [a.info for a in self.accts.values()])

    def _next_color(self) -> str:
        used = {a.info.get("color") for a in self.accts.values()}
        return next((c for c in ACCOUNT_COLORS if c not in used), ACCOUNT_COLORS[len(self.accts) % len(ACCOUNT_COLORS)])

    def _add_account(self, email: str, info: Optional[dict] = None) -> Account:
        with self._lock:                                     # (a sign-in's thread and the shared folder's look)
            a = self.accts.get(email)
            if a is None:
                a = Account(email, {"label": "", "color": self._next_color(), "added": time.time(), **(info or {})})
                self.accts[email] = a
                self._save_accounts()
            return a

    def accounts_shown(self) -> List[dict]:
        """The accounts as the panel shows them, in order."""
        default = self.default_account()
        out = []
        for a in self.accts.values():
            out.append({"email": a.email, "name": a.info.get("name") or "", "label": a.info.get("label") or "",
                        "said": a.said(), "color": a.info.get("color") or ACCOUNT_COLORS[0], "status": a.status,
                        "error": a.error, "last_sync": a.last_sync, "primary": self.primary(a.email),
                        "default": a.email == default, "pending": a.email.startswith(PENDING),
                        "others": self.others_of(a.email)})
        return out

    def set_account(self, email: str, label=None, color=None) -> dict:
        """An account's name (as the user calls it: "Work") and colour set."""
        a = self.acct(email)
        if label is not None:
            label = " ".join(str(label).split())[:40]
            a.info["label"] = label
        if color is not None:
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(color)):
                raise Invalid("color: #rrggbb")
            a.info["color"] = str(color).lower()
        self._save_accounts()
        self.tell_panels({"kind": "accounts"})
        return next(x for x in self.accounts_shown() if x["email"] == a.email)

    def _migrate(self) -> None:
        """The data of the one account kept before there could be several, carried over as the first account: its
        sign-in (credentials.json), its cache keyed under its address, the calendars shown, proposals' calendars."""
        if int(self.store.get("schema") or 1) >= 2:
            return
        old = self.store.get("account") or {}
        email = str(old.get("email") or "")
        creds = self._read_creds()
        accounts: List[dict] = []
        if creds.get("refresh_token"):
            key = email or PENDING + os.urandom(4).hex()
            self._write_creds({"client": creds.get("client"), "home": creds.get("home"),
                               "accounts": {key: {k: creds.get(k) for k in TOKEN_KEYS}}})
            if not email:
                accounts.append({"email": key, "label": "", "color": ACCOUNT_COLORS[0]})
        if email:
            accounts.insert(0, {"email": email, "name": old.get("name") or "", "timezone": old.get("timezone") or "",
                                "week_start": old.get("week_start") or 0, "label": "", "color": ACCOUNT_COLORS[0],
                                "last_sync": float(self.store.get("last_sync") or 0)})
            self.store.rekey(email)
            self.store.put("synced_cals", [ckey(email, c) for c in self.store.get("synced_cals") or [] if SEP not in c])
            s = dict(self.store.get("settings") or {})
            if s.get("shown"):
                s["shown"] = {(k if SEP in k else ckey(email, k)): v for k, v in s["shown"].items()}
                self.store.put("settings", s)
            for p in self.store.all_proposals():
                if p.get("cal") and SEP not in p["cal"]:
                    p["cal"] = ckey(email, p["cal"])
                    p["account"] = email
                    self.store.put_proposal(p)
        else:
            self.store.clear()                               # (nothing to key it by: fetched again)
        self.store.put("accounts", accounts)
        self.store.put("schema", 2)

    def _seed_sample(self) -> None:
        """The sample provider's two made-up accounts, work and personal, added once (the user may remove them)."""
        if self.store.get("sample_seeded"):
            return
        from galaxia_calendar.sample import ACCOUNTS
        for email, about in list(ACCOUNTS.items())[:2]:
            if email not in self.accts:
                self._add_account(email, {"label": about["label"]})
        self.store.put("sample_seeded", True)

    # -- running

    def start(self) -> None:
        for a in list(self.accts.values()):
            self.connect(a)
        if self.shared is not None:
            self.take_shared()
            threading.Thread(target=self._shared_looping, name="calendar-shared", daemon=True).start()
        self._loop = threading.Thread(target=self._looping, name="calendar-sync", daemon=True)
        self._loop.start()

    def stop(self) -> None:
        self._stop.set()
        for t in list(self._deletes.values()):
            t.cancel()
        if self._signin:
            self._signin.cancel()
        for a in list(self.accts.values()):
            if a.pv:
                a.pv.close()
        self.store.close()

    def _looping(self) -> None:
        while not self._stop.wait(SYNC_EVERY if self.live() else 5.0):
            self.tick()

    def tick(self) -> None:
        """One round: each account reconnected if it was offline, synced; reminders and the daily brief looked at
        (the loop's, and the "tick" schedule's)."""
        for a in list(self.accts.values()):
            if a.pv is None and a.status in ("offline", "connecting") and self.kind == "google":
                self.connect(a)
        if self.live():
            self.sync(wait=False)
            self.refresh_others()                            # (people.py: at most every few minutes)
        try:
            self.remind()
            self.brief_due()
            self.send_waiting()
        except GalaxiaError:
            pass

    def instances(self) -> List[Here]:
        try:
            return [self.galaxia.at(i) for i in self.galaxia.instances.list()]
        except GalaxiaError:
            return []

    def tell_panels(self, message: dict) -> None:
        for here in self.instances():
            try:
                here.panels.tell(message)
            except GalaxiaError:
                pass

    # -- settings

    def settings(self) -> dict:
        got = {**DEFAULTS, **{k: v for k, v in (self.store.get("settings") or {}).items() if k not in LEGACY}}
        if got["week_start"] is None:
            got["week_start"] = int(self.account.get("week_start") or 0)
        got["_v"] = int(self.store.get("settings_v") or 0)   # (which change: the panel keeps the latest it hears)
        return got

    def tz_name(self) -> str:
        return self.settings()["timezone"] or self.account.get("timezone") or ""

    def tz(self):
        return zone(self.tz_name())

    def set_settings(self, ask: dict) -> dict:
        s = dict(self.store.get("settings") or {})
        for k, v in ask.items():
            if k == "_v" or k in LEGACY:
                continue
            if k not in DEFAULTS:
                raise Invalid(f"{k}: not a setting")
            if k == "tell_agents" and v not in TELL:
                raise Invalid("tell_agents: changes or none")
            if k in ("work_start", "work_end", "brief_time") and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(v)):
                raise Invalid(f"{k}: a time as HH:MM")
            if k in ("timezone", "second_tz") and v:
                try:
                    from zoneinfo import ZoneInfo
                    ZoneInfo(str(v))
                except Exception:  # noqa: BLE001 - said
                    raise Invalid(f"{v}: not a time zone") from None
            if k == "week_start" and v not in (0, 1, 6, None):
                raise Invalid("week_start: 0 (Sunday), 1 (Monday) or 6 (Saturday)")
            if k in ("default_length", "default_reminder") and (not isinstance(v, int) or not 0 <= v <= 24 * 60):
                raise Invalid(f"{k}: minutes")
            if k.startswith("ai_") or k == "notify_system":
                v = bool(v)
            if k == "work_days" and (not isinstance(v, list) or not all(isinstance(d, int) and 0 <= d <= 6 for d in v)):
                raise Invalid("work_days: days 0 (Sunday) to 6")
            if k == "shown":
                if not isinstance(v, dict):
                    raise Invalid("shown: {calendar: true or false}")
                v = {**(s.get("shown") or {}), **{str(a): bool(b) for a, b in v.items()}}
            if k == "default_account":
                v = str(v or "")
                if v:
                    v = self.acct(v).email
                if v != (s.get("default_account") or ""):
                    s["default_calendar"] = ""               # (another account: its own primary, unless picked)
            if k == "default_calendar":
                v = str(v or "")
                if v:
                    c = self.store.calendar(v)
                    if c is None or c.get("accessRole") not in ("owner", "writer"):
                        raise Invalid(f"{v}: not a calendar you can add events to")
                    want = ask.get("default_account", s.get("default_account") or "")
                    if want and split(v)[0] != want:
                        raise Invalid("default_calendar: a calendar of the default account")
                    if not want:
                        s["default_account"] = split(v)[0]
            s[k] = v
        self.store.put("settings", s)
        self.store.put("settings_v", int(self.store.get("settings_v") or 0) + 1)
        self.tell_panels({"kind": "settings", "settings": self.settings()})
        return self.settings()

    # -- the connection: one client, a token per account

    def setup(self) -> dict:
        client = self.shared.client() if self.shared is not None else None
        return {"status": self.status, "error": self.error, "provider": self.kind,
                "account": next(iter(self.accts), ""), "name": self.account.get("name", ""),
                "accounts": len(self.accts), "last_sync": self.last_sync, "signing": self.signing,
                "signin_error": self.signin_error, "has_client": client is not None, "client": shown_id(client),
                "google": self._google_state(client)}

    def _read_creds(self) -> dict:
        try:
            with open(os.path.join(self.folder, CREDENTIALS), encoding="utf-8") as f:
                got = json.load(f)
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_creds(self, creds: dict) -> None:
        path = os.path.join(self.folder, CREDENTIALS)
        with self._lock:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(creds, f)
            os.chmod(path, 0o600)

    def _token(self, email: str) -> Optional[dict]:
        """An account's sign-in, as the provider takes it: {client, token, refresh_token, expiry, scopes} -- the shared
        one (Calendar's own access token: none yet, refreshed on its first call), else (an account signed in while
        its address wasn't known) what Calendar keeps itself."""
        from galaxia_calendar.google import SCOPES
        if self.shared is not None and not email.startswith(PENDING):
            f = self.shared.account(email)
            client = self.shared.client_of(f) if f else None
            if f and client and self.shared.covers(f):
                return {"client": client, "token": None, "refresh_token": f["refresh_token"], "expiry": None,
                        "scopes": list(SCOPES)}
            return None
        creds = self._read_creds()
        tok = (creds.get("accounts") or {}).get(email)
        if not tok or not creds.get("client"):
            return None
        return {"client": creds["client"], **tok}

    def _keep_token(self, email: str, creds_obj) -> None:
        """An access token refreshed: kept in memory only; a new refresh token Google gave is shared."""
        a = self.accts.get(email)
        rt = getattr(creds_obj, "refresh_token", None) or ""
        if a is not None and rt and rt != a.rt and self.shared is not None and not email.startswith(PENDING):
            a.rt = rt
            self.shared.token_changed(email, rt)

    def _set_status(self, a: Account, status: str, error: str = "") -> None:
        changed = (status, error) != (a.status, a.error)
        was = a.status
        a.status, a.error = status, error
        if changed:
            self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})
        if self.kind == "google" and status != was:
            if status == "expired" and was in ("connected", "connecting", "offline"):
                self._lapsed(a)
            elif status == "connected":
                for here in self.instances():
                    try:
                        here.notices.clear(f"signin:{a.email}")
                    except GalaxiaError:
                        pass

    def _lapsed(self, a: Account) -> None:
        """An account's sign-in lapsed (revoked, or expired): the user told once; the notification opens the panel,
        whose banner has its "Sign in again"."""
        for here in self.instances():
            try:
                here.notices.send("Calendar: sign in again", f"The Google sign-in for {a.said()} expired or was "
                                  "turned off. Sign in again to keep its calendars in sync.", f"signin:{a.email}",
                                  ["ag", "system"], {"signin": a.email})
            except GalaxiaError:
                pass

    def _provider(self, email: str, saved: Optional[dict], keep: bool = True) -> Provider:
        if self._make is not None:
            return self._make(self.kind, {**(saved or {}), "email": email})
        if self.kind == "sample":
            from galaxia_calendar.sample import Sample
            return Sample(self.folder, email)
        from galaxia_calendar.google import Google, credentials_of
        return Google(credentials_of(saved), on_token=(lambda cr: self._keep_token(email, cr)) if keep else None)

    def connect(self, a: Account) -> None:
        """Account `a` connected with what is kept: its token (Google), or the sample. Each account on its own."""
        saved = None
        if self.kind == "google":
            saved = self._token(a.email)
            if not saved or not saved.get("refresh_token"):
                if a.pv is not None:
                    a.pv.close()
                    a.pv = None
                a.rt = a.cid = ""
                self._set_status(a, "expired", "Sign in to this account again")
                return
            a.rt, a.cid = saved["refresh_token"], client_id(saved.get("client"))
        try:
            pv = self._provider(a.email, saved)
        except Exception as exc:  # noqa: BLE001 - shown
            self._set_status(a, "error", str(exc))
            return
        with self._lock:
            old, a.pv = a.pv, pv
        if old is not None and old is not pv:
            old.close()
        self._set_status(a, "connecting")
        threading.Thread(target=self._first_sync, args=(a,), name="calendar-connect", daemon=True).start()

    def connect_kept(self) -> None:
        for a in list(self.accts.values()):
            self.connect(a)

    def _first_sync(self, a: Account) -> None:
        pv = a.pv
        if pv is None or self._stop.is_set():
            return
        try:
            got = pv.account()
        except AuthError as exc:
            self._set_status(a, "expired", str(exc))
            return
        except OfflineError as exc:
            self._set_status(a, "offline", str(exc))
            return
        except (ProviderError, AttributeError) as exc:
            self._set_status(a, "error", str(exc))
            return
        email = got.get("email") or a.email
        if a.email.startswith(PENDING) and email and not email.startswith(PENDING):
            a = self._rename(a, email)
        a.info.update({k: got[k] for k in ("name", "timezone", "week_start") if k in got})
        self._save_accounts()
        self.sync(email=a.email)

    def _rename(self, a: Account, email: str) -> Account:
        """An account signed in while its address wasn't known (its PENDING key) put under its address."""
        with self._lock:
            c = self._read_creds()
            accts = c.get("accounts") or {}
            if a.email in accts:                              # (into the shared folder, under its address)
                tok = accts.pop(a.email)
                if self.shared is not None and c.get("client") and tok.get("refresh_token"):
                    self.shared.save(email, tok["refresh_token"], tok.get("scopes") or [], c["client"])
                if accts:
                    self._write_creds(c)
                else:
                    try:
                        os.remove(os.path.join(self.folder, CREDENTIALS))
                    except OSError:
                        pass
            if email in self.accts and self.accts[email] is not a:        # (signed in already: the new token wins)
                other = self.accts[email]
                if other.pv:
                    other.pv.close()
            self.accts = {(email if k == a.email else k): v for k, v in self.accts.items() if k != email or v is a}
            a.email = email
            a.info["email"] = email
            self._save_accounts()
        return a

    def sign_in(self, client, hint: str = "") -> dict:
        """An account added (or signed in again, or connected to Calendar: `hint`, its address) with the shared OAuth
        client -- or one pasted, checked and kept as the shared client -> {url}: the consent page to open; the
        sign-in finishes when Google sends the browser back to the backend's listener. It asks for every app's
        scopes, so one consent connects the account in each. The sample provider: its next made-up account added ->
        {added}."""
        if self.kind != "google":
            return self._add_sample()
        if client:
            if isinstance(client, str):
                try:
                    client = json.loads(client)
                except ValueError:
                    raise Invalid("That isn't JSON: paste the whole file Google gave you.") from None
            try:
                client = self.shared.set_client(check_client(client))
            except (ClientError, SharedClientError) as exc:
                raise Invalid(str(exc)) from None
        else:                                                # another account, or again: the client kept
            client = self.shared.client()
            if not client:
                raise Invalid("Set up a Google client first: \"Set it up for me\", or paste one.")
        return self._start_sign_in(client, str(hint or "").strip().lower())

    def _start_sign_in(self, client: dict, hint: str = "") -> dict:
        if self._signin:
            self._signin.cancel()
        self._signin = SignIn(client, self.shared.ask_scopes(hint), self._signed_in, hint=hint)
        url = self._signin.start()
        self.signing, self.signin_error = True, ""
        self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})
        return {"url": url}

    def cancel_sign_in(self) -> dict:
        if self._signin:
            self._signin.cancel()
            self._signin = None
        self.signing = False
        self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})
        return self.setup()

    def _signed_in(self, saved: Optional[dict], error: str) -> None:
        self.signing = False
        if saved is None:
            self.signin_error = error
            self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})
            return
        self.signin_error = ""
        email = ""
        try:                                                 # whose sign-in it is
            pv = self._provider("", saved, keep=False)
            try:
                email = pv.account().get("email") or ""
            finally:
                pv.close()
        except (ProviderError, AttributeError):
            email = ""
        if email:                                            # kept for every app that may use it
            self.shared.save(email, saved["refresh_token"], saved.get("scopes") or [], saved["client"])
            self.offers = [x for x in self.offers if x.lower() != email.lower()]
            self._shared_sig = self.shared.signature()
        else:                                                # (offline: kept here until its address is known)
            email = PENDING + os.urandom(4).hex()
            with self._lock:
                c = self._read_creds()
                c["client"] = saved["client"]
                c.setdefault("accounts", {})[email] = {k: saved.get(k) for k in TOKEN_KEYS}
                self._write_creds(c)
        a = self._add_account(email)
        self.connect(a)
        self.tell_panels({"kind": "accounts"})

    def _add_sample(self) -> dict:
        from galaxia_calendar.sample import ACCOUNTS
        email = next((e for e in ACCOUNTS if e not in self.accts), "")
        if not email:
            raise Refused("Every sample account is added already.")
        a = self._add_account(email, {"label": ACCOUNTS[email]["label"]})
        self.connect(a)
        self.tell_panels({"kind": "accounts"})
        return {"added": email}

    def remove_account(self, email: str) -> dict:
        """An account removed from Calendar: Calendar stops using its sign-in -- revoked at Google and deleted only
        when no other app uses it (google_home.py) -- and its cache is deleted. Its calendars leave the grid; the
        others go on as they were."""
        a = self.acct(email)
        with self._lock:
            self.accts.pop(a.email, None)
        if a.pv:
            a.pv.close()
            a.pv = None
        if self.shared is not None and not a.email.startswith(PENDING):
            self.shared.leave(a.email)
            self.offers = [x for x in self.offers if x.lower() != a.email.lower()]
            self._shared_sig = self.shared.signature()
        with self._lock:
            c = self._read_creds()
            (c.get("accounts") or {}).pop(a.email, None)
            if c.get("accounts"):
                self._write_creds(c)
            else:
                _remove(os.path.join(self.folder, CREDENTIALS))
            if not self.accts:
                _remove(os.path.join(self.folder, MOVED))
                if self.shared is not None:                  # (the client too, once no app has an account)
                    self.shared.forget_client()
            self.store.put("client", None)
        self.store.remove_account(a.email)
        pre = a.email + SEP
        self._synced_once = {k for k in self._synced_once if not k.startswith(pre)}
        self.store.put("synced_cals", sorted(self._synced_once))
        s = dict(self.store.get("settings") or {})
        s["shown"] = {k: v for k, v in (s.get("shown") or {}).items() if not k.startswith(pre)}
        if s.get("default_account") == a.email:
            s["default_account"] = ""
        if str(s.get("default_calendar") or "").startswith(pre):
            s["default_calendar"] = ""
        self.store.put("settings", s)
        if self.store.get("last_used") == a.email:
            self.store.put("last_used", None)
        self._save_accounts()
        self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})
        self.tell_panels({"kind": "changed"})
        return self.setup()

    def disconnect(self) -> dict:
        """Every account removed from Calendar (remove_account). The shared client stays for the next sign-in
        (deleted once no app has an account)."""
        for email in list(self.accts):
            self.remove_account(email)
        if self.shared is not None:
            self.shared.forget_client()
        _remove(os.path.join(self.folder, CREDENTIALS))
        _remove(os.path.join(self.folder, MOVED))
        self.store.put("client", None)
        return self.setup()

    # -- the sign-in Calendar shares with the other apps (google_home.py)

    def _home(self) -> str:
        try:
            return self.galaxia.data.home()
        except GalaxiaError:                              # (<home>/apps/calendar/data: the home three folders up)
            return os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(self.folder))))

    def _open_shared(self) -> None:
        """The shared folder opened: Calendar's scopes registered for every sign-in to ask, and what Calendar kept
        itself before moved in."""
        from galaxia_calendar.google import SCOPES
        self.shared = Shared(self._home(), "calendar", SCOPES)
        self.shared.register()
        self.auto = AutoSetup(self.shared, "Calendar", "calendar_setup", self._setup_ask, self._setup_stop,
                              lambda: self.tell_panels({"kind": "status", "setup": self.setup(),
                                                        "accounts": self.accounts_shown()}))
        self._take_legacy()

    def _take_legacy(self) -> None:
        """Calendar's own credentials.json (and a client its cache kept) moved into the shared folder: the client,
        and each account's sign-in by its address; then kept as credentials.moved.json. An account signed in while
        its address wasn't known stays here until it is (_rename)."""
        self._legacy_at = time.time()
        c = self._read_creds()
        client = c.get("client") or self.store.get("client")
        if client:
            tokens = {e: t for e, t in (c.get("accounts") or {}).items() if not e.startswith(PENDING)}
            self.shared.take_over(client, tokens)
            self.store.put("client", None)
        if not c:
            return
        still = {e: t for e, t in (c.get("accounts") or {}).items() if e.startswith(PENDING)}
        if still:
            self._write_creds({**c, "accounts": still})
        else:
            os.replace(os.path.join(self.folder, CREDENTIALS), os.path.join(self.folder, MOVED))
            os.chmod(os.path.join(self.folder, MOVED), 0o600)

    def take_shared(self) -> None:
        """The shared folder read again: each account kept there that Calendar uses, or may use (its scopes granted,
        the user didn't remove it from Calendar), connected -- again if its token changed; one lacking Calendar's
        scopes offered ("Connect"); one gone signed out here."""
        if self.shared is None:
            return
        with self._lock:
            changed = self._take_shared()
        if changed:
            self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})
            self.tell_panels({"kind": "accounts"})

    def _take_shared(self) -> bool:
        changed = False
        files = {f["address"].lower(): f for f in self.shared.accounts()}
        offers = []
        for address, f in files.items():
            if self.shared.left(f) and not self.shared.uses(f):
                continue                                     # (the user removed it from Calendar)
            if not self.shared.covers(f):
                offers.append(address)                       # (signed in before Calendar asked for its scopes)
                continue
            a = next((x for e, x in self.accts.items() if e.lower() == address), None)
            if not self.shared.uses(f):
                f = self.shared.join(address) or f
            if a is None:
                a = self._add_account(address)
                self.connect(a)
                changed = True
            elif a.rt != f["refresh_token"] or a.cid != (f.get("client_id") or "") or \
                    (a.pv is None and a.status in ("expired", "off")):
                self.connect(a)
                changed = True
        for email, a in list(self.accts.items()):
            if email.startswith(PENDING):
                continue
            f = files.get(email.lower())
            if (f is None or not self.shared.covers(f)) and (a.pv is not None or a.status != "expired"):
                if a.pv is not None:
                    a.pv.close()
                    a.pv = None
                a.rt = a.cid = ""
                self._set_status(a, "expired", "Signed out: sign in again" if f is None else
                                 "Calendar's access isn't granted any more: sign in again")
                changed = True
        if offers != self.offers:
            self.offers = offers
            changed = True
        return changed

    def _shared_looping(self) -> None:
        while not self._stop.wait(SHARED_EVERY):
            try:
                self.look_shared()
            except Exception:  # noqa: BLE001 - never the loop's end
                pass

    def look_shared(self) -> None:
        """One look (the loop's, every SHARED_EVERY seconds): the shared folder changed (another app signed in,
        removed an account, a new token); "Set it up for me"'s download; with no client yet, the downloads; what
        Calendar kept itself before, while some of it couldn't move yet."""
        sig = self.shared.signature()
        if sig != self._shared_sig:
            self._shared_sig = sig
            self.take_shared()
            self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})
        if self.auto is not None and self.auto.running():
            self.auto.poll()
        now = time.time()
        if not self.accts and now - self._found_at >= FOUND_EVERY and self.shared.client() is None:
            self._found_at = now
            found = self.shared.found()
            if found != self._found:
                self._found = found
                self.tell_panels({"kind": "status", "setup": self.setup(), "accounts": self.accounts_shown()})

    def _google_state(self, client: Optional[dict]) -> Optional[dict]:
        """What the setup screen shows (never a secret): the client kept (its id's start), a client file found in the
        downloads, accounts to connect, "Set it up for me"'s progress."""
        if self.shared is None:
            return None
        found = None
        if client is None and not self.accts:
            found = self._found = self.shared.found()
        return {"client": shown_id(client), "found": found, "offers": list(self.offers),
                "auto": self.auto.public() if self.auto else None}

    def others_of(self, email: str) -> List[str]:
        """The other apps using an account's sign-in, as the user names them."""
        if self.shared is None or email.startswith(PENDING):
            return []
        return [APP_NAMES.get(x, x.capitalize()) for x in self.shared.others(self.shared.account(email))]

    def use_found(self, name: str, where: str) -> dict:
        """The client file the setup screen offered, kept as the shared client (the Browser's copy deleted), then
        signed in with -> {url}."""
        if self.shared is None:
            raise Refused("This Calendar runs on the sample calendar.")
        try:
            client = self.shared.take_found(name, where)
        except (SharedClientError, OSError) as exc:
            raise Invalid(str(exc)) from None
        self._found = None
        return self._start_sign_in(client)

    # -- "Set it up for me": Calendar's agent makes the client in the Browser

    def need_auto(self) -> AutoSetup:
        if self.auto is None:
            raise Refused("This Calendar runs on the sample calendar.")
        return self.auto

    def auto_start(self, here: Optional[Here]) -> dict:
        self._setup_here = here
        self.need_auto().start()
        return self.setup()

    def auto_answer(self, addresses) -> dict:
        if isinstance(addresses, str):
            addresses = re.split(r"[\s,;]+", addresses)
        got = [str(x).strip().lower() for x in addresses or [] if str(x).strip()]
        if not got or not all(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", x) for x in got):
            raise Invalid("Your Google addresses, such as you@gmail.com.")
        try:
            self.need_auto().answer(got)
        except ValueError as exc:
            raise Invalid(str(exc)) from None
        return self.setup()

    def setup_tool(self, args: dict) -> str:
        if self.auto is None:
            return "This Calendar runs on the sample calendar: there's nothing to set up."
        return self.auto.report(args)

    def _setup_ask(self, text: str, said: dict) -> bool:
        return self.tell_agent(text, said, instance=self._setup_here)

    def _setup_stop(self) -> None:
        got = self._agent()
        if got is not None:
            try:
                got[0].agents.interrupt(got[1])
            except GalaxiaError:
                pass

    # -- the sync

    def _spans(self, e: dict) -> Tuple[int, int]:
        tz = self.tz()
        if e.get("recurrence"):
            s = moment(e["start"], tz) if e.get("start") else datetime.fromtimestamp(0, UTC)
            rule = recur.rule_of(e)
            end = FAR_END
            if rule is not None:
                u = rule.until_moment(tz)
                if u is not None:
                    end = ms(u) + 2 * 86400000
            return ms(s), end
        if e.get("status") == "cancelled" and e.get("originalStartTime"):
            o = moment(e["originalStartTime"], tz)
            return ms(o), ms(o) + 1
        if not e.get("start"):
            return 0, 1
        return ms(moment(e["start"], tz)), ms(moment(e.get("end") or e["start"], tz))

    def sync(self, wait: bool = True, email: Optional[str] = None) -> bool:
        """Each account's calendars and their events read again (only what changed, by sync token), each on its own:
        one failing leaves the others syncing -> whether every account tried worked. One sync of an account at a
        time: `wait` for one running to end first (else skipped)."""
        tried, ok, changed = False, True, False
        for a in list(self.accts.values()):
            if (email and a.email != email) or a.pv is None:
                continue
            tried = True
            worked, ch = self._sync_account(a, wait)
            ok = ok and bool(worked)
            changed = changed or ch
        if tried:
            self.tell_panels({"kind": "synced", "at": self.last_sync, **({"changed": True} if changed else {})})
        return tried and ok

    def _sync_account(self, a: Account, wait: bool) -> Tuple[Optional[bool], bool]:
        pv = a.pv
        if pv is None or self._stop.is_set() or not a.sync_lock.acquire(timeout=60 if wait else 0):
            return None, False
        changed_any = False
        try:
            cals = pv.calendars()
            self.store.put_calendars(a.email, cals)
            since = ms(datetime.fromtimestamp(time.time(), UTC) - timedelta(days=HISTORY_DAYS))
            for c in cals:
                if c.get("accessRole") == "freeBusyReader":
                    continue                                 # (its events can't be read: its busy times, people.py)
                key = ckey(a.email, c["id"])
                token = self.store.sync_token(key)
                try:
                    items, nxt = pv.changes(c["id"], token, since)
                    full = token is None
                except SyncReset:
                    items, nxt = pv.changes(c["id"], None, since)
                    full = True
                if items or full:
                    if key in self._synced_once:
                        self.changed_by_others(a, key, items)
                    self.store.put_events(key, items, self._spans, replace=full)
                    changed_any = changed_any or bool(items) or full
                self.store.set_sync(key, nxt)
                if key not in self._synced_once:
                    self._synced_once.add(key)
                    self.store.put("synced_cals", sorted(self._synced_once))
            a.info["last_sync"] = time.time()
            self._save_accounts()
            self._set_status(a, "connected")
            return True, changed_any
        except AuthError as exc:
            self._set_status(a, "expired", str(exc))
        except OfflineError as exc:
            self._set_status(a, "offline", str(exc))
        except ProviderError as exc:
            self._set_status(a, "error", str(exc))
        except sqlite3.ProgrammingError:
            if not self._stop.is_set():                      # (the backend stopping: the cache closed under it)
                raise
        finally:
            a.sync_lock.release()
        return False, changed_any

    def changed_by_others(self, a: Account, key: str, items: List[dict]) -> None:
        """Hook: events changed outside the app (assist.py tells agents and notifies invitations)."""

    def refresh_others(self) -> None:
        """Hook: others' busy times fetched again for the range shown (people.py)."""

    # -- reading

    def calendars(self, account: Optional[str] = None) -> List[dict]:
        """Every account's calendars (or one's), account by account: whether each is the user's own (`own`), a
        person's (`person`: a colleague's calendar, its id their address), shared as free/busy only (`busy_only`: its
        busy times read by people.py), and can be taken off the account's list (`removable`: not the user's own)."""
        shown = self.settings()["shown"]
        mine = self.mine()
        names = self.store.get("names") or {}          # (people kept: their names, as met before)
        out = []
        for a in self.accts.values():
            if account and a.email != account:
                continue
            for c in self.store.calendars(a.email):
                key = c["_key"]
                role = c.get("accessRole") or "reader"
                person = person_cal(c["id"], mine)
                name = c.get("summaryOverride") or c.get("summary") or c["id"]
                out.append({"id": key, "cal_id": c["id"], "account": a.email,
                            "name": names.get(name.lower(), name) if person else name,
                            "color": c.get("backgroundColor") or "#039be5", "fg": c.get("foregroundColor") or "#ffffff",
                            "access": role, "primary": bool(c.get("primary")),
                            "shown": bool(shown.get(key, c.get("selected", True))),
                            "writable": role in ("owner", "writer"),
                            "own": role == "owner" and not person,          # (the user's time: own_time)
                            "person": person, "busy_only": role == "freeBusyReader",
                            "removable": not c.get("primary") and (role != "owner" or person),
                            "reminders": [r.get("minutes") for r in c.get("defaultReminders") or []
                                          if r.get("method") == "popup"]})
        return out

    def calendar_of(self, ref: str, account: Optional[str] = None, writable: bool = False) -> dict:
        """A calendar an agent names: its key, its id, or its name (of `account` if given). Invalid: none."""
        ref = str(ref or "").strip().lower()
        cals = [c for c in self.calendars(account) if not writable or c["writable"]]
        got = [c for c in cals if ref in (c["id"].lower(), c["cal_id"].lower(), c["name"].lower())]
        if not got:
            names = ", ".join(f"{c['name']} ({c['account']})" if self.multi() else c["name"] for c in cals)
            raise Invalid(f"{ref}: no such calendar ({names})")
        return got[0]

    def primary(self, account: Optional[str] = None) -> str:
        """The key of an account's primary calendar (default: the default account's)."""
        email = account or self.default_account()
        cals = self.store.calendars(email) if email else []
        return next((c["_key"] for c in cals if c.get("primary")), cals[0]["_key"] if cals else "")

    def default_account(self) -> str:
        """Where new events go: the account set in settings, else the one last used, else the first."""
        s = self.store.get("settings") or {}
        for e in (s.get("default_account"), self.store.get("last_used")):
            if e and e in self.accts:
                return e
        return next(iter(self.accts), "")

    def default_cal(self) -> str:
        """The calendar a new event goes to: the default calendar if set (and still writable), else the default
        account's primary, else any calendar the user can write to."""
        s = self.store.get("settings") or {}
        want = s.get("default_calendar") or ""
        acct = self.default_account()
        if want and split(want)[0] == acct:
            c = self.store.calendar(want)
            if c and c.get("accessRole") in ("owner", "writer"):
                return want
        p = self.primary(acct)
        if p:
            return p
        return next((c["id"] for c in self.calendars() if c["writable"]), "")

    def shown_ids(self) -> List[str]:
        return [c["id"] for c in self.calendars() if c["shown"]]

    def occurrences(self, t0: datetime, t1: datetime, cals: Optional[List[str]] = None,
                    keep_cancelled: bool = False) -> List[dict]:
        """Every occurrence overlapping [t0, t1) in calendars `cals` (default: those shown), as `shown` gives each,
        by start; one event in several accounts' calendars drawn once (merged)."""
        cals = self.shown_ids() if cals is None else cals
        tz, a, b = self.tz(), ms(t0), ms(t1)
        colors = {c["_key"]: c for c in self.store.calendars()}
        out = []
        for cal, e in self.store.singles(cals, a, b):
            if e.get("status") == "cancelled" and not keep_cancelled:
                continue
            s, en = moment(e["start"], tz), moment(e.get("end") or e["start"], tz)
            out.append(self.shown(cal, e, s, en, e["id"], colors.get(cal)))
        for cal, series in self.store.series(cals, b):
            if series.get("status") == "cancelled":
                continue
            taken = recur.by_original(self.store.exceptions(cal, series["id"]), tz)
            for iid, s, en in recur.expand(series, t0, t1, tz):
                if iid.rsplit("_", 1)[1] in taken:
                    continue
                out.append(self.shown(cal, series, s, en, iid, colors.get(cal), series_id=series["id"]))
        out = self.merged(out)
        out.sort(key=lambda o: (not o["all_day"], o["start"], -(o["end"] - o["start"]), o["title"]))
        return out

    def _rank(self, o: dict) -> tuple:
        """Which copy of a shared event stands for it: the organizer's own (writable) first, then one the user can
        change, then the first account's."""
        return (not (o["organizer"].get("self") and o["writable"]), not o["can_edit"], not o["writable"],
                self.order(o["account"]))

    def merged(self, occs: List[dict]) -> List[dict]:
        """Occurrences with the copies of one event (the same event in two accounts' calendars, by its iCalUID and
        start) drawn once: the copy that stands for it (_rank), marked with every account that has it."""
        groups: Dict[tuple, List[dict]] = {}
        order = []
        for o in occs:
            k = (o["uid"], o["original"] if o["original"] is not None else o["start"])
            if k not in groups:
                groups[k] = []
                order.append(k)
            groups[k].append(o)
        out = []
        for k in order:
            g = groups[k]
            out.append(self._joined(min(g, key=self._rank), g) if len(g) > 1 else g[0])
        return out

    def _joined(self, best: dict, copies: List[dict]) -> dict:
        seen, accts, cs = set(), [], []
        for o in sorted(copies, key=lambda o: self.order(o["account"])):
            if (o["account"], o["cal"]) in seen:
                continue
            seen.add((o["account"], o["cal"]))
            if o["account"] not in accts:
                accts.append(o["account"])
            cs += o["copies"]
        return {**best, "accounts": accts, "copies": cs}

    def shown(self, cal: str, e: dict, start: datetime, end: datetime, iid: str, calendar: Optional[dict] = None,
              series_id: str = "") -> dict:
        """An occurrence as the panel and agents read it."""
        calendar = calendar or self.store.calendar(cal) or {}
        account, cal_id = split(cal)
        all_day = is_all_day(e.get("start"))
        attendees = e.get("attendees") or []
        me = next((a for a in attendees if a.get("self") or (a.get("email") or "").lower() == account.lower()), None)
        organizer = e.get("organizer") or {}
        series = series_id or e.get("recurringEventId") or ""
        rec = e.get("recurrence")
        series_e = None
        if not rec and series:
            series_e = self.store.event(cal, series)
            rec = (series_e or {}).get("recurrence")
        writable = calendar.get("accessRole") in ("owner", "writer")
        tz = self.tz()
        rsvp = (me or {}).get("responseStatus") or ""
        org_self = bool(organizer.get("self")) or (organizer.get("email") or "").lower() == account.lower()
        uid = e.get("iCalUID") or (series_e or {}).get("iCalUID") or (series or e.get("id") or iid)
        return {
            "id": iid, "event": e.get("id") if not series_id else series_id, "series": series, "cal": cal,
            "cal_id": cal_id, "account": account, "accounts": [account],
            "copies": [{"account": account, "cal": cal, "rsvp": rsvp, "guest": bool(me) and not org_self}],
            "uid": uid,
            "title": e.get("summary") or "", "start": ms(start), "end": ms(end), "all_day": all_day,
            "day0": start.astimezone(tz).date().isoformat() if not all_day else start.date().isoformat(),
            "day1": end.date().isoformat() if all_day else end.astimezone(tz).date().isoformat(),
            "location": e.get("location") or "", "description": e.get("description") or "",
            "attendees": [{"email": a.get("email", ""), "name": a.get("displayName") or "",
                           "status": a.get("responseStatus") or "needsAction",
                           "self": bool(a.get("self")) or (a.get("email") or "").lower() == account.lower(),
                           "organizer": bool(a.get("organizer")), "optional": bool(a.get("optional")),
                           "resource": bool(a.get("resource"))} for a in attendees],
            "organizer": {"email": organizer.get("email", ""), "name": organizer.get("displayName") or "",
                          "self": org_self},
            "rsvp": rsvp, "video": video_of(e),
            "recurrence": rec or [], "repeat": recur.describe({"recurrence": rec}) if rec else "",
            "reminders": e.get("reminders") or {"useDefault": True},
            "colorId": e.get("colorId") or "",
            "color": COLORS.get(str(e.get("colorId") or ""), calendar.get("backgroundColor") or "#039be5"),
            "cal_color": calendar.get("backgroundColor") or "#039be5",
            "transparency": e.get("transparency") or "opaque", "visibility": e.get("visibility") or "default",
            "guestsCanModify": bool(e.get("guestsCanModify")),
            "guestsCanInviteOthers": e.get("guestsCanInviteOthers", True) is not False,
            "guestsCanSeeOtherGuests": e.get("guestsCanSeeOtherGuests", True) is not False,
            "status": e.get("status") or "confirmed", "type": e.get("eventType") or "default",
            "link": e.get("htmlLink") or "", "tzid": (e.get("start") or {}).get("timeZone") or "",
            "can_edit": writable and (org_self or not organizer or bool(e.get("guestsCanModify"))
                                      or organizer.get("email") == cal_id),
            "writable": writable,
            "original": self._original_ms(e, iid, series_id),
        }

    def _original_ms(self, e: dict, iid: str, series_id: str) -> Optional[int]:
        if e.get("originalStartTime"):
            return ms(moment(e["originalStartTime"], self.tz()))
        if series_id and "_" in iid:
            stamp = iid.rsplit("_", 1)[1]
            try:
                if "T" in stamp:
                    return ms(datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC))
                return ms(at_midnight(date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8])), self.tz()))
            except ValueError:
                return None
        return None

    def _copies(self, ref: str) -> List[dict]:
        """Every copy of an occurrence (or single event) by its id -- an instance id <series>_<stamp>, an event id, a
        series id (its next occurrence) -- one per calendar holding it, as `shown` gives each."""
        tz = self.tz()
        got = self.store.find_events(ref)
        out = []
        cancelled = False
        for cal, e in got:
            if e.get("status") == "cancelled":
                cancelled = True
                continue
            if e.get("recurrence"):
                now = datetime.fromtimestamp(time.time(), UTC)
                occ = recur.expand(e, now - timedelta(hours=12), now + timedelta(days=400), tz) or \
                    recur.expand(e, moment(e["start"], tz) - timedelta(days=1), now + timedelta(days=400), tz)
                taken = recur.by_original(self.store.exceptions(cal, e["id"]), tz)
                occ = [o for o in occ if o[0].rsplit("_", 1)[1] not in taken] or occ
                if occ:
                    iid, s, en = occ[0]
                    out.append(self.shown(cal, e, s, en, iid, series_id=e["id"]))
                    continue
            out.append(self.shown(cal, e, moment(e["start"], tz), moment(e.get("end") or e["start"], tz), e["id"]))
        if not out and not got and "_" in ref:
            sid, stamp = ref.rsplit("_", 1)
            for cal, e in self.store.find_events(sid):
                if not e.get("recurrence"):
                    continue
                try:
                    if "T" in stamp:
                        at = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                    else:
                        at = at_midnight(date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8])), tz)
                except ValueError:
                    raise NotFound(f"{ref}: no such event") from None
                for iid, s, en in recur.expand(e, at - timedelta(minutes=1), at + timedelta(days=2), tz):
                    if iid == ref:
                        out.append(self.shown(cal, e, s, en, iid, series_id=sid))
        if not out and cancelled:
            raise NotFound(f"{ref}: that event was cancelled")
        return out

    def find(self, ref: str, account: Optional[str] = None) -> dict:
        """An occurrence (or single event) by its id, as `shown` gives it: the copy that stands for it (of `account`,
        if given), marked with every account that has it. NotFound: none."""
        ref = str(ref or "").strip()
        if not ref:
            raise Invalid("which event: its id")
        occs = self._copies(ref)
        if not occs:
            raise NotFound(f"{ref}: no such event in the calendar")
        pick = occs
        if account:
            email = self.acct(account).email
            pick = [o for o in occs if o["account"] == email]
            if not pick:
                raise NotFound(f"{ref}: not in the calendars of {email}")
        best = min(pick, key=self._rank)
        return self._joined(best, occs) if len(occs) > 1 else best

    def search(self, q: str, limit: int = 50) -> List[dict]:
        """Events whose title, place, description or guests hold every word of `q`: each series once (its next
        occurrence, else its last), newest-relevant first (upcoming soonest, then past most recent)."""
        words = [w for w in re.split(r"\s+", q.lower().strip()) if w]
        if not words:
            return []
        now = datetime.fromtimestamp(time.time(), UTC)
        tz = self.tz()
        hits = []
        for cal, e in self.store.all_events(self.shown_ids()):
            if e.get("status") == "cancelled":
                continue
            hay = " ".join([e.get("summary") or "", e.get("location") or "", e.get("description") or ""] +
                           [f"{a.get('displayName', '')} {a.get('email', '')}" for a in e.get("attendees") or []]).lower()
            if not all(w in hay for w in words):
                continue
            if e.get("recurrence"):
                try:
                    o = self.find(e["id"], split(cal)[0])
                except NotFound:
                    continue
            else:
                o = self.shown(cal, e, moment(e["start"], tz), moment(e.get("end") or e["start"], tz), e["id"])
            hits.append(o)
        hits = self.merged(hits)
        n = ms(now)
        hits.sort(key=lambda o: (o["end"] < n, o["start"] if o["end"] >= n else -o["start"]))
        return hits[:limit]

    def people(self, q: str = "", limit: int = 8) -> List[dict]:
        """Guests met before (past events' attendees), most met first, matching `q` -> [{email, name, count}]."""
        seen: Dict[str, dict] = {}
        me = self.mine()
        for _, e in self.store.all_events():
            for a in e.get("attendees") or []:
                em = (a.get("email") or "").lower()
                if not em or em in me or a.get("resource") or a.get("self"):
                    continue
                p = seen.setdefault(em, {"email": em, "name": a.get("displayName") or "", "count": 0})
                p["count"] += 1
                p["name"] = p["name"] or a.get("displayName") or ""
        q = q.lower().strip()
        got = [p for p in seen.values() if not q or q in p["email"] or q in p["name"].lower()]
        got.sort(key=lambda p: (-p["count"], p["name"] or p["email"]))
        return got[:limit]

    def resolve_guest(self, who: str) -> str:
        """A guest named by address or by name (someone met before) -> their address. Invalid: not known."""
        who = str(who or "").strip()
        if "@" in who:
            return who.strip("<>").lower()
        got = [p for p in self.people(who, 50) if who.lower() in (p["name"] or "").lower()]
        if not got:
            raise Invalid(f"{who}: give their email address (nobody of that name in past events)")
        return got[0]["email"]

    # -- writing (the user's own, from the panel; an accepted proposal), each through its calendar's account

    def _wrote(self, cal: str, e: dict) -> None:
        self._written[e.get("id", "")] = time.time()
        if e.get("recurringEventId"):
            self._written[e["recurringEventId"]] = time.time()
        self.store.put_events(cal, [e], self._spans)

    def _acct_of(self, cal: str) -> Account:
        email = split(cal)[0]
        a = self.accts.get(email)
        if a is None:
            raise Refused(f"{email or cal}: that account isn't in Calendar any more")
        return a

    def _pv(self, cal: str) -> Provider:
        a = self._acct_of(cal)
        if a.pv is None:
            raise Refused(f"{a.said()} isn't connected: sign in to it again in Calendar's settings")
        return a.pv

    def _call(self, cal: str, fn: Callable, *a, **k):
        acct = self._acct_of(cal)
        try:
            return fn(*a, **k)
        except AuthError as exc:
            self._set_status(acct, "expired", str(exc))
            raise Refused(f"{acct.said()}: {exc}") from None
        except OfflineError as exc:
            self._set_status(acct, "offline", str(exc))
            raise GalaxiaError(f"{exc}. Nothing was changed; try again when you're back online.") from None
        except ProviderError as exc:
            raise Invalid(str(exc)) from None

    def event_body(self, ask: dict, base: Optional[dict] = None, me: str = "") -> Tuple[dict, bool]:
        """What the panel or a proposal gives for an event -> (Google's event fields, whether to add video). Keys:
        title, start, end (ms, or YYYY-MM-DD for all-day with all_day), all_day, tzid, location, description,
        attendees [{email, optional?}], recurrence [lines], reminders {useDefault, overrides}, colorId,
        transparency, visibility, guestsCanModify, guestsCanInviteOthers, guestsCanSeeOtherGuests, video (bool) -- and
        an agent's proposal's: add_attendees / remove_attendees (the guests `base` has, everyone else kept as they are,
        their answers with them) and description_add (put under `base`'s description)."""
        tz = self.tz()
        tzid = ask.get("tzid") or self.tz_name() or "UTC"
        out: dict = {}
        if "title" in ask:
            out["summary"] = str(ask.get("title") or "").strip()
        if "start" in ask or "end" in ask:
            all_day = bool(ask.get("all_day"))
            s, e = ask.get("start"), ask.get("end")
            if all_day:
                d0 = _day(s, tz)
                d1 = _day(e, tz) if e not in (None, "") else d0 + timedelta(days=1)
                if d1 <= d0:
                    d1 = d0 + timedelta(days=1)
                out["start"], out["end"] = {"date": d0.isoformat()}, {"date": d1.isoformat()}
            else:
                s_dt, e_dt = _moment(s, tz), _moment(e, tz) if e not in (None, "") else None
                if e_dt is None:
                    e_dt = s_dt + timedelta(minutes=int(self.settings()["default_length"]))
                if e_dt <= s_dt:
                    raise Invalid("The event must end after it starts.")
                ztz = zone(tzid)
                out["start"] = {"dateTime": s_dt.astimezone(ztz).isoformat(), "timeZone": tzid}
                out["end"] = {"dateTime": e_dt.astimezone(ztz).isoformat(), "timeZone": tzid}
        for k_in, k_out in (("location", "location"), ("description", "description")):
            if k_in in ask:
                out[k_out] = str(ask.get(k_in) or "")
        if "attendees" in ask:
            people = []
            me = (me or self.default_account()).lower()
            keep = {a.get("email", "").lower(): a for a in (base or {}).get("attendees") or []}
            for a in ask.get("attendees") or []:
                a = {"email": a} if isinstance(a, str) else dict(a)
                em = str(a.get("email") or "").strip().lower()
                if not em:
                    continue
                if "@" not in em:
                    em = self.resolve_guest(em)
                was = keep.get(em) or {}
                person = {"email": em, **({"displayName": was["displayName"]} if was.get("displayName") else {}),
                          "responseStatus": was.get("responseStatus") or ("accepted" if em == me else "needsAction")}
                if was.get("organizer"):
                    person["organizer"] = True
                if was.get("self") or em == me:
                    person["self"] = True
                if a.get("optional"):
                    person["optional"] = True
                people.append(person)
            out["attendees"] = people
        if "add_attendees" in ask or "remove_attendees" in ask:
            people = out.get("attendees")
            if people is None:
                people = json.loads(json.dumps((base or {}).get("attendees") or []))
            gone = {_email_of(a) for a in ask.get("remove_attendees") or []}
            people = [a for a in people if (a.get("email") or "").lower() not in gone]
            have = {(a.get("email") or "").lower() for a in people}
            for a in ask.get("add_attendees") or []:
                em = _email_of(a)
                if em and "@" not in em:
                    em = self.resolve_guest(em)
                if not em or em in have:
                    continue
                have.add(em)
                people.append({"email": em, "responseStatus": "needsAction",
                               **({"optional": True} if isinstance(a, dict) and a.get("optional") else {})})
            out["attendees"] = people
        if "description_add" in ask:
            add = str(ask.get("description_add") or "").strip()
            was = out.get("description", (base or {}).get("description") or "")
            if not was.strip():
                out["description"] = add
            elif re.search(r"<[a-z][\s\S]*>", was, re.I):         # (Google's own editor writes HTML)
                out["description"] = was.rstrip() + "<br><br>" + html.escape(add).replace("\n", "<br>")
            else:
                out["description"] = was.rstrip() + "\n\n" + add
        if "recurrence" in ask:
            rec = ask.get("recurrence") or []
            if isinstance(rec, str):
                rec = [rec]
            rec = [r if r.upper().startswith(("RRULE:", "EXDATE", "RDATE")) else "RRULE:" + r for r in rec if r]
            for r in rec:
                if r.upper().startswith("RRULE:") and "FREQ=" not in r.upper():
                    raise Invalid(f"{r}: an RRULE needs FREQ")
            out["recurrence"] = rec
        if "reminders" in ask and isinstance(ask.get("reminders"), dict):
            r = ask["reminders"]
            out["reminders"] = {"useDefault": bool(r.get("useDefault"))} if r.get("useDefault") else {
                "useDefault": False, "overrides": [{"method": o.get("method") or "popup", "minutes": int(o["minutes"])}
                                                   for o in r.get("overrides") or [] if "minutes" in o][:5]}
        if "colorId" in ask:
            out["colorId"] = str(ask.get("colorId") or "") or None
        for k in ("transparency", "visibility"):
            if k in ask and ask[k]:
                out[k] = str(ask[k])
        for k in ("guestsCanModify", "guestsCanInviteOthers", "guestsCanSeeOtherGuests"):
            if k in ask:
                out[k] = bool(ask[k])
        video = bool(ask.get("video")) and not video_of(base or {})
        if video:
            out["conferenceData"] = {"createRequest": {"requestId": os.urandom(8).hex(),
                                                       "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
        if "video" in ask and not ask.get("video") and base and video_of(base):
            out["conferenceData"] = None
            out["hangoutLink"] = None
        return out, video

    def create(self, cal: str, ask: dict) -> dict:
        """A new event in calendar `cal` (its key; none: the default calendar), through its account."""
        cal = cal or self.default_cal()
        c = self.store.calendar(cal)
        if c is None:
            raise NotFound(f"{cal or '(none)'}: no such calendar")
        if c.get("accessRole") not in ("owner", "writer"):
            raise Refused(f"You can't add events to {c.get('summaryOverride') or c.get('summary') or cal}.")
        account = split(cal)[0]
        body, video = self.event_body(ask, me=account)
        if "start" not in body:
            raise Invalid("When: a start")
        body.setdefault("summary", "")
        got = self._call(cal, self._pv(cal).insert, split(cal)[1], body, True, video)
        self._wrote(cal, got)
        self.store.put("last_used", account)
        self.tell_panels({"kind": "changed"})
        tz = self.tz()
        if got.get("recurrence"):
            return self.find(got["id"], account)
        return self.shown(cal, got, moment(got["start"], tz), moment(got["end"], tz), got["id"])

    def update(self, oid: str, ask: dict, scope: str = "this", account: Optional[str] = None) -> dict:
        """Occurrence `oid` (its copy in `account`, if given) changed as `ask` says (event_body's keys, `to_cal` to
        move it to another calendar of its account) -- a series' `scope`: "this" (the one occurrence), "following"
        (it and those after: the series split), or "all"."""
        occ = self.find(oid, account)
        cal = occ["cal"]
        cal_id = occ["cal_id"]
        series_id = occ["series"]
        pv = self._pv(cal)
        if not occ["writable"]:
            raise Refused("You can't change events in this calendar.")
        to_cal = ask.get("to_cal") or ""
        if to_cal and to_cal != cal and split(to_cal)[0] != occ["account"]:
            raise Refused("An event moves only between calendars of one account. To put it in another account's "
                          "calendar, duplicate it there and delete this one.")
        if to_cal and to_cal != cal and series_id and scope != "all":
            raise Refused("A repeating event moves to another calendar only as a whole: choose All events.")
        base = self.store.event(cal, series_id if (series_id and scope != "this") else occ["id"]) or \
            self.store.event(cal, series_id or occ["event"]) or {}
        body, video = self.event_body(ask, base, me=occ["account"])
        target = occ["id"]
        if series_id and scope in ("all", "following") and occ["original"] is not None:
            series = self.store.event(cal, series_id)
            if series is None:
                raise NotFound("That series is no longer in the calendar.")
            first = recur.expand(series, from_ms(0), from_ms(occ["original"] + 1000), self.tz())
            if scope == "following" and first and first[0][0] != occ["id"]:
                return self._split(cal, series, occ, body, video)
            if "start" in body:                              # the series shifted by what this one moved
                body = {**body, **self._shift(series, occ, body)}
            target = series_id
        elif not series_id:
            target = occ["event"]
        got = self._call(cal, pv.patch, cal_id, target, body, True, video)
        self._wrote(cal, got)
        if to_cal and to_cal != cal:
            moved = self._call(cal, pv.move, cal_id, got["id"], split(to_cal)[1])
            self.store.remove_event(cal, got["id"])
            self._wrote(to_cal, moved)
        if series_id and scope == "all":
            self.sync(email=occ["account"])                  # (its changed occurrences, as the provider has them now)
        self.tell_panels({"kind": "changed"})
        try:
            return self.find(occ["id"] if scope == "this" or not series_id else series_id, occ["account"])
        except NotFound:
            return {**occ, "gone": True}

    def _shift(self, series: dict, occ: dict, body: dict) -> dict:
        """A series' start and end moved by as much as one occurrence's new times move from its old ones."""
        tz = self.tz()
        if "date" in body["start"]:
            d_new = date.fromisoformat(body["start"]["date"])
            d_old = date.fromisoformat(occ["day0"])
            delta = d_new - d_old
            span = date.fromisoformat(body["end"]["date"]) - d_new
            s0 = moment(series["start"], tz).date() + delta
            return {"start": {"date": s0.isoformat()}, "end": {"date": (s0 + span).isoformat()}}
        new_s = datetime.fromisoformat(body["start"]["dateTime"])
        new_e = datetime.fromisoformat(body["end"]["dateTime"])
        delta = new_s - from_ms(occ["start"], UTC)
        s0 = moment(series["start"], tz) + delta
        tzid = body["start"].get("timeZone") or series["start"].get("timeZone")
        ztz = zone(tzid or "")
        return {"start": {"dateTime": s0.astimezone(ztz).isoformat(), "timeZone": tzid},
                "end": {"dateTime": (s0 + (new_e - new_s)).astimezone(ztz).isoformat(), "timeZone": tzid}}

    def _split(self, cal: str, series: dict, occ: dict, body: dict, video: bool) -> dict:
        """"This and following": the series ended before `occ`, a new one from it with the changes."""
        pv = self._pv(cal)
        cal_id = split(cal)[1]
        at = from_ms(occ["original"], UTC)
        new = {k: json.loads(json.dumps(v)) for k, v in series.items()
               if k not in ("id", "etag", "htmlLink", "iCalUID", "sequence", "created", "updated", "recurringEventId",
                            "creator", "kind", "_v")}
        new["recurrence"] = [r if not r.upper().startswith("RRULE") else
                             "RRULE:" + ";".join(p for p in r.split(":", 1)[1].split(";")
                                                 if not p.upper().startswith("COUNT="))
                             for r in series.get("recurrence") or []]
        if occ["all_day"]:
            new["start"] = {"date": occ["day0"]}
            new["end"] = {"date": occ["day1"]}
        else:
            tzid = series["start"].get("timeZone") or self.tz_name()
            ztz = zone(tzid)
            new["start"] = {"dateTime": from_ms(occ["start"], ztz).isoformat(), "timeZone": tzid}
            new["end"] = {"dateTime": from_ms(occ["end"], ztz).isoformat(), "timeZone": tzid}
        new.update({k: v for k, v in body.items() if v is not None})
        cut = self._call(cal, pv.patch, cal_id, series["id"], {"recurrence": recur.until_before(series, at)})
        self._wrote(cal, cut)
        got = self._call(cal, pv.insert, cal_id, new, True, video)
        self._wrote(cal, got)
        self.tell_panels({"kind": "changed"})
        return self.find(got["id"], occ["account"])

    def delete(self, oid: str, scope: str = "this", wait: float = UNDO_WAIT, account: Optional[str] = None) -> dict:
        """Occurrence `oid` deleted after `wait` seconds (Undo takes it back meanwhile) -> {pending}."""
        occ = self.find(oid, account)
        if not occ["writable"]:
            raise Refused("You can't delete events from this calendar.")
        token = os.urandom(6).hex()

        def run() -> None:
            self._deletes.pop(token, None)
            try:
                self.delete_now(occ, scope)
            except GalaxiaError as exc:
                self.tell_panels({"kind": "failed", "what": "delete", "message": str(exc), "id": occ["id"]})
                self.tell_panels({"kind": "changed"})
        if wait <= 0:
            self.delete_now(occ, scope)
            return {"pending": ""}
        t = threading.Timer(wait, run)
        t.daemon = True
        self._deletes[token] = t
        t.start()
        return {"pending": token}

    def undo_delete(self, token: str) -> bool:
        t = self._deletes.pop(token, None)
        if t is None:
            return False
        t.cancel()
        self.tell_panels({"kind": "changed"})
        return True

    def delete_now(self, occ: dict, scope: str) -> None:
        cal, series_id = occ["cal"], occ["series"]
        cal_id = split(cal)[1]
        pv = self._pv(cal)
        if series_id and scope in ("all", "following"):
            series = self.store.event(cal, series_id)
            first = series and recur.expand(series, from_ms(0), from_ms((occ["original"] or occ["start"]) + 1000),
                                            self.tz())
            if scope == "following" and series and first and first[0][0] != occ["id"]:
                cut = self._call(cal, pv.patch, cal_id, series_id,
                                 {"recurrence": recur.until_before(series, from_ms(occ["original"], UTC))})
                self._wrote(cal, cut)
            else:
                self._call(cal, pv.delete, cal_id, series_id)
                self.store.remove_event(cal, series_id)
                self._written[series_id] = time.time()
        else:
            target = occ["id"] if series_id else occ["event"]
            self._call(cal, pv.delete, cal_id, target)
            self._written[target] = time.time()
            if series_id:                                    # kept as a cancelled occurrence, as Google keeps it
                self.sync(email=occ["account"])
            else:
                self.store.remove_event(cal, target)
        self.tell_panels({"kind": "changed"})

    def rsvp(self, oid: str, response: str, scope: str = "this", account: Optional[str] = None) -> dict:
        """The user's answer to an invitation, through the account invited (`account`, else the copy where the user
        is a guest, one not answered first)."""
        if response not in ("accepted", "declined", "tentative"):
            raise Invalid("response: accepted, declined or tentative")
        occs = self._copies(str(oid or "").strip())
        if not occs:
            raise NotFound(f"{oid}: no such event in the calendar")
        if account:
            email = self.acct(account).email
            occs = [o for o in occs if o["account"] == email]
        guest = [o for o in occs if any(a["self"] for a in o["attendees"])]
        if not guest:
            raise Refused("You aren't a guest of this event" + (f" in {self.said_account(account)}." if account else "."))
        occ = min(guest, key=lambda o: (o["organizer"]["self"], not o["writable"], o["rsvp"] != "needsAction",
                                        self.order(o["account"])))   # (a colleague's copy, read only: last)
        cal = occ["cal"]
        target = occ["series"] if (occ["series"] and scope == "all") else (occ["id"] if occ["series"] else occ["event"])
        base = self.store.event(cal, target) or self.store.event(cal, occ["series"] or occ["event"]) or {}
        people = json.loads(json.dumps(base.get("attendees") or []))
        me = occ["account"].lower()
        mine = [a for a in people if a.get("self") or (a.get("email") or "").lower() == me]
        if not mine:
            raise Refused("You aren't a guest of this event.")
        for a in mine:
            a["responseStatus"] = response
        got = self._call(cal, self._pv(cal).patch, occ["cal_id"], target, {"attendees": people}, True, False)
        self._wrote(cal, got)
        self.tell_panels({"kind": "changed"})
        self.answered_invite(occ)
        return self.find(occ["id"], occ["account"])

    def answered_invite(self, occ: dict) -> None:
        """Hook (assist.py): an invitation answered, its notification cleared."""

    def owned(self, writable: bool = False, account: Optional[str] = None) -> set:
        """The keys of the user's own calendars: those they own, a person's aside (a colleague may share theirs with
        "manage" rights); `writable`: those they can add events to too (a family or team calendar)."""
        return {c["id"] for c in self.calendars(account)
                if (c["own"] or (writable and c["writable"] and not c["person"]))}

    def users_time(self, o: dict, owned: Optional[set] = None, writable: bool = False) -> bool:
        """Whether an occurrence is the user's own time, as Google's free/busy counts it: in a calendar of their own
        (owned()), or an event they are a guest of and haven't declined (Google puts those in their own calendar).
        Never a person's event or a busy block (people.py), nor a subscribed calendar's they aren't invited to."""
        if o.get("other"):
            return False
        owned = self.owned(writable) if owned is None else owned
        for x in o.get("copies") or [{"cal": o.get("cal"), "rsvp": o.get("rsvp")}]:
            if x.get("cal") in owned or (x.get("rsvp") or "declined") != "declined":
                return True
        return False

    def my_busy(self, t0: int, t1: int, account: Optional[str] = None) -> List[List[int]]:
        """The user's busy times between t0 and t1 (ms), across all their accounts (or one): the timed events that are
        their own time (users_time: their own calendars, and invitations they haven't declined), shown as busy, not
        declined -- read from the cache, so a shared event counts once and an account offline still counts. Other
        people's calendars and busy blocks never count."""
        owned = self.owned(account=account)
        cals = [c["id"] for c in self.calendars(account) if not c["busy_only"]]
        busy = []
        for o in self.occurrences(from_ms(t0, UTC), from_ms(t1, UTC), cals):
            if o["all_day"] or o["transparency"] == "transparent" or o["rsvp"] == "declined" or \
                    not self.users_time(o, owned):
                continue
            busy.append([max(o["start"], t0), min(o["end"], t1)])
        return sorted(busy)

    def freebusy(self, emails: List[str], t0: int, t1: int, account: Optional[str] = None) -> dict:
        """Busy times of the user ("me": across all accounts, or `account`) and of `emails` -> {busy: {who: [[s, e]]},
        errors: {who: why}}. A guest's are asked of each connected account in turn, until one can see them."""
        me = self.mine()
        busy: Dict[str, list] = {"me": self.my_busy(t0, t1, account)}
        errors: Dict[str, str] = {}
        pending = []
        for e in emails:
            if e and e.lower() not in me and e not in pending:
                pending.append(e)
        if account:
            account = self.acct(account).email
        accts = [a for a in self.accts.values() if a.pv is not None and (not account or a.email == account)]
        accts.sort(key=lambda a: a.email != account)
        for a in accts:
            if not pending:
                break
            try:
                got = a.pv.freebusy(pending, t0, t1)
            except AuthError as exc:
                self._set_status(a, "expired", str(exc))
                continue
            except OfflineError as exc:
                self._set_status(a, "offline", str(exc))
                continue
            except ProviderError:
                continue
            still = []
            for g in pending:
                r = got.get(g) or {"busy": [], "error": "not found"}
                busy[g] = r.get("busy") or []
                if r.get("error"):
                    errors[g] = r["error"]
                    still.append(g)
                else:
                    errors.pop(g, None)
            pending = still
        for g in pending:
            busy.setdefault(g, [])
            errors.setdefault(g, "can't be reached")
        return {"busy": busy, "errors": errors}

    def open_slots(self, emails: List[str], minutes: int, t0: int, t1: int, working: bool = True,
                   most: int = 12, per_day: int = 3, account: Optional[str] = None
                   ) -> Tuple[List[Tuple[int, int]], dict]:
        """Times of `minutes` free for the user (in every account, or `account`) and `emails` between t0 and t1 (ms),
        on the half hour, within working hours (and days) if `working` -> ([(start, end)], freebusy's answer)."""
        fb = self.freebusy(emails, t0, t1, account)
        busy = sorted(b for v in fb["busy"].values() for b in v)
        s = self.settings()
        tz = self.tz()
        h0, m0 = (int(x) for x in s["work_start"].split(":"))
        h1, m1 = (int(x) for x in s["work_end"].split(":"))
        out: List[Tuple[int, int]] = []
        day = from_ms(t0, tz).date()
        end_day = from_ms(t1, tz).date()
        step = 30 * 60000
        dur = minutes * 60000
        while day <= end_day and len(out) < most:
            wd = (day.weekday() + 1) % 7
            if working and wd not in s["work_days"]:
                day += timedelta(days=1)
                continue
            a = ms(datetime(day.year, day.month, day.day, h0, m0, tzinfo=tz)) if working else \
                ms(at_midnight(day, tz))
            b = ms(datetime(day.year, day.month, day.day, h1, m1, tzinfo=tz)) if working else \
                ms(at_midnight(day + timedelta(days=1), tz))
            a, b = max(a, t0), min(b, t1)
            a = -(-a // step) * step
            taken = 0
            t = a
            while t + dur <= b and taken < per_day and len(out) < most:
                clash = next((x for x in busy if x[0] < t + dur and x[1] > t), None)
                if clash is None:
                    out.append((t, t + dur))
                    taken += 1
                    t += max(dur, 60 * 60000)
                else:
                    t = max(t + step, -(-clash[1] // step) * step)
            day += timedelta(days=1)
        return out, fb


GROUP_DOMAIN = re.compile(r"(^|\.)(group|import|resource)(\.v)?\.calendar\.google\.com$|^group\.", re.I)


def person_cal(cal_id: str, mine: set) -> bool:
    """Whether a calendar is someone else's own -- a person's, its id their address -- rather than one of the user's,
    a group's, a resource's or a holiday calendar (ids under group / import / resource domains)."""
    cal_id = str(cal_id or "").lower()
    if "@" not in cal_id or cal_id in mine:
        return False
    return not GROUP_DOMAIN.search(cal_id.rsplit("@", 1)[1])


def video_of(e: dict) -> Optional[dict]:
    """An event's video call: {url, kind: meet | zoom | teams | other, label} from its conference data, its Meet
    link, or a link in its place or description."""
    cd = e.get("conferenceData") or {}
    for ep in cd.get("entryPoints") or []:
        if ep.get("entryPointType") == "video" and str(ep.get("uri", "")).startswith("https://"):
            return _video(ep["uri"], (cd.get("conferenceSolution") or {}).get("name") or "")
    if str(e.get("hangoutLink") or "").startswith("https://"):
        return _video(e["hangoutLink"], "Google Meet")
    for text in (e.get("location") or "", e.get("description") or ""):
        m = VIDEO.search(text)
        if m:
            return _video(m.group(0), "")
    return None


def _email_of(a) -> str:
    """A guest given as an address or {email} -> its address, lower case."""
    return str((a.get("email") if isinstance(a, dict) else a) or "").strip().strip("<>").lower()


def _video(url: str, name: str) -> dict:
    low = url.lower()
    kind = "meet" if "meet.google.com" in low else "zoom" if "zoom.us" in low else \
        "teams" if "teams.microsoft.com" in low else "other"
    label = name or {"meet": "Google Meet", "zoom": "Zoom", "teams": "Microsoft Teams"}.get(kind, "Video call")
    return {"url": url, "kind": kind, "label": label}


def _moment(v, tz) -> datetime:
    """A time the panel (ms) or an agent (ISO text) gives -> aware datetime."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return from_ms(v, UTC)
    try:
        got, day = parse_given(str(v), tz)
    except ValueError:
        raise Invalid(f"{v!r}: a time, such as 2026-12-08T10:00") from None
    if day:
        return at_midnight(got, tz)
    return got


def _day(v, tz) -> date:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return from_ms(v, tz).date()
    try:
        got, day = parse_given(str(v), tz)
    except ValueError:
        raise Invalid(f"{v!r}: a day, YYYY-MM-DD") from None
    return got if day else got.astimezone(tz).date()


def span_words(o: dict, tz) -> str:
    return said_span(from_ms(o["start"], tz), from_ms(o["end"], tz), o["all_day"], tz) if not o["all_day"] else \
        said_span(date.fromisoformat(o["day0"]), date.fromisoformat(o["day1"]), True, tz)


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
