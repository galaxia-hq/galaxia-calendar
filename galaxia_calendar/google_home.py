"""The Google sign-in Mail and Calendar share, kept in the Galaxia home -- `<home>/google/`, its folders 0700 -- so one
OAuth client and one consent connect an account in every app that uses Google. This file is the same in both apps
(galaxia_mail/google_home.py, galaxia_calendar/google_home.py): change them together.

    client.json                the OAuth client (0600), in Google's own format: {"installed": {client_id,
                               client_secret, auth_uri, token_uri, ...}} -- the one every app signs in with
    clients/<client id>.json   (rare) another client an app had before the folder was shared, kept (0600) for the
                               accounts signed in with it
    apps.json                  each app's entry, written as it starts: {"mail": {"scopes": [...], "updated": t}, ...}
    accounts/<address>.json    one per Google account (0600): {address, refresh_token, client_id, scopes (what Google
                               granted), apps (the apps using it), left (apps the user removed it from), updated, by}
    .lock                      held (fcntl) while a file is read and written again, by any app's process

Signing in (from any app) asks Google for every app's scopes (`ask_scopes`), so one consent connects the account in
each; the app that signed in writes its file (`save`), and the others take it up when they next look -- unless the
user removed it from them (`left`). An account that lacks an app's scopes (signed in before the app was installed) is
offered in that app ("Connect <address>": an incremental consent). Each app refreshes its own access tokens from the
shared refresh token, for its own scopes, in memory. Removing an account from an app (`leave`): the app stops using
it; the token is revoked at Google and the file deleted only when no app uses it any more.

What an app kept before (its own credentials.json) moves in on its first start (`take_over`).

Finding a client without asking for one (`found_clients`): a Desktop app client's JSON among the Browser app's
downloads (a Galaxia folder: the file is deleted once it is kept) and in the user's Downloads (only read; never
changed). "Set it up for me" (`AutoSetup`): the app's own agent makes the client in the Galaxia Browser, following
google_setup.md; the client's file is picked up from the downloads as it lands, never read by the agent.

Secrets (the client's secret, refresh tokens) stay in these files: never in what the panel, an agent or a log is
given."""

import contextlib
import json
import os
import re
import secrets
import stat
import threading
import time
import urllib.parse
import urllib.request
from typing import Callable, Dict, Iterable, List, Optional, Tuple

try:
    import fcntl
except ImportError:                       # (not on Windows: no lock between processes there)
    fcntl = None

os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")   # Google may grant more scopes (earlier grants) or fewer

FOLDER = "google"
CLIENT = "client.json"
APPS = "apps.json"
ACCOUNTS = "accounts"
CLIENTS = "clients"
LOCK = ".lock"
MOST = 20 * 1024                          # bytes: a client file found in Downloads is at most this big
DOWNLOADS_ENV = "GALAXIA_GOOGLE_DOWNLOADS"   # (tests) the user's Downloads, in place of ~/Downloads
GOOGLE_IDS = ".apps.googleusercontent.com"
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
REVOKE_URI = "https://oauth2.googleapis.com/revoke"


class ClientError(ValueError):
    """Not a Desktop app OAuth client's JSON; `str()` says why, in words the panel can show."""


def check_client(config) -> dict:
    """A client's JSON (text or parsed) -> it, checked: a Desktop app client ("installed", with client_id and
    client_secret), Google's endpoints filled in where missing."""
    if isinstance(config, (bytes, str)):
        try:
            config = json.loads(config)
        except ValueError:
            raise ClientError("That isn't the client's JSON: use the whole file Google gave you.") from None
    if not isinstance(config, dict):
        raise ClientError("That isn't the client's JSON: use the whole file Google gave you.")
    if "web" in config and "installed" not in config:
        raise ClientError('This is a "Web application" client. Create one of type "Desktop app" instead.')
    inst = config.get("installed")
    if not isinstance(inst, dict):
        raise ClientError('This isn\'t a Desktop app client: its JSON has no "installed" part.')
    for k in ("client_id", "client_secret"):
        if not isinstance(inst.get(k), str) or not inst[k]:
            raise ClientError(f"The client's JSON has no {k}.")
    out = dict(inst)
    out.setdefault("auth_uri", AUTH_URI)
    out.setdefault("token_uri", TOKEN_URI)
    out.setdefault("redirect_uris", ["http://localhost"])
    return {"installed": out}


