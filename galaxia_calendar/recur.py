"""Repeating events: the common part of RFC 5545's RRULE, as Google Calendar writes it, expanded here so the app keeps
one copy of a series (its first event, with `recurrence`) and its changed or cancelled occurrences (events with
`recurringEventId` and `originalStartTime`), as Google sends them with singleEvents off.

Supported: FREQ (DAILY, WEEKLY, MONTHLY, YEARLY), INTERVAL, COUNT, UNTIL, BYDAY (with an ordinal for MONTHLY and
YEARLY: 2TU, -1FR), BYMONTHDAY (negative too), BYMONTH, BYSETPOS (one value), WKST; EXDATE and RDATE lines. Anything
else in a rule is ignored, so an unusual series shows its first event and the occurrences the supported parts give.

An occurrence's id is Google's: <series id>_<its original start, UTC, YYYYMMDDTHHMMSSZ> (<series id>_<YYYYMMDD> for
an all-day series), the id Google's API takes for that one occurrence."""

import calendar as _cal
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterator, List, Optional, Tuple

from galaxia_calendar.times import UTC, parse_in, parse_rfc3339, zone

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MAX_PERIODS = 4000        # periods looked at for one series in one expansion (a guard against a rule that never ends)


class Rule:
    def __init__(self, text: str):
        parts = {}
        for item in text.split(":", 1)[-1].split(";"):
            if "=" in item:
                k, v = item.split("=", 1)
                parts[k.strip().upper()] = v.strip()
        self.freq = parts.get("FREQ", "DAILY").upper()
        self.interval = max(1, _int(parts.get("INTERVAL"), 1))
        self.count = _int(parts.get("COUNT"), 0) or None
        self.until = parts.get("UNTIL") or None
        self.byday: List[Tuple[int, int]] = []          # (ordinal or 0, weekday 0=MO)
        for d in filter(None, (parts.get("BYDAY") or "").split(",")):
            m = re.fullmatch(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", d.strip().upper())
            if m:
                self.byday.append((int(m.group(1) or 0), DAYS.index(m.group(2))))
        self.bymonthday = [int(x) for x in (parts.get("BYMONTHDAY") or "").split(",") if re.fullmatch(r"-?\d+", x)]
        self.bymonth = [int(x) for x in (parts.get("BYMONTH") or "").split(",") if x.isdigit()]
        self.bysetpos = _int(parts.get("BYSETPOS"), 0)
        self.wkst = DAYS.index(parts["WKST"].upper()) if parts.get("WKST", "").upper() in DAYS else 0
        self.parts = parts

    def until_moment(self, tz) -> Optional[datetime]:
        if not self.until:
            return None
        u = self.until
        if re.fullmatch(r"\d{8}", u):
            d = date(int(u[:4]), int(u[4:6]), int(u[6:8]))
            return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=tz)
        m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z?)", u)
        if not m:
            return None
        y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
        return datetime(y, mo, d, h, mi, s, tzinfo=UTC if m.group(7) else tz)


def _int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def rule_of(event: dict) -> Optional[Rule]:
    for line in event.get("recurrence") or []:
        if line.upper().startswith("RRULE"):
            return Rule(line)
    return None


def _dates_of(event: dict, name: str, tz) -> List[datetime]:
    """EXDATE or RDATE lines -> moments (an all-day series' as midnights in `tz`)."""
    out = []
    for line in event.get("recurrence") or []:
        head, _, values = line.partition(":")
        if not head.upper().startswith(name):
            continue
        ztz = tz
        m = re.search(r"TZID=([^;:]+)", head)
        if m:
            ztz = zone(m.group(1))
        for v in values.split(","):
            v = v.strip()
            if re.fullmatch(r"\d{8}", v):
                out.append(datetime(int(v[:4]), int(v[4:6]), int(v[6:8]), tzinfo=ztz))
            else:
                mm = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z?)", v)
                if mm:
                    y, mo, d, h, mi, s = (int(x) for x in mm.groups()[:6])
                    out.append(datetime(y, mo, d, h, mi, s, tzinfo=UTC if mm.group(7) else ztz))
    return out


def _days_in_month(y: int, m: int) -> int:
    return _cal.monthrange(y, m)[1]


