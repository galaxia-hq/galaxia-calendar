"""Calendar's backend: a plain program, run as its manifest says (`python -m galaxia_calendar.backend`, in the app's
folder, on its own environment's Python: pyproject.toml). `setup(galaxia)` registers what it answers on the `galaxia`
object (connect()'s, or a test's FakeGalaxia's), then `galaxia.run()` serves it.

The user's Google Calendar (or the sample calendar: GALAXIA_CALENDAR_PROVIDER=sample) in a panel, kept in a local
cache and synced about every 30 seconds while the platform runs (core.py), with AI done by agents that propose and
never write (assist.py).

Its panel's requests, each a route (the panel's galaxia.request; refusals by kind: Invalid 400, Refused 403,
NotFound 404):

    GET  state                      {setup, accounts, settings, calendars, default_cal, tz, now, asks, proposals, agent,
                                     attached, invitations}
    GET  events?start=&end=         {events (occurrences, ms), prep (ids with a note an agent kept on them)}
    GET  event?id=&account=         {event, note}
    GET  search?q=                  {events}
    GET  people?q=                  {people}: guests met before, for autocomplete
    GET  overlay?start=&end=&people=&account=   others beside the user's calendars (people.py): the busy blocks of
                                    the free/busy-only calendars shown, and each person looked up (addresses or
                                    names, comma separated) -> {busy: [{cal, busy, error, at}], people: [{email, name,
                                    account, access: full | busy | none | unknown, events, busy, kept, error}]}
    POST keep {email, account?}     a person's calendar added to the account's list -> {calendar, busy_only, name}
    POST unsubscribe {cal}          a calendar shared with the user taken off its account's list -> {removed}
    GET  brief?day=YYYY-MM-DD       {day, note, facts, ask}
    POST view {view, date, start, end, event}   what the panel shows: agents' "open", told to them after 2 s
    POST create {cal, event, proposal?}         a new event -> {event}
    POST update {id, account?, scope, event, proposal?}   an occurrence changed (scope this | following | all; event's
                                    to_cal: another calendar of its account) -> {event}
    POST delete {id, account?, scope}   deleted in UNDO_WAIT seconds -> {pending}; POST undo_delete {pending}
    POST rsvp {id, response, scope, account?}   the user's answer to an invitation, as that account -> {event}
    POST freebusy {emails, start, end, minutes?}   {busy, errors, slots}
    POST ask {kind, text?, day?}    its own agent asked (quick_add | find_time | brief) -> {ask}
    POST tell {text, event?, account?, proposal?, slot?}   the user's words from a "Tell agent" box, sent as they are
                                    to its own agent with what was selected: an event (an occurrence's id), an agent's
                                    suggestion, or an empty slot {start, end (ms, or days with all_day), cal}
                                    -> {ask, channel, held}
    POST drop_ask {id}
    POST proposal {id, action: accept | discard | done, changed?, event?}
    POST settings {...}             -> {settings}
    POST signin {client, hint?}     an account added, or signed in again (hint: its address): the OAuth client JSON
                                    (none: the one kept) -> {url}: Google's consent page (sample: {added})
    POST cancel_signin              the sign-in waiting for Google given up
    POST account {email, label?, color?}   an account's name and colour -> {account}
    POST remove_account {email}     an account removed: its sign-in and cache deleted -> {setup}
    POST disconnect                 every account removed
    POST google/use_found {name, where}   a client file found in the downloads kept as the shared client, then
                                    signed in with -> {url}
    POST google/auto                "Set it up for me": its own agent makes the client in the Browser -> {setup}
    POST google/auto/cancel, google/auto/dismiss, google/auto/answer {addresses}   ... stopped, put away, answered
    POST notified {where}           a notification of it opened
    POST sync                       synced now"""

import os
import time

from galaxia_app import GalaxiaError, Invalid, ToolResult, connect

from galaxia_calendar.assist import Assist
from galaxia_calendar.core import UNDO_WAIT, Core
from galaxia_calendar.people import People
from galaxia_calendar.times import at_midnight, from_ms, parse_day


