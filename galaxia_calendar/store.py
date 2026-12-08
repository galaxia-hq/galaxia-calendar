"""Calendar's local cache, calendar.db in the app's data folder (SQLite): what each account's provider last gave -- its
calendars and their events, each event as the provider's JSON (a series once, with its changed occurrences) -- the
sync tokens, and the app's own records: settings, the accounts, agents' proposals, notes kept on events and daily briefs, asks
of its own agent, reminders and items already told or notified. Safe from any thread (one connection, one lock).

A calendar is kept by its key, "<account>|<calendar id>" (core.ckey): two accounts may each hold a calendar of the
same id, such as a team calendar both see."""

import json
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional

SCHEMA = """
create table if not exists kv (key text primary key, value text);
create table if not exists calendars (id text primary key, data text, ord integer);
create table if not exists events (cal text, id text, series text, start_ms integer, end_ms integer,
    recurring integer, status text, data text, primary key (cal, id));
create index if not exists events_span on events (cal, start_ms, end_ms);
create index if not exists events_series on events (cal, series);
create table if not exists syncs (cal text primary key, token text, at real);
create table if not exists proposals (id text primary key, status text, ask text, data text, created real, done real);
create table if not exists notes (key text primary key, kind text, data text, at real);
create table if not exists asks (id text primary key, kind text, status text, data text, at real, done real);
create table if not exists marks (key text primary key, at real);
create table if not exists peeks (key text primary key, at real, data text);
"""

