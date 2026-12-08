// Repeat choices in the editor, as Google offers them for an event's day, and an RRULE read back into words. Pure.
import { daysInMonth, dayLabel, weekday } from "./tz.js";

const BYDAY = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];
const NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const NTH = ["first", "second", "third", "fourth", "fifth"];

/** The preset choices for an event starting on `day` -> [{key, label, rule}] (rule "" for none). */
export function presets(day) {
  const wd = weekday(day);
  const d = Number(day.slice(8, 10));
  const n = Math.ceil(d / 7);
  const last = d + 7 > daysInMonth(day);
  const out = [
    { key: "none", label: "Does not repeat", rule: "" },
    { key: "daily", label: "Daily", rule: "FREQ=DAILY" },
    { key: "weekly", label: `Weekly on ${NAMES[wd]}`, rule: `FREQ=WEEKLY;BYDAY=${BYDAY[wd]}` },
  ];
  if (n <= 4) out.push({ key: "monthly", label: `Monthly on the ${NTH[n - 1]} ${NAMES[wd]}`, rule: `FREQ=MONTHLY;BYDAY=${n}${BYDAY[wd]}` });
  if (last) out.push({ key: "monthly-last", label: `Monthly on the last ${NAMES[wd]}`, rule: `FREQ=MONTHLY;BYDAY=-1${BYDAY[wd]}` });
  out.push({ key: "yearly", label: `Annually on ${dayLabel(day, { month: "long", day: "numeric" })}`, rule: "FREQ=YEARLY" });
  out.push({ key: "weekdays", label: "Every weekday (Monday to Friday)", rule: "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR" });
  return out;
}

/** An RRULE's parts: {freq, interval, byday: [0..6], count, until (YYYY-MM-DD), rest}. */
export function parseRule(rule) {
  const p = {};
  for (const kv of String(rule || "").replace(/^RRULE:/i, "").split(";")) {
    const [k, v] = kv.split("=");
    if (k && v !== undefined) p[k.toUpperCase()] = v;
  }
  const byday = (p.BYDAY || "").split(",").filter(Boolean);
  return {
    freq: (p.FREQ || "WEEKLY").toUpperCase(),
    interval: Math.max(1, Number(p.INTERVAL || 1)),
    byday: byday.filter((x) => /^[A-Z]{2}$/.test(x)).map((x) => BYDAY.indexOf(x)).filter((x) => x >= 0),
    ordinal: byday.find((x) => /^[+-]?\d/.test(x)) || "",
    count: p.COUNT ? Number(p.COUNT) : 0,
    until: p.UNTIL ? `${p.UNTIL.slice(0, 4)}-${p.UNTIL.slice(4, 6)}-${p.UNTIL.slice(6, 8)}` : "",
    monthday: p.BYMONTHDAY || "",
  };
}

/** A custom rule from the editor's custom form. */
export function buildRule({ freq, interval, byday, ends, until, count }) {
  const parts = [`FREQ=${freq}`];
  if (interval > 1) parts.push(`INTERVAL=${interval}`);
  if (freq === "WEEKLY" && byday && byday.length) parts.push(`BYDAY=${[...byday].sort((a, b) => a - b).map((x) => BYDAY[x]).join(",")}`);
  if (ends === "on" && until) parts.push(`UNTIL=${until.replace(/-/g, "")}T235959Z`);
  if (ends === "after" && count > 0) parts.push(`COUNT=${count}`);
  return parts.join(";");
}

/** An RRULE in words: "Every 2 weeks on Monday, Wednesday, until Mar 3, 2027". */
export function describe(rule) {
  if (!rule) return "Does not repeat";
  const r = parseRule(rule);
  const unit = { DAILY: "day", WEEKLY: "week", MONTHLY: "month", YEARLY: "year" }[r.freq] || "time";
  let head = r.interval > 1 ? `Every ${r.interval} ${unit}s` : { DAILY: "Daily", WEEKLY: "Weekly", MONTHLY: "Monthly", YEARLY: "Annually" }[r.freq] || "Repeats";
  if (r.freq === "WEEKLY" && r.byday.join() === "1,2,3,4,5" && r.interval === 1) head = "Every weekday";
  else if (r.freq === "WEEKLY" && r.byday.length) head += ` on ${r.byday.map((d) => NAMES[d]).join(", ")}`;
  else if (r.ordinal) {
    const m = r.ordinal.match(/^([+-]?\d)([A-Z]{2})$/);
    if (m) head += ` on the ${Number(m[1]) === -1 ? "last" : NTH[Number(m[1]) - 1] || m[1]} ${NAMES[BYDAY.indexOf(m[2])]}`;
  }
  if (r.count) head += `, ${r.count} times`;
  else if (r.until) head += `, until ${dayLabel(r.until, { month: "short", day: "numeric", year: "numeric" })}`;
  return head;
}

/** Which preset (key) a rule is, for the event's day; "custom" if none, "none" for no rule. */
export function presetOf(rule, day) {
  if (!rule) return "none";
  const clean = String(rule).replace(/^RRULE:/i, "");
  const got = presets(day).find((p) => p.rule && p.rule === clean);
  return got ? got.key : "custom";
}