def client_id(client: Optional[dict]) -> str:
    return ((client or {}).get("installed") or {}).get("client_id", "") if isinstance(client, dict) else ""


def shown_id(client: Optional[dict]) -> str:
    """A client as the panel names it: its id's first characters (never its secret)."""
    cid = client_id(client)
    return cid[:12] + "…" if cid else ""


def granted(flow, asked: Iterable[str]) -> List[str]:
    """The scopes Google granted in a sign-in (google-auth-oauthlib's Flow, its token fetched): the token's `scope`,
    else what was asked."""
    try:
        got = (flow.oauth2session.token or {}).get("scope")
    except AttributeError:
        got = None
    if isinstance(got, str):
        got = got.split()
    return sorted(set(got)) if got else sorted(set(asked))


def revoke(refresh_token: str, client: Optional[dict]) -> bool:
    """A refresh token revoked at Google -- its grant with it (the token_uri's sibling /revoke: Google's, or a test's
    fake) -> whether Google took it."""
    token_uri = ((client or {}).get("installed") or {}).get("token_uri") or TOKEN_URI
    url = token_uri[:-len("/token")] + "/revoke" if token_uri.endswith("/token") else REVOKE_URI
    data = urllib.parse.urlencode({"token": refresh_token}).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300
    except Exception:                   # (offline, or Google said no: the token stays unused, its file gone)
        return False