class Calendar(People, Assist, Core):    # (the hooks first: refresh_others; changed_by_others, answered_invite)
    def __init__(self, galaxia, make_provider=None):
        Core.__init__(self, galaxia, make_provider)
        self._assist_init()
        self._people_init()

    def state(self, instance) -> dict:
        try:
            attached = self.galaxia.at(instance).agents.attached() if instance else []
        except GalaxiaError:
            attached = []
        return {"setup": self.setup(), "accounts": self.accounts_shown(), "settings": self.settings(),
                "calendars": self.calendars(), "default_cal": self.default_cal(),
                "tz": self.tz_name() or "UTC", "now": time.time(), "asks": self.asks_shown(),
                "proposals": self.proposals_shown(), "attached": attached,
                "agent": {"channel": self.own_channel(), "error": self.store.get("agent_error") or "",
                          "held": os.environ.get("GALAXIA_CALENDAR_AGENTS", "").lower() == "held",
                          "none": not self.instances() and not self.own_channel()},
                "invitations": self.invitations()}

    def invitations(self) -> list:
        now = time.time() * 1000
        t0, t1 = from_ms(now), from_ms(now + 120 * 86400000)
        out, seen = [], set()
        for o in self.occurrences(t0, t1, [c["id"] for c in self.calendars()]):
            key = o["series"] or o["id"]
            if o["rsvp"] == "needsAction" and not o["organizer"]["self"] and key not in seen:
                seen.add(key)
                out.append(o)
        return out[:20]

    def events(self, q: dict) -> dict:
        try:
            a, b = int(q.get("start") or 0), int(q.get("end") or 0)
        except ValueError:
            raise Invalid("start, end: milliseconds") from None
        if not a or not b or b <= a or b - a > 120 * 86400000:
            raise Invalid("start and end: a range of at most 120 days")
        evs = self.occurrences(from_ms(a), from_ms(b))
        prep = [o["id"] for o in evs if self.store.note(f"prep:{o['id']}")]
        return {"events": evs, "prep": prep}

    def brief(self, day: str) -> dict:
        tz = self.tz()
        try:
            d = parse_day(day)
        except ValueError:
            raise Invalid("day: YYYY-MM-DD") from None
        _, facts = self.day_facts(d)
        waiting = next((a for a in self.asks_shown() if a["kind"] == "brief" and a.get("day") == d.isoformat()), None)
        del tz
        return {"day": d.isoformat(), "note": self.store.note(f"brief:{d.isoformat()}"), "facts": facts,
                "ask": waiting}


def _object(body) -> dict:
    if not isinstance(body, dict):
        raise Invalid("a JSON object, please")
    return body