FAR_END = 2 ** 53        # a series with no end: its end_ms


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("pragma journal_mode=wal")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            try:
                self.db.close()
            except sqlite3.Error:
                pass

    def _all(self, sql: str, args: Iterable = ()) -> List[sqlite3.Row]:
        with self._lock:
            return self.db.execute(sql, tuple(args)).fetchall()

    def _one(self, sql: str, args: Iterable = ()):
        with self._lock:
            return self.db.execute(sql, tuple(args)).fetchone()

    def _do(self, sql: str, args: Iterable = ()) -> None:
        with self._lock:
            self.db.execute(sql, tuple(args))

    # -- key/value (settings, account, state)

    def get(self, key: str, default: Any = None) -> Any:
        row = self._one("select value from kv where key = ?", (key,))
        return json.loads(row[0]) if row else default

    def put(self, key: str, value: Any) -> None:
        if value is None:
            self._do("delete from kv where key = ?", (key,))
        else:
            self._do("insert or replace into kv (key, value) values (?, ?)", (key, json.dumps(value)))

    # -- calendars (by key: "<account>|<id>")

    def put_calendars(self, account: str, cals: List[dict]) -> None:
        """Account `account`'s calendars, as its provider lists them (Google's ids), in place of those it had: the
        events and sync tokens of a calendar it no longer has let go."""
        pre = account + "|"
        with self._lock:
            self.db.execute("begin")
            try:
                keep = [pre + c["id"] for c in cals]
                had = [r[0] for r in self.db.execute("select id from calendars where substr(id, 1, ?) = ?",
                                                     (len(pre), pre)).fetchall()]
                for key in had:
                    if key not in keep:
                        self.db.execute("delete from calendars where id = ?", (key,))
                for i, c in enumerate(cals):
                    self.db.execute("insert or replace into calendars (id, data, ord) values (?, ?, ?)",
                                    (pre + c["id"], json.dumps(c), i))
                gone = [r[0] for r in self.db.execute("select distinct cal from events where substr(cal, 1, ?) = ?",
                                                      (len(pre), pre)).fetchall() if r[0] not in keep]
                for cal in gone:
                    self.db.execute("delete from events where cal = ?", (cal,))
                    self.db.execute("delete from syncs where cal = ?", (cal,))
                self.db.execute("commit")
            except Exception:
                self.db.execute("rollback")
                raise

    def calendars(self, account: Optional[str] = None) -> List[dict]:
        """The calendars kept (of one account, or all), each its provider's JSON with "_key" added."""
        if account is None:
            rows = self._all("select id, data from calendars order by ord")
        else:
            pre = account + "|"
            rows = self._all("select id, data from calendars where substr(id, 1, ?) = ? order by ord", (len(pre), pre))
        return [{**json.loads(r[1]), "_key": r[0]} for r in rows]

    def calendar(self, key: str) -> Optional[dict]:
        row = self._one("select data from calendars where id = ?", (key,))
        return {**json.loads(row[0]), "_key": key} if row else None

    def remove_account(self, account: str) -> None:
        """Everything an account's provider gave let go (the account removed)."""
        pre = account + "|"
        with self._lock:
            for t, col in (("calendars", "id"), ("events", "cal"), ("syncs", "cal")):
                self.db.execute(f"delete from {t} where substr({col}, 1, ?) = ?", (len(pre), pre))

    def rekey(self, account: str) -> None:
        """The cache of the one account kept before there could be several (calendars by their bare ids) put under
        `account`'s keys."""
        pre = account + "|"
        with self._lock:
            self.db.execute("begin")
            try:
                self.db.execute("update calendars set id = ? || id where instr(id, '|') = 0", (pre,))
                self.db.execute("update events set cal = ? || cal where instr(cal, '|') = 0", (pre,))
                self.db.execute("update syncs set cal = ? || cal where instr(cal, '|') = 0", (pre,))
                self.db.execute("commit")
            except Exception:
                self.db.execute("rollback")
                raise

    # -- events

    def put_events(self, cal: str, events: List[dict], spans, replace: bool = False) -> None:
        """Events of calendar `cal` kept (a cancelled one, a series' occurrence aside, removed); `replace`: in place of
        all it had. `spans(event)` -> (start_ms, end_ms) to index it by (a series: its first start, FAR_END)."""
        with self._lock:
            self.db.execute("begin")
            try:
                if replace:
                    self.db.execute("delete from events where cal = ?", (cal,))
                for e in events:
                    eid = e.get("id")
                    if not eid:
                        continue
                    series = e.get("recurringEventId") or ""
                    if e.get("status") == "cancelled" and not series:
                        self.db.execute("delete from events where cal = ? and (id = ? or series = ?)", (cal, eid, eid))
                        continue
                    s, en = spans(e)
                    self.db.execute(
                        "insert or replace into events (cal, id, series, start_ms, end_ms, recurring, status, data) "
                        "values (?, ?, ?, ?, ?, ?, ?, ?)",
                        (cal, eid, series, s, en, 1 if e.get("recurrence") else 0, e.get("status") or "confirmed",
                         json.dumps(e)))
                self.db.execute("commit")
            except Exception:
                self.db.execute("rollback")
                raise

    def event(self, cal: str, eid: str) -> Optional[dict]:
        row = self._one("select data from events where cal = ? and id = ?", (cal, eid))
        return json.loads(row[0]) if row else None

    def find_event(self, eid: str) -> Optional[tuple]:
        """(calendar, event) of an event kept by its id, in any calendar."""
        row = self._one("select cal, data from events where id = ?", (eid,))
        return (row[0], json.loads(row[1])) if row else None

    def find_events(self, eid: str) -> List[tuple]:
        """(calendar, event) of every copy of an event kept by its id: one per calendar holding it (an invitation two
        of the user's accounts got is in each one's calendar, by the same id)."""
        return [(r[0], json.loads(r[1])) for r in self._all("select cal, data from events where id = ? order by cal",
                                                           (eid,))]

    def remove_event(self, cal: str, eid: str) -> None:
        self._do("delete from events where cal = ? and (id = ? or series = ?)", (cal, eid, eid))

    def singles(self, cals: List[str], t0: int, t1: int) -> List[tuple]:
        """(cal, event) of the events that aren't series and overlap [t0, t1): single events, and changed
        occurrences."""
        if not cals:
            return []
        q = ",".join("?" * len(cals))
        return [(r[0], json.loads(r[1])) for r in self._all(
            f"select cal, data from events where cal in ({q}) and recurring = 0 and start_ms < ? and end_ms > ?",
            [*cals, t1, t0])]

    def series(self, cals: List[str], t1: int) -> List[tuple]:
        """(cal, series event) of the series starting before t1."""
        if not cals:
            return []
        q = ",".join("?" * len(cals))
        return [(r[0], json.loads(r[1])) for r in self._all(
            f"select cal, data from events where cal in ({q}) and recurring = 1 and start_ms < ?", [*cals, t1])]

    def exceptions(self, cal: str, series: str) -> List[dict]:
        return [json.loads(r[0]) for r in self._all("select data from events where cal = ? and series = ?",
                                                    (cal, series))]

    def all_events(self, cals: Optional[List[str]] = None) -> List[tuple]:
        if cals is None:
            return [(r[0], json.loads(r[1])) for r in self._all("select cal, data from events")]
        q = ",".join("?" * len(cals))
        return [(r[0], json.loads(r[1])) for r in self._all(f"select cal, data from events where cal in ({q})", cals)]

    def count_events(self) -> int:
        return int(self._one("select count(*) from events")[0])

    # -- sync tokens

    def sync_token(self, cal: str) -> Optional[str]:
        row = self._one("select token from syncs where cal = ?", (cal,))
        return row[0] if row else None

    def set_sync(self, cal: str, token: Optional[str]) -> None:
        self._do("insert or replace into syncs (cal, token, at) values (?, ?, ?)", (cal, token, time.time()))

    def clear(self) -> None:
        """Everything the provider gave forgotten (signed out, or another account): the app's own records kept."""
        with self._lock:
            for t in ("calendars", "events", "syncs"):
                self.db.execute(f"delete from {t}")

    # -- proposals (an agent's: a new event, a change, a deletion, an RSVP)

    def add_proposal(self, data: dict, ask: str = "") -> dict:
        pid = "p" + uuid.uuid4().hex[:8]
        data = {**data, "id": pid, "status": "pending", "ask": ask, "created": time.time()}
        self._do("insert into proposals (id, status, ask, data, created) values (?, ?, ?, ?, ?)",
                 (pid, "pending", ask, json.dumps(data), data["created"]))
        return data

    def proposal(self, pid: str) -> Optional[dict]:
        row = self._one("select data from proposals where id = ?", (pid,))
        return json.loads(row[0]) if row else None

    def set_proposal(self, pid: str, **changes) -> dict:
        p = self.proposal(pid)
        if p is None:
            raise KeyError(pid)
        p.update(changes)
        self._do("update proposals set status = ?, data = ?, done = ? where id = ?",
                 (p["status"], json.dumps(p), p.get("done"), pid))
        return p

    def proposals(self, status: str = "pending") -> List[dict]:
        return [json.loads(r[0]) for r in self._all("select data from proposals where status = ? order by created",
                                                    (status,))]

    def all_proposals(self) -> List[dict]:
        return [json.loads(r[0]) for r in self._all("select data from proposals order by created")]

    def put_proposal(self, p: dict) -> None:
        self._do("update proposals set data = ? where id = ?", (json.dumps(p), p["id"]))

    def proposals_of(self, ask: str) -> List[dict]:
        return [json.loads(r[0]) for r in self._all("select data from proposals where ask = ? order by created",
                                                    (ask,))]

    # -- notes: a note an agent kept on an event (key "prep:<event id>") or a daily brief ("brief:<YYYY-MM-DD>")

    def put_note(self, key: str, kind: str, data: dict) -> dict:
        data = {**data, "at": time.time()}
        self._do("insert or replace into notes (key, kind, data, at) values (?, ?, ?, ?)",
                 (key, kind, json.dumps(data), data["at"]))
        return data

    def note(self, key: str) -> Optional[dict]:
        row = self._one("select data from notes where key = ?", (key,))
        return json.loads(row[0]) if row else None

    def note_keys(self, kind: str) -> List[str]:
        return [r[0] for r in self._all("select key from notes where kind = ?", (kind,))]

    # -- asks of the app's own agent (quick add, find a time, brief) and what the user told it ("tell")

    def add_ask(self, kind: str, data: dict) -> dict:
        aid = "a" + uuid.uuid4().hex[:8]
        data = {**data, "id": aid, "kind": kind, "status": "waiting", "at": time.time()}
        self._do("insert into asks (id, kind, status, data, at) values (?, ?, ?, ?, ?)",
                 (aid, kind, "waiting", json.dumps(data), data["at"]))
        return data

    def ask(self, aid: str) -> Optional[dict]:
        row = self._one("select data from asks where id = ?", (aid,))
        return json.loads(row[0]) if row else None

    def set_ask(self, aid: str, **changes) -> Optional[dict]:
        a = self.ask(aid)
        if a is None:
            return None
        a.update(changes)
        self._do("update asks set status = ?, data = ?, done = ? where id = ?",
                 (a["status"], json.dumps(a), a.get("done"), aid))
        return a

    def asks(self, status: str = "waiting") -> List[dict]:
        return [json.loads(r[0]) for r in self._all("select data from asks where status = ? order by at", (status,))]

    # -- marks: what was already done once (a reminder notified, an item told to agents)

    def marked(self, key: str) -> bool:
        return self._one("select 1 from marks where key = ?", (key,)) is not None

    def mark(self, key: str) -> bool:
        """Marked now -> whether it wasn't before."""
        with self._lock:
            cur = self.db.execute("insert or ignore into marks (key, at) values (?, ?)", (key, time.time()))
            return cur.rowcount > 0

    def unmark(self, key: str) -> None:
        self._do("delete from marks where key = ?", (key,))

    def forget_marks(self, older_than: float) -> None:
        self._do("delete from marks where at < ?", (older_than,))

    # -- peeks: what was last fetched of someone else's calendar, a day at a time (people.py): its busy times, or a
    # person's events; key "<account>|<calendar or address>|<YYYY-MM-DD>"

    def put_peeks(self, rows: Dict[str, dict], at: float) -> None:
        with self._lock:
            self.db.execute("begin")
            try:
                for key, data in rows.items():
                    self.db.execute("insert or replace into peeks (key, at, data) values (?, ?, ?)",
                                    (key, at, json.dumps(data)))
                self.db.execute("commit")
            except Exception:
                self.db.execute("rollback")
                raise

    def peeks(self, keys: List[str]) -> Dict[str, tuple]:
        """The days kept of `keys` -> {key: (when fetched, data)}."""
        if not keys:
            return {}
        q = ",".join("?" * len(keys))
        return {r[0]: (r[1], json.loads(r[2])) for r in self._all(f"select key, at, data from peeks where key in ({q})",
                                                                 keys)}

    def forget_peeks(self, prefix: str = "", older_than: Optional[float] = None) -> None:
        """Peeks of a calendar or an account (`prefix`), or those fetched before `older_than`, let go."""
        if older_than is not None:
            self._do("delete from peeks where at < ?", (older_than,))
        if prefix:
            self._do("delete from peeks where substr(key, 1, ?) = ?", (len(prefix), prefix))
