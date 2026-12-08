"""Times as Google Calendar gives them, and the user's time zone.

An event's `start` and `end` are {dateTime: RFC 3339, timeZone?} for a timed event, or {date: YYYY-MM-DD} for an all-day
one (its `end` date not included). Inside the app a moment is an aware datetime, or epoch milliseconds for the panel."""

import os
import re
import time
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = timezone.utc


def local_zone_name() -> str:
    """The computer's IANA time zone name, or "" when it can't be told."""
    name = os.environ.get("TZ", "")
    if name and _zone_ok(name.lstrip(":")):
        return name.lstrip(":")
    try:
        target = os.path.realpath("/etc/localtime")
        m = re.search(r"zoneinfo/(.+)$", target)
        if m and _zone_ok(m.group(1)):
            return m.group(1)
    except OSError:
        pass
    return ""


def _zone_ok(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def zone(name: str) -> tzinfo:
    """The zone named, else the computer's, else UTC."""
    for n in (name, local_zone_name()):
        if n:
            try:
                return ZoneInfo(n)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return UTC


def now() -> datetime:
    return datetime.fromtimestamp(time.time(), UTC)


def ms(dt: datetime) -> int:
    return int(round(dt.timestamp() * 1000))


def from_ms(value: float, tz: tzinfo = UTC) -> datetime:
    return datetime.fromtimestamp(value / 1000.0, tz)


def parse_rfc3339(s: str) -> datetime:
    """An RFC 3339 time -> aware datetime (UTC when it gives no offset)."""
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def parse_in(s: str, tz: tzinfo) -> datetime:
    """An RFC 3339 time; one with no offset read in `tz` (the event's own zone)."""
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


def parse_day(s: str) -> date:
    return date.fromisoformat(s[:10])


def rfc3339(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if dt.tzinfo is UTC else dt.isoformat(timespec="seconds")


def is_all_day(part: Optional[dict]) -> bool:
    return bool(part) and "date" in part and "dateTime" not in part


def moment(part: dict, tz: tzinfo) -> datetime:
    """An event's start or end as an aware datetime: an all-day one's day at midnight in `tz`."""
    if part.get("dateTime"):
        return parse_rfc3339(part["dateTime"])
    d = parse_day(part["date"])
    return datetime(d.year, d.month, d.day, tzinfo=tz)


def at_midnight(d: date, tz: tzinfo) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=tz)


def parse_given(value: str, tz: tzinfo) -> tuple:
    """A time an agent or the panel gives: "YYYY-MM-DD" (a day: (date, True)), or an ISO time, with an offset or in
    the user's zone `tz` -> (aware datetime, False). ValueError: neither."""
    s = str(value or "").strip()
    if not s:
        raise ValueError("no time given")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return date.fromisoformat(s), True
    s = s.replace(" ", "T", 1) if re.match(r"\d{4}-\d{2}-\d{2} \d", s) else s
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt, False


def said_time(dt: datetime, tz: tzinfo) -> str:
    """'10:30 AM' in `tz`."""
    d = dt.astimezone(tz)
    h = d.hour % 12 or 12
    return f"{h}:{d.minute:02d} {'AM' if d.hour < 12 else 'PM'}"


def said_day(d, tz: Optional[tzinfo] = None) -> str:
    """'Tue Dec 8'."""
    if isinstance(d, datetime):
        d = d.astimezone(tz) if tz else d
    return f"{d.strftime('%a %b')} {d.day}"


def said_span(start: datetime, end: datetime, all_day: bool, tz: tzinfo) -> str:
    """How an event's time reads to an agent or in a notification: 'Tue Dec 8, 10:00 AM - 11:00 AM' or 'Tue Dec 8
    (all day)'."""
    if all_day:
        last = (end - timedelta(days=1)).date() if isinstance(end, datetime) else end - timedelta(days=1)
        first = start.date() if isinstance(start, datetime) else start
        return f"{said_day(first)} (all day)" if last <= first else f"{said_day(first)} - {said_day(last)} (all day)"
    s, e = start.astimezone(tz), end.astimezone(tz)
    if s.date() == e.date():
        return f"{said_day(s)}, {said_time(s, tz)} - {said_time(e, tz)}"
    return f"{said_day(s)} {said_time(s, tz)} - {said_day(e)} {said_time(e, tz)}"