def setup(galaxia, make_provider=None) -> Calendar:
    """Calendar's handlers, registered on `galaxia` -> what it keeps (Calendar). `make_provider(kind, saved)`: a
    test's own provider in place of Google's or the sample's."""
    app = Calendar(galaxia, make_provider)

    @galaxia.instances.on_open
    def opened(here, args):
        return {"title": "Calendar"}

    @galaxia.schedules.on("tick")
    def tick(due):
        app.tick()

    @galaxia.agents.on_attached
    @galaxia.agents.on_detached
    def agents_changed(here, channel):
        try:
            here.panels.tell({"kind": "agents", "attached": here.agents.attached()})
        except GalaxiaError:
            pass

    # -- its agents' tools

    def answer(fn):
        try:
            got = fn()
        except GalaxiaError as exc:
            return ToolResult.error(str(exc))
        return got if isinstance(got, ToolResult) else ToolResult.text(str(got))

    @galaxia.tools.handle("list")
    def list_tool(here, args, caller):
        return answer(lambda: app.list_tool(here.instance, args))

    @galaxia.tools.handle("event")
    def event_tool(here, args, caller):
        return answer(lambda: app.event_tool(here.instance, args))

    @galaxia.tools.handle("free")
    def free_tool(here, args, caller):
        return answer(lambda: app.free_tool(here.instance, args))

    @galaxia.tools.handle("propose")
    def propose_tool(here, args, caller):
        return answer(lambda: app.propose_tool(here, args, caller))

    @galaxia.tools.handle("note")
    def note_tool(here, args, caller):
        return answer(lambda: app.note_tool(here, args, caller))

    @galaxia.tools.handle("setup")
    def setup_tool(here, args, caller):
        return answer(lambda: app.setup_tool(args))

    # -- its panel's requests (module doc)

    @galaxia.requests.get("state")
    def state(here, q):
        return app.state(here.instance)

    @galaxia.requests.get("events")
    def events(here, q):
        return app.events(q)

    @galaxia.requests.get("event")
    def event(here, q):
        o = app.find(q.get("id", ""), q.get("account") or None)
        return {"event": o, "note": app.store.note(f"prep:{o['id']}")}

    @galaxia.requests.get("search")
    def search(here, q):
        return {"events": app.search(q.get("q", ""))}

    @galaxia.requests.get("people")
    def people(here, q):
        return {"people": app.people(q.get("q", ""))}

    @galaxia.requests.get("overlay")
    def overlay(here, q):
        return app.overlay(q)

    @galaxia.requests.post("keep")
    def keep(here, ask):
        ask = _object(ask)
        return app.keep_person(str(ask.get("email") or ""), str(ask.get("account") or "") or None)

    @galaxia.requests.post("unsubscribe")
    def unsubscribe(here, ask):
        return app.remove_calendar(str(_object(ask).get("cal") or ""))

    @galaxia.requests.get("brief")
    def brief(here, q):
        return app.brief(q.get("day", ""))

    @galaxia.requests.post("view")
    def view(here, ask):
        app.viewed(here.instance, _object(ask))
        return {"ok": True}

    @galaxia.requests.post("create")
    def create(here, ask):
        ask = _object(ask)
        occ = app.create(str(ask.get("cal") or ""), _object(ask.get("event")))
        if ask.get("proposal"):
            app.settle(here.instance, {"id": ask["proposal"], "action": "done", "changed": bool(ask.get("changed")),
                                       "event": occ["id"]})
        return {"event": occ}

    @galaxia.requests.post("update")
    def update(here, ask):
        ask = _object(ask)
        occ = app.update(str(ask.get("id") or ""), _object(ask.get("event")), str(ask.get("scope") or "this"),
                         str(ask.get("account") or "") or None)
        if ask.get("proposal"):
            app.settle(here.instance, {"id": ask["proposal"], "action": "done", "changed": bool(ask.get("changed")),
                                       "event": occ.get("id")})
        return {"event": occ}

    @galaxia.requests.post("delete")
    def delete(here, ask):
        ask = _object(ask)
        return app.delete(str(ask.get("id") or ""), str(ask.get("scope") or "this"),
                          wait=0 if ask.get("now") else UNDO_WAIT, account=str(ask.get("account") or "") or None)

    @galaxia.requests.post("undo_delete")
    def undo_delete(here, ask):
        return {"undone": app.undo_delete(str(_object(ask).get("pending") or ""))}

    @galaxia.requests.post("rsvp")
    def rsvp(here, ask):
        ask = _object(ask)
        return {"event": app.rsvp(str(ask.get("id") or ""), str(ask.get("response") or ""),
                                  str(ask.get("scope") or "this"), str(ask.get("account") or "") or None)}

    @galaxia.requests.post("freebusy")
    def freebusy(here, ask):
        ask = _object(ask)
        emails = [app.resolve_guest(e) for e in ask.get("emails") or [] if str(e).strip()]
        try:
            a, b = int(ask["start"]), int(ask["end"])
        except (KeyError, TypeError, ValueError):
            raise Invalid("start, end: milliseconds") from None
        if b <= a or b - a > 62 * 86400000:
            raise Invalid("a range of at most two months")
        minutes = int(ask.get("minutes") or app.settings()["default_length"])
        slots, fb = app.open_slots(emails, minutes, a, b, ask.get("working", True) is not False,
                                   int(ask.get("most") or 12), account=str(ask.get("account") or "") or None)
        return {**fb, "slots": [[s, e] for s, e in slots]}

    @galaxia.requests.post("ask")
    def ask_agent(here, ask):
        ask = _object(ask)
        return {"ask": app.ask(str(ask.get("kind") or ""), ask, here)}

    @galaxia.requests.post("tell")
    def tell(here, ask):
        return app.tell(_object(ask), here)

    @galaxia.requests.post("drop_ask")
    def drop_ask(here, ask):
        app.drop_ask(str(_object(ask).get("id") or ""))
        return {"ok": True}

    @galaxia.requests.post("proposal")
    def proposal(here, ask):
        return app.settle(here.instance, _object(ask))

    @galaxia.requests.post("settings")
    def settings(here, ask):
        return {"settings": app.set_settings(_object(ask))}

    @galaxia.requests.post("signin")
    def signin(here, ask):
        ask = _object(ask)
        return app.sign_in(ask.get("client"), str(ask.get("hint") or ""))

    @galaxia.requests.post("cancel_signin")
    def cancel_signin(here, ask):
        return {"setup": app.cancel_sign_in()}

    @galaxia.requests.post("account")
    def account(here, ask):
        ask = _object(ask)
        return {"account": app.set_account(str(ask.get("email") or ""), ask.get("label"), ask.get("color"))}

    @galaxia.requests.post("remove_account")
    def remove_account(here, ask):
        return {"setup": app.remove_account(str(_object(ask).get("email") or ""))}

    @galaxia.requests.post("disconnect")
    def disconnect(here, ask):
        return {"setup": app.disconnect()}

    @galaxia.requests.post("google/use_found")
    def use_found(here, ask):
        ask = _object(ask)
        return app.use_found(str(ask.get("name") or ""), str(ask.get("where") or ""))

    @galaxia.requests.post("google/auto")
    def auto_start(here, ask):
        return {"setup": app.auto_start(here)}

    @galaxia.requests.post("google/auto/cancel")
    def auto_cancel(here, ask):
        app.need_auto().cancel()
        return {"setup": app.setup()}

    @galaxia.requests.post("google/auto/answer")
    def auto_answer(here, ask):
        return {"setup": app.auto_answer(_object(ask).get("addresses"))}

    @galaxia.requests.post("google/auto/dismiss")
    def auto_dismiss(here, ask):
        app.need_auto().dismiss()
        return {"setup": app.setup()}

    @galaxia.requests.post("notified")
    def notified(here, ask):
        where = _object(ask).get("where") or {}
        if isinstance(where, dict) and where.get("event"):
            app.seen_event(str(where["event"]))
        return {"ok": True}

    @galaxia.requests.post("sync")
    def sync_now(here, ask):
        app.sync()
        return {"setup": app.setup()}

    app.start()
    return app


__all__ = ["setup", "Calendar", "at_midnight"]


if __name__ == "__main__":
    galaxia = connect()
    app = setup(galaxia)
    galaxia.run()
    app.stop()
