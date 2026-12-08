// Times in the user's time zone (the account's, which the backend says: S.tz), whatever zone the browser is in.
// A calendar day is a civil date "YYYY-MM-DD"; a moment is epoch milliseconds. Pure functions: unit tested in Node.

const FMT = new Map();
function fmt(tz) {
  let f = FMT.get(tz);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", {
      timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
    FMT.set(tz, f);
  }
  return f;
}

const PARTS = new Map();
/** A moment's wall-clock parts in `tz`: {y, m (1-12), d, h, mi, s}. */
export function parts(ms, tz) {
  const key = `${tz}|${Math.floor(ms / 1000)}`;
  const hit = PARTS.get(key);
  if (hit) return hit;
  const p = {};
  for (const x of fmt(tz).formatToParts(new Date(ms))) if (x.type !== "literal") p[x.type] = Number(x.value);
  const out = { y: p.year, m: p.month, d: p.day, h: p.hour === 24 ? 0 : p.hour, mi: p.minute, s: p.second };
  if (PARTS.size > 20000) PARTS.clear();
  PARTS.set(key, out);
  return out;
}

/** How far `tz` is ahead of UTC at moment `ms`, in milliseconds. */
export function offset(ms, tz) {
  const p = parts(ms, tz);
  return Date.UTC(p.y, p.m - 1, p.d, p.h, p.mi, p.s) - Math.floor(ms / 1000) * 1000;
}

/** The moment of `minutes` after midnight of `day` in `tz` (a time skipped by a clock change: just after it). */
export function zoned(day, minutes, tz) {
  const [y, m, d] = day.split("-").map(Number);
  const wall = Date.UTC(y, m - 1, d, 0, minutes);
  let t = wall - offset(wall, tz);
  const o2 = offset(t, tz);
  if (wall - o2 !== t) t = wall - o2;
  return t;
}

/** The civil day a moment falls on in `tz`. */
export function dayOf(ms, tz) {
  const p = parts(ms, tz);
  return iso(p.y, p.m, p.d);
}

/** Minutes after midnight in `tz`. */
export function minutesOf(ms, tz) {
  const p = parts(ms, tz);
  return p.h * 60 + p.mi;
}

export function iso(y, m, d) {
  return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function utc(day) {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

export function addDays(day, n) {
  const t = utc(day);
  t.setUTCDate(t.getUTCDate() + n);
  return iso(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate());
}

export function addMonths(day, n) {
  const [y, m, d] = day.split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1 + n, 1));
  const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  return iso(first.getUTCFullYear(), first.getUTCMonth() + 1, Math.min(d, last));
}

/** 0 = Sunday ... 6 = Saturday. */
export function weekday(day) {
  return utc(day).getUTCDay();
}

export function daysBetween(a, b) {
  return Math.round((utc(b) - utc(a)) / 86400000);
}

export function startOfWeek(day, weekStart) {
  return addDays(day, -((weekday(day) - weekStart + 7) % 7));
}

export function startOfMonth(day) {
  return day.slice(0, 8) + "01";
}

export function daysInMonth(day) {
  const [y, m] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m, 0)).getUTCDate();
}

/** The weeks a month view shows: from the week of the 1st to the week of the last day -> [first day, days]. */
export function monthGrid(day, weekStart) {
  const first = startOfWeek(startOfMonth(day), weekStart);
  const last = addDays(startOfMonth(day), daysInMonth(day) - 1);
  const end = addDays(startOfWeek(last, weekStart), 7);
  return [first, daysBetween(first, end)];
}

const LABEL = new Map();
/** A civil day in words, by Intl options (`opts`), in English as the panel is. */
export function dayLabel(day, opts) {
  const key = JSON.stringify(opts);
  let f = LABEL.get(key);
  if (!f) {
    f = new Intl.DateTimeFormat("en-US", { ...opts, timeZone: "UTC" });
    LABEL.set(key, f);
  }
  return f.format(utc(day));
}

/** "9am", "9:30am", "2pm" (Google's short form); `full`: "9:00 AM". */
export function timeLabel(minutes, full = false) {
  const h = Math.floor(minutes / 60) % 24, mi = minutes % 60;
  const h12 = h % 12 || 12;
  if (full) return `${h12}:${String(mi).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
  return `${h12}${mi ? `:${String(mi).padStart(2, "0")}` : ""}${h < 12 ? "am" : "pm"}`;
}

/** "10 – 11am", "10:30am – 12:15pm": a span the way Google writes it on an event. */
export function spanLabel(a, b) {
  const am = (x) => Math.floor(x / 60) % 24 < 12;
  if (am(a) === am(b) || b === 24 * 60) {
    const s = timeLabel(a).replace(/[ap]m$/, "");
    return `${s} – ${timeLabel(b === 24 * 60 ? 0 : b)}`;
  }
  return `${timeLabel(a)} – ${timeLabel(b)}`;
}

/** The zone's short name at a moment ("PST", "GMT+1"). */
export function zoneAbbr(ms, tz) {
  try {
    const p = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "short" }).formatToParts(new Date(ms));
    return (p.find((x) => x.type === "timeZoneName") || {}).value || tz;
  } catch {
    return tz;
  }
}

/** "GMT-08", the offset as Google labels its gutter. */
export function gmtLabel(ms, tz) {
  const o = Math.round(offset(ms, tz) / 60000);
  const sign = o < 0 ? "-" : "+";
  const h = Math.floor(Math.abs(o) / 60), mi = Math.abs(o) % 60;
  return `GMT${sign}${String(h).padStart(2, "0")}${mi ? `:${String(mi).padStart(2, "0")}` : ""}`;
}