def _read(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else None
    except (OSError, ValueError):
        return None


def _write(path: str, value: dict) -> None:
    """`value` written whole or not at all (a reader never sees half a file), readable by the user only."""
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def file_of(address: str) -> str:
    """An account's file name: its address, made safe for a file name."""
    a = str(address or "").strip().lower()
    if not re.fullmatch(r"[^\s/\\@]+@[^\s/\\@]+", a) or a.startswith("."):
        raise ValueError(f"not an address: {address!r}")
    return urllib.parse.quote(a, safe="@._+-") + ".json"


def _merged(*lists: Iterable[str]) -> List[str]:
    out: List[str] = []
    for xs in lists:
        for x in xs or ():
            if x and x not in out:
                out.append(x)
    return out


class Shared:
    """The shared folder, as app `app` (whose scopes are `scopes`) uses it."""

    def __init__(self, home: str, app: str, scopes: Iterable[str]):
        self.home = os.path.realpath(home)
        self.dir = os.path.join(self.home, FOLDER)
        self.app = app
        self.scopes = list(scopes)
        self._tlock = threading.RLock()

    # -- the folder

    def _ensure(self) -> None:
        for d in (self.dir, os.path.join(self.dir, ACCOUNTS)):
            os.makedirs(d, mode=0o700, exist_ok=True)
            if stat.S_IMODE(os.stat(d).st_mode) != 0o700:
                os.chmod(d, 0o700)

    @contextlib.contextmanager
    def locked(self):
        """The folder held: one process (and one thread) at a time reads and writes it again."""
        with self._tlock:
            self._ensure()
            fd = os.open(os.path.join(self.dir, LOCK), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)

    def signature(self) -> tuple:
        """What changes when any file of the folder changes (cheap: names, sizes and times only)."""
        out = []
        for name in (CLIENT, APPS):
            try:
                st = os.stat(os.path.join(self.dir, name))
                out.append((name, st.st_mtime_ns, st.st_size))
            except OSError:
                out.append((name, 0, 0))
        try:
            with os.scandir(os.path.join(self.dir, ACCOUNTS)) as it:
                for e in it:
                    if e.name.endswith(".json"):
                        st = e.stat(follow_symlinks=False)
                        out.append((e.name, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
        return tuple(sorted(out))

    # -- the apps

    def register(self) -> None:
        """This app's entry in apps.json: its scopes, for every sign-in to ask for."""
        with self.locked():
            path = os.path.join(self.dir, APPS)
            apps = _read(path) or {}
            if (apps.get(self.app) or {}).get("scopes") != self.scopes:
                apps[self.app] = {"scopes": self.scopes, "updated": time.time()}
                _write(path, apps)

    def apps(self) -> Dict[str, dict]:
        return _read(os.path.join(self.dir, APPS)) or {}

    def ask_scopes(self, address: str = "") -> List[str]:
        """What a sign-in asks Google for: this app's scopes, every other app's (apps.json), and -- signing in to an
        account again -- what it was granted before."""
        extra: List[str] = []
        for name, entry in sorted(self.apps().items()):
            if isinstance(entry, dict):
                extra += [s for s in entry.get("scopes") or [] if isinstance(s, str)]
        acct = self.account(address) if address else None
        return _merged(self.scopes, extra, (acct or {}).get("scopes") or [])

    # -- the client

    def client(self) -> Optional[dict]:
        got = _read(os.path.join(self.dir, CLIENT))
        try:
            return check_client(got) if got else None
        except ClientError:
            return None

    def set_client(self, client) -> dict:
        """The client every app signs in with from now on (checked; 0600). ClientError: not one."""
        client = check_client(client)
        with self.locked():
            _write(os.path.join(self.dir, CLIENT), client)
        return client

    def client_of(self, account: dict) -> Optional[dict]:
        """The client an account was signed in with: the shared one, or one kept beside it (clients/)."""
        cid = str((account or {}).get("client_id") or "")
        cur = self.client()
        if cur is not None and (not cid or client_id(cur) == cid):
            return cur
        if not cid:
            return None
        got = _read(os.path.join(self.dir, CLIENTS, urllib.parse.quote(cid, safe="") + ".json"))
        try:
            return check_client(got) if got else None
        except ClientError:
            return None

    def forget_client(self) -> None:
        """The shared client deleted -- only when no account is kept (no app signs in with it any more)."""
        with self.locked():
            if not self._accounts():
                _remove(os.path.join(self.dir, CLIENT))

    # -- the accounts

    def _path(self, address: str) -> str:
        return os.path.join(self.dir, ACCOUNTS, file_of(address))

    def _accounts(self) -> List[dict]:
        out = []
        try:
            names = sorted(os.listdir(os.path.join(self.dir, ACCOUNTS)))
        except OSError:
            return []
        for name in names:
            if not name.endswith(".json"):
                continue
            got = _read(os.path.join(self.dir, ACCOUNTS, name))
            if got and got.get("address") and got.get("refresh_token"):
                got.setdefault("apps", [])
                got.setdefault("left", [])
                got.setdefault("scopes", [])
                out.append(got)
        return out

    def accounts(self) -> List[dict]:
        """Every account kept, in address order."""
        return self._accounts()

    def account(self, address: str) -> Optional[dict]:
        try:
            got = _read(self._path(address))
        except ValueError:
            return None
        if not got or not got.get("refresh_token"):
            return None
        got.setdefault("apps", [])
        got.setdefault("left", [])
        got.setdefault("scopes", [])
        return got

    def covers(self, account: Optional[dict], scopes: Optional[Iterable[str]] = None) -> bool:
        """Whether `account`'s grant covers `scopes` (this app's)."""
        return bool(account) and set(self.scopes if scopes is None else scopes) <= set(account.get("scopes") or [])

    def uses(self, account: Optional[dict]) -> bool:
        return bool(account) and self.app in (account.get("apps") or [])

    def left(self, account: Optional[dict]) -> bool:
        return bool(account) and self.app in (account.get("left") or [])

    def others(self, account: Optional[dict]) -> List[str]:
        """The other apps that use `account`."""
        return [x for x in (account or {}).get("apps") or [] if x != self.app]

    def save(self, address: str, refresh_token: str, scopes: Iterable[str], client: dict) -> dict:
        """A sign-in this app made, kept: the account's token and what Google granted, this app among its users (no
        longer among those the user removed it from). Another app using it takes the new token up."""
        address = address.strip().lower()
        with self.locked():
            old = self.account(address) or {}
            new = {"address": address, "refresh_token": refresh_token, "client_id": client_id(client),
                   "scopes": sorted(set(scopes)), "apps": _merged(old.get("apps"), [self.app]),
                   "left": [x for x in old.get("left") or [] if x != self.app], "updated": time.time(),
                   "by": self.app}
            _write(self._path(address), new)
        return new

    def join(self, address: str) -> Optional[dict]:
        """An account another app signed in, taken up by this one (it uses it from now on)."""
        with self.locked():
            acct = self.account(address)
            if acct is None:
                return None
            if self.app not in acct["apps"] or self.app in acct["left"]:
                acct["apps"] = _merged(acct["apps"], [self.app])
                acct["left"] = [x for x in acct["left"] if x != self.app]
                _write(self._path(address), acct)
            return acct

    def token_changed(self, address: str, refresh_token: str) -> None:
        """Google gave a new refresh token as an access token was refreshed: kept for every app."""
        with self.locked():
            acct = self.account(address)
            if acct is not None and refresh_token and acct["refresh_token"] != refresh_token:
                acct["refresh_token"] = refresh_token
                acct["updated"] = time.time()
                _write(self._path(address), acct)

    def leave(self, address: str) -> Tuple[List[str], bool]:
        """This app stops using an account -> (the apps still using it, whether its token was revoked). The last app
        to leave it: the token revoked at Google and the file deleted."""
        with self.locked():
            acct = self.account(address)
            if acct is None:
                return [], False
            acct["apps"] = [x for x in acct["apps"] if x != self.app]
            if acct["apps"]:
                acct["left"] = _merged(acct["left"], [self.app])
                acct["updated"] = time.time()
                _write(self._path(address), acct)
                return list(acct["apps"]), False
            client = self.client_of(acct)
            _remove(self._path(address))
        return [], revoke(acct["refresh_token"], client)

    # -- what an app kept before

    def take_over(self, client, tokens: Dict[str, dict]) -> List[str]:
        """What an app kept before the folder was shared (its credentials.json) moved in: its client -- the shared
        one if there is none yet, else kept beside it when it is another -- and its accounts' sign-ins, by address ->
        the addresses taken. An account the folder keeps already keeps its token, unless this one was granted more."""
        try:
            client = check_client(client)
        except ClientError:
            return []
        taken = []
        with self.locked():
            cur = self.client()
            if cur is None:
                _write(os.path.join(self.dir, CLIENT), client)
            elif client_id(cur) != client_id(client):
                os.makedirs(os.path.join(self.dir, CLIENTS), mode=0o700, exist_ok=True)
                _write(os.path.join(self.dir, CLIENTS, urllib.parse.quote(client_id(client), safe="") + ".json"),
                       client)
            for address, tok in tokens.items():
                rt = (tok or {}).get("refresh_token")
                try:
                    file_of(address)
                except ValueError:
                    continue
                if not rt:
                    continue
                address = address.strip().lower()           # (the app signed in with it: its scopes granted)
                scopes = sorted(set((tok or {}).get("scopes") or []) | set(self.scopes))
                old = self.account(address)
                if old is not None and not set(scopes) > set(old["scopes"]):
                    old["apps"] = _merged(old["apps"], [self.app])
                    old["left"] = [x for x in old["left"] if x != self.app]
                    _write(self._path(address), old)
                else:
                    _write(self._path(address), {
                        "address": address, "refresh_token": rt, "client_id": client_id(client), "scopes": scopes,
                        "apps": _merged((old or {}).get("apps"), [self.app]),
                        "left": [x for x in (old or {}).get("left") or [] if x != self.app], "updated": time.time(),
                        "by": self.app})
                taken.append(address)
        return taken

    # -- a client found in the downloads

    def download_places(self) -> List[Tuple[str, str, bool]]:
        """Where a client's file may be downloaded: (as the panel names it, the folder, whether Galaxia owns it) --
        the Browser app's downloads (its data folder), then the user's own Downloads."""
        user = os.environ.get(DOWNLOADS_ENV) or os.path.join(os.path.expanduser("~"), "Downloads")
        return [("Browser", os.path.join(self.home, "apps", "browser", "data", "downloads"), True),
                ("Downloads", user, False)]

    def found_clients(self, since: float = 0.0) -> List[dict]:
        """Google client files in the downloads, the newest first: each a small .json (at most MOST bytes) whose
        content is a Desktop app client of Google's (matched on content, not on its name) -> [{name, where, path,
        ours, client_id, at}]. `since`: only files written since then."""
        out = []
        for where, folder, ours in self.download_places():
            try:
                with os.scandir(folder) as it:
                    entries = list(it)
            except OSError:
                continue
            for e in entries:
                if not e.name.lower().endswith(".json"):
                    continue
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode) or st.st_size > MOST or st.st_mtime < since:
                    continue
                try:
                    with open(e.path, "rb") as f:
                        data = f.read(MOST + 1)
                    client = check_client(data)
                except (OSError, ClientError):
                    continue
                cid = client_id(client)
                if not cid.endswith(GOOGLE_IDS):
                    continue
                out.append({"name": e.name, "where": where, "path": e.path, "ours": ours, "client_id": cid,
                            "at": st.st_mtime})
        out.sort(key=lambda x: -x["at"])
        return out

    def found(self) -> Optional[dict]:
        """The client file the setup screen offers, as the panel may see it ({name, where}) -- none when a client is
        kept already."""
        if self.client() is not None:
            return None
        got = self.found_clients()
        return {"name": got[0]["name"], "where": got[0]["where"]} if got else None

    def take_found(self, name: str, where: str, since: float = 0.0) -> dict:
        """A client file found in the downloads kept as the shared client; the Browser's copy deleted (never the
        user's own Downloads files) -> the client. ClientError: no such file (any more)."""
        for f in self.found_clients(since):
            if f["name"] == name and f["where"] == where:
                with open(f["path"], "rb") as fh:
                    client = self.set_client(fh.read(MOST + 1))
                if f["ours"]:
                    _remove(f["path"])
                return client
        raise ClientError(f"{name} isn't in {where} any more.")


# -- "Set it up for me"

STEPS = (("browser", "Browser ready"), ("login", "Log in to Google"), ("project", "Make a project"),
         ("apis", "Turn on Gmail and Calendar"), ("consent", "Set up the consent screen"),
         ("publish", "Publish it for your accounts"), ("client", "Make the client"), ("download", "Save the client"))
STEP_IDS = tuple(s for s, _ in STEPS)
STATES = ("now", "done", "your_turn", "failed")
RECIPE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "google_setup.md")


class AutoSetup:
    """The app's own agent making the OAuth client in the Galaxia Browser (google_setup.md), its progress reported
    step by step through the app's `setup` tool and shown on the setup screen; the client's file taken from the
    downloads as it lands. `ask(text, kind_fields)` sends the agent a message (-> whether it went), `stop()` stops
    its turn, `changed()` tells the panels."""

    def __init__(self, shared: Shared, label: str, tool: str, ask: Callable[[str, dict], bool],
                 stop: Callable[[], None], changed: Callable[[], None]):
        self.shared, self.label, self.tool = shared, label, tool
        self._ask, self._stop, self._changed = ask, stop, changed
        self.lock = threading.RLock()
        self.state: Optional[dict] = None
        self._before: Dict[str, float] = {}       # the client files in the downloads as it started: not its download

    def public(self) -> Optional[dict]:
        """What the panel shows (never a secret)."""
        with self.lock:
            return json.loads(json.dumps(self.state)) if self.state else None

    def running(self) -> bool:
        with self.lock:
            return bool(self.state and self.state["running"])

    def message(self, request: str) -> str:
        with open(RECIPE, encoding="utf-8") as f:
            recipe = f.read()
        return (f"({self.label} · setup: Make a Google sign-in client in the Browser) request {request}\n\n" +
                recipe.replace("{app}", self.label).replace("{tool}", self.tool).replace("{request}", request))

    def start(self) -> dict:
        with self.lock:
            if self.state and self.state["running"]:
                return self.public()
            request = "s" + secrets.token_hex(3)
            self._before = {f["path"]: f["at"] for f in self.shared.found_clients()}
            self.state = {"request": request, "running": True, "started": time.time(), "result": "",
                          "steps": [{"id": s, "label": t, "state": "now" if s == "browser" else "todo", "note": ""}
                                    for s, t in STEPS],
                          "account": "", "project": "", "need": "", "note": "", "no_browser": False}
        if not self._ask(self.message(request), {"kind": "setup", "fields": {"what": "Make a Google sign-in client"}}):
            with self.lock:
                self.state.update(running=False, result="failed",
                                  note=f"{self.label}'s agent couldn't be started. Open the panel in a task and try again.")
        self._changed()
        return self.public()

    def _step(self, sid: str) -> Optional[dict]:
        return next((s for s in self.state["steps"] if s["id"] == sid), None)

    def report(self, args: dict) -> str:
        """The agent's `setup` tool -> what it is told."""
        with self.lock:
            st = self.state
            if not st or str(args.get("request") or "") != st["request"]:
                return "That isn't the setup the user started: stop."
            if st["result"] == "cancelled":
                return "The user cancelled the setup: stop now, and leave the Browser as it is."
            if st["result"] == "ready":
                return f"{self.label} has the client already: you're done. Say so to the user in one line."
            sid, state = str(args.get("step") or ""), str(args.get("state") or "")
            if sid not in STEP_IDS or state not in STATES:
                return f"step: one of {', '.join(STEP_IDS)}; state: one of {', '.join(STATES)}."
            note = " ".join(str(args.get("note") or "").split())[:200]
            for k in ("account", "project"):
                v = " ".join(str(args.get(k) or "").split())[:120]
                if v:
                    st[k] = v
            step = self._step(sid)
            i = STEP_IDS.index(sid)
            for s in st["steps"][:i]:                       # (the steps before it: done, or skipped)
                if s["state"] in ("todo", "now", "your_turn"):
                    s["state"] = "done"
            step["state"], step["note"] = state, note
            st["need"] = str(args.get("need") or "") if state == "your_turn" else ""
            st["no_browser"] = sid == "browser" and state == "failed"
            if state == "done" and i + 1 < len(STEPS) and st["steps"][i + 1]["state"] == "todo":
                st["steps"][i + 1]["state"] = "now"
            if state == "failed":
                st.update(running=False, result="failed", note=note)
        self.poll()
        self._changed()
        with self.lock:
            st = self.state
            if st["result"] == "ready":
                return f"{self.label} has the client now: you're done. Say so to the user in one line; don't open the file."
            if state == "failed":
                return "Noted: the setup screen shows it. Stop here."
            if state == "your_turn":
                if st["need"] == "addresses":
                    return "The setup screen asks the user for their addresses. End your turn now; you'll get them in a new message."
                return "The setup screen tells the user. Wait in the Browser until they've done it (browser_wait, again and again), then go on."
            if sid == "download" and state == "done":
                return f"{self.label} is watching the downloads for the file; nothing more to do. Don't open it."
            return "Noted. Go on."

    def answer(self, addresses: List[str]) -> None:
        """The user's addresses, for the agent to add as test users (publishing was refused)."""
        with self.lock:
            st = self.state
            if not st or not st["running"] or st["need"] != "addresses":
                raise ValueError("Nothing is asked now.")
            st["need"] = ""
            step = self._step("publish")
            step["state"], step["note"] = "now", ""
            request = st["request"]
        text = (f"({self.label} · setup: Test users) request {request}\n\nThe user's Google addresses, to add as "
                f"test users on the Audience page -- each typed and committed on its own (Enter), then Save: " +
                ", ".join(addresses) + f"\nThen go on from step 6, reporting with {self.tool}.")
        # (1.16) the addresses the user typed: their own words, shown whole beside the line where setup is shared
        self._ask(text, {"kind": "setup", "fields": {"what": "Add test users", "words": ", ".join(addresses)}})
        self._changed()

    def cancel(self) -> None:
        with self.lock:
            st = self.state
            if not st or not st["running"]:
                return
            st.update(running=False, result="cancelled", need="")
        try:
            self._stop()
        except Exception:
            pass
        self._changed()

    def dismiss(self) -> None:
        """The progress put away (after it ended)."""
        with self.lock:
            if self.state and not self.state["running"]:
                self.state = None
        self._changed()

    def poll(self) -> bool:
        """While it runs: a client file downloaded since it started (one that wasn't there then, or was written
        again -- compared file by file, not by the clock) taken as the shared client -> whether it was."""
        with self.lock:
            st = self.state
            if not st or not st["running"]:
                return False
            before = dict(self._before)
        got = [f for f in self.shared.found_clients() if before.get(f["path"]) != f["at"]]
        if not got:
            return False
        try:
            self.shared.take_found(got[0]["name"], got[0]["where"])
        except (ClientError, OSError):
            return False
        with self.lock:
            st = self.state
            for s in st["steps"]:
                s["state"] = "done"
            st.update(running=False, result="ready", need="")
        self._changed()
        return True