def _month_days(rule: Rule, y: int, m: int, start: date) -> List[date]:
    """The days of month (y, m) the rule picks."""
    n = _days_in_month(y, m)
    got = set()
    if rule.bymonthday:
        for md in rule.bymonthday:
            d = md if md > 0 else n + 1 + md
            if 1 <= d <= n:
                got.add(date(y, m, d))
    elif rule.byday:
        for ordn, wd in rule.byday:
            all_days = [date(y, m, d) for d in range(1, n + 1) if date(y, m, d).weekday() == wd]
            if ordn == 0:
                got.update(all_days)
            elif 1 <= abs(ordn) <= len(all_days):
                got.add(all_days[ordn - 1] if ordn > 0 else all_days[ordn])
    else:
        if start.day <= n:
            got.add(date(y, m, start.day))
    days = sorted(got)
    if rule.bysetpos and days:
        i = rule.bysetpos - 1 if rule.bysetpos > 0 else rule.bysetpos
        days = [days[i]] if -len(days) <= i < len(days) else []
    return days


def _candidates(rule: Rule, start: date) -> Iterator[date]:
    """The days the rule picks, in order, from `start`'s period on (some before `start`: the caller skips them)."""
    if rule.freq == "DAILY":
        d, k = start, 0
        while k < MAX_PERIODS * 7:
            if not rule.byday or d.weekday() in [wd for _, wd in rule.byday]:
                if not rule.bymonth or d.month in rule.bymonth:
                    yield d
            d += timedelta(days=rule.interval)
            k += 1
    elif rule.freq == "WEEKLY":
        wds = sorted({wd for _, wd in rule.byday}) or [start.weekday()]
        week0 = start - timedelta(days=(start.weekday() - rule.wkst) % 7)
        for p in range(MAX_PERIODS):
            wk = week0 + timedelta(weeks=p * rule.interval)
            for wd in sorted(wds, key=lambda w: (w - rule.wkst) % 7):
                d = wk + timedelta(days=(wd - rule.wkst) % 7)
                if not rule.bymonth or d.month in rule.bymonth:
                    yield d
    elif rule.freq == "MONTHLY":
        y, m = start.year, start.month
        for p in range(MAX_PERIODS):
            if not rule.bymonth or m in rule.bymonth:
                yield from _month_days(rule, y, m, start)
            m += rule.interval
            while m > 12:
                m -= 12
                y += 1
    elif rule.freq == "YEARLY":
        months = rule.bymonth or [start.month]
        for p in range(MAX_PERIODS // 12 + 1):
            y = start.year + p * rule.interval
            for m in sorted(months):
                if rule.byday or rule.bymonthday:
                    yield from _month_days(rule, y, m, start)
                elif start.day <= _days_in_month(y, m):
                    yield date(y, m, start.day)


def instance_id(series_id: str, original: datetime, all_day: bool) -> str:
    if all_day:
        return f"{series_id}_{original.strftime('%Y%m%d')}"
    return f"{series_id}_{original.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}"


def original_key(event: dict, tz) -> Optional[str]:
    """An exception's original start as an instance id's stamp (what instance_id makes)."""
    o = event.get("originalStartTime") or {}
    if o.get("dateTime"):
        return parse_rfc3339(o["dateTime"]).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    if o.get("date"):
        return o["date"].replace("-", "")
    return None


def expand(series: dict, t0: datetime, t1: datetime, tz) -> List[Tuple[str, datetime, datetime]]:
    """The occurrences of `series` (an event with `recurrence`) overlapping [t0, t1) -> [(instance id, start, end)],
    each start and end aware. An all-day series' are midnights in `tz` (the user's zone)."""
    rule = rule_of(series)
    st, en = series.get("start") or {}, series.get("end") or {}
    all_day = "date" in st and "dateTime" not in st
    if all_day:
        d0 = date.fromisoformat(st["date"])
        d1 = date.fromisoformat(en.get("date") or st["date"])
        span = timedelta(days=max(1, (d1 - d0).days))
        ztz = tz
        first = datetime(d0.year, d0.month, d0.day, tzinfo=ztz)
    else:
        ztz = zone(st.get("timeZone") or "") if st.get("timeZone") else None
        first = parse_in(st["dateTime"], ztz or UTC)
        if ztz is None:
            ztz = first.tzinfo or UTC
        first = first.astimezone(ztz)
        span = parse_in(en.get("dateTime") or st["dateTime"], ztz) - parse_in(st["dateTime"], ztz)
    exdates = {_stamp(x, all_day) for x in _dates_of(series, "EXDATE", ztz)}
    out: List[Tuple[str, datetime, datetime]] = []

    def take(s: datetime) -> None:
        if _stamp(s, all_day) in exdates:
            return
        e = s + span
        if all_day:
            e = datetime(*(s.date() + span).timetuple()[:3], tzinfo=ztz)
        if e > t0 and s < t1:
            out.append((instance_id(series["id"], s, all_day), s, e))

    if rule is None:
        take(first)
    else:
        until = rule.until_moment(ztz)
        n = 0
        for d in _candidates(rule, first.date()):
            if d < first.date():
                continue
            s = datetime(d.year, d.month, d.day, first.hour, first.minute, first.second, tzinfo=ztz)
            if s < first:
                continue
            if until is not None and s > until:
                break
            n += 1
            if rule.count and n > rule.count:
                break
            if s >= t1:
                break
            take(s)
    for r in _dates_of(series, "RDATE", ztz):
        take(r if not all_day else datetime(r.year, r.month, r.day, tzinfo=ztz))
    out.sort(key=lambda x: x[1])
    return out


def _stamp(dt: datetime, all_day: bool) -> str:
    return dt.strftime("%Y%m%d") if all_day else dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def until_before(series: dict, occurrence_start: datetime) -> List[str]:
    """`series`' recurrence ending just before the occurrence at `occurrence_start` ("this and following" changed):
    its RRULE's COUNT dropped for an UNTIL the second before it."""
    st = series.get("start") or {}
    all_day = "date" in st and "dateTime" not in st
    out = []
    for line in series.get("recurrence") or []:
        if line.upper().startswith("RRULE"):
            body = line.split(":", 1)[1]
            parts = [p for p in body.split(";") if p and not p.upper().startswith(("UNTIL=", "COUNT="))]
            if all_day:
                last = (occurrence_start.date() - timedelta(days=1)).strftime("%Y%m%d")
            else:
                last = (occurrence_start - timedelta(seconds=1)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
            parts.append(f"UNTIL={last}")
            out.append("RRULE:" + ";".join(parts))
        else:
            out.append(line)
    return out


def describe(event: dict) -> str:
    """How a series repeats, in words: "Weekly on Monday, Wednesday", "Every weekday", "Monthly on the second Tuesday",
    "" for none."""
    rule = rule_of(event)
    if rule is None:
        return ""
    every = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}.get(rule.freq, "time")
    head = {"DAILY": "Daily", "WEEKLY": "Weekly", "MONTHLY": "Monthly", "YEARLY": "Yearly"}.get(rule.freq, "Repeats")
    if rule.interval > 1:
        head = f"Every {rule.interval} {every}s"
    days = sorted({wd for o, wd in rule.byday if o == 0})
    if rule.freq in ("WEEKLY", "DAILY") and days == [0, 1, 2, 3, 4] and rule.interval == 1:
        text = "Every weekday"
    elif rule.freq == "WEEKLY" and days:
        text = f"{head} on {', '.join(DAY_NAMES[d] for d in days)}"
    elif rule.freq in ("MONTHLY", "YEARLY") and rule.byday and rule.byday[0][0]:
        o, wd = rule.byday[0]
        nth = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", -1: "last"}.get(o, f"#{o}")
        text = f"{head} on the {nth} {DAY_NAMES[wd]}"
    elif rule.freq == "MONTHLY" and rule.bymonthday:
        text = f"{head} on day {rule.bymonthday[0]}" if rule.bymonthday[0] > 0 else f"{head} on the last day"
    else:
        text = head
    if rule.count:
        text += f", {rule.count} times"
    elif rule.until:
        u = rule.until_moment(timezone.utc)
        if u:
            text += f", until {u.strftime('%b')} {u.day}, {u.year}"
    return text


def by_original(exceptions: List[dict], tz) -> Dict[str, dict]:
    return {k: e for e in exceptions if (k := original_key(e, tz))}
