// Quick add in plain words, read here at once: "Lunch with Maya Fri 1pm at Nopa", "standup every weekday 9:30",
// "Offsite Jan 5-6", "Dentist tomorrow 3-4pm". What it can't read (no day, time or repeat in it, or a vague one such as
// "next week, mornings") is null: the panel asks the app's agent instead. Pure: unit tested in Node.
import { addDays, daysInMonth, iso, weekday } from "./tz.js";

const DAYS = { sun: 0, sunday: 0, mon: 1, monday: 1, tue: 2, tues: 2, tuesday: 2, wed: 3, weds: 3, wednesday: 3,
  thu: 4, thur: 4, thurs: 4, thursday: 4, fri: 5, friday: 5, sat: 6, saturday: 6 };
const BYDAY = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];
const MONTHS = { jan: 1, january: 1, feb: 2, february: 2, mar: 3, march: 3, apr: 4, april: 4, may: 5, jun: 6,
  june: 6, jul: 7, july: 7, aug: 8, august: 8, sep: 9, sept: 9, september: 9, oct: 10, october: 10, nov: 11,
  november: 11, dec: 12, december: 12 };
const DAY_RE = "sun(?:day)?|mon(?:day)?|tue(?:s|sday)?|wed(?:s|nesday)?|thu(?:r|rs|rsday)?|fri(?:day)?|sat(?:urday)?";
const MONTH_RE = "jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?";
const VAGUE = /\b(next week|this week|sometime|some time|mornings?|afternoons?|evenings?|find a time|when .* free|asap)\b/i;

/** `text` read as an event -> {title, day, endDay, allDay, start, end (minutes of `day`; end may pass midnight),
 * location, rrule} or null. `today`: the user's civil day; `nowMin`: minutes into it; `length`: default minutes. */
export function parseQuick(text, today, nowMin = 0, length = 60) {
  let s = ` ${String(text || "").replace(/\s+/g, " ").trim()} `;
  if (!s.trim() || VAGUE.test(s)) return null;
  const cut = (re, fn) => {
    const m = s.match(re);
    if (!m) return null;
    const got = fn(m);
    if (got === false) return null;
    s = s.slice(0, m.index) + " \uE000 " + s.slice(m.index + m[0].length);
    return got;
  };
  let rrule = null, day = null, endDay = null, start = null, end = null, dur = null;

  // how it repeats
  cut(/\b(every )?(week ?days|weekdays|every weekday)\b/i, () => { rrule = "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"; });
  if (!rrule)
    cut(new RegExp(`\\bevery (other )?((?:${DAY_RE})s?(?:(?:,| and|,? &) (?:${DAY_RE})s?)*)\\b`, "i"), (m) => {
      const ds = m[2].toLowerCase().split(/,| and |&/).map((x) => x.trim().replace(/s$/, "")).filter(Boolean)
        .map((x) => DAYS[x] ?? DAYS[x + "s"]);
      if (ds.some((x) => x === undefined)) return false;
      rrule = `FREQ=WEEKLY;${m[1] ? "INTERVAL=2;" : ""}BYDAY=${ds.map((x) => BYDAY[x]).join(",")}`;
    });
  if (!rrule)
    cut(new RegExp(`\\b((?:${DAY_RE})s(?:(?:,| and|,? &) (?:${DAY_RE})s)*)\\b`, "i"), (m) => {
      const ds = m[1].toLowerCase().split(/,| and |&/).map((x) => DAYS[x.trim().replace(/s$/, "")]);
      if (ds.some((x) => x === undefined)) return false;
      rrule = `FREQ=WEEKLY;BYDAY=${ds.map((x) => BYDAY[x]).join(",")}`;
    });
  if (!rrule) cut(/\b(every day|daily)\b/i, () => { rrule = "FREQ=DAILY"; });
  if (!rrule) cut(/\b(every other week|biweekly)\b/i, () => { rrule = "FREQ=WEEKLY;INTERVAL=2"; });
  if (!rrule) cut(/\b(every week|weekly)\b/i, () => { rrule = "FREQ=WEEKLY"; });
  if (!rrule) cut(/\b(every month|monthly)\b/i, () => { rrule = "FREQ=MONTHLY"; });
  if (!rrule) cut(/\b(every year|yearly|annually)\b/i, () => { rrule = "FREQ=YEARLY"; });

  // the day
  const [ty, tm] = today.split("-").map(Number);
  const ymd = (y, m, d) => (d >= 1 && d <= daysInMonth(iso(y, m, 1)) ? iso(y, m, d) : null);
  const future = (m, d, y) => {
    if (y) return ymd(y, m, d);
    const got = ymd(ty, m, d);
    return got && got < today ? ymd(ty + 1, m, d) : got;
  };
  cut(/\b(\d{4})-(\d{2})-(\d{2})\b/, (m) => { day = ymd(+m[1], +m[2], +m[3]) || false; return day ? undefined : false; });
  if (!day)
    cut(new RegExp(`\\b(?:on )?(${MONTH_RE})\\.? (\\d{1,2})(?:st|nd|rd|th)?(?:\\s?[-–]\\s?(\\d{1,2})(?:st|nd|rd|th)?)?(?:,? (\\d{4}))?\\b`, "i"), (m) => {
      const mo = MONTHS[m[1].toLowerCase().replace(/\.$/, "")];
      day = future(mo, +m[2], m[4] ? +m[4] : 0);
      if (!day) return false;
      if (m[3]) endDay = addDays(ymd(+day.slice(0, 4), mo, +m[3]) || day, 1);
    });
  if (!day)
    cut(new RegExp(`\\b(?:on )?(\\d{1,2})(?:st|nd|rd|th)? (${MONTH_RE})\\b(?:,? (\\d{4}))?`, "i"), (m) => {
      day = future(MONTHS[m[2].toLowerCase()], +m[1], m[3] ? +m[3] : 0);
      if (!day) return false;
    });
  if (!day)
    cut(/\b(?:on )?(\d{1,2})\/(\d{1,2})(?:\/(\d{2,4}))?\b/, (m) => {
      const y = m[3] ? (m[3].length === 2 ? 2000 + +m[3] : +m[3]) : 0;
      day = future(+m[1], +m[2], y);
      if (!day) return false;
    });
  if (!day) cut(/\b(today|tonight)\b/i, (m) => { day = today; if (/tonight/i.test(m[1])) start = start ?? null; });
  if (!day) cut(/\b(tomorrow|tmrw|tmr)\b/i, () => { day = addDays(today, 1); });
  if (!day)
    cut(new RegExp(`\\b(?:on )?(next |this )?(${DAY_RE})\\b`, "i"), (m) => {
      const want = DAYS[m[2].toLowerCase()];
      let d = (want - weekday(today) + 7) % 7;
      if (m[1] && /next/i.test(m[1])) d += d === 0 ? 7 : 7;
      day = addDays(today, d);
    });
  if (!day)
    cut(/\b(?:on )?the (\d{1,2})(?:st|nd|rd|th)\b/i, (m) => {
      const d = +m[1];
      let got = ymd(ty, tm, d);
      if (!got || got < today) got = ymd(tm === 12 ? ty + 1 : ty, tm === 12 ? 1 : tm + 1, d);
      day = got || false;
      if (!day) return false;
    });
  if (!day) cut(/\bin (\d{1,2}) days?\b/i, (m) => { day = addDays(today, +m[1]); });

  // the time
  const hm = (h, mi, mer) => {
    h = +h; mi = +(mi || 0);
    if (mi > 59 || h > 24) return null;
    if (mer) {
      const pm = /^p/i.test(mer);
      if (h > 12) return null;
      h = (h % 12) + (pm ? 12 : 0);
    }
    return h * 60 + mi;
  };
  const guess = (minutes) => {
    const h = Math.floor(minutes / 60);
    return h >= 1 && h <= 6 ? minutes + 12 * 60 : minutes;    // a bare 3 is 3pm; a bare 9 is 9am
  };
  cut(/\b(?:from )?(\d{1,2})(?::(\d{2}))? ?(a\.?m\.?|p\.?m\.?|a|p)? ?(?:-|–|to|until|till) ?(\d{1,2})(?::(\d{2}))? ?(a\.?m\.?|p\.?m\.?|a|p)?(?=[\s,.]|$)/i, (m) => {
    if (!m[3] && !m[6] && !m[2] && !m[5]) {
      if (!/from|-|–/.test(m[0])) return false;
    }
    let b = hm(m[4], m[5], m[6]);
    let a = hm(m[1], m[2], m[3] || null);
    if (a === null || b === null) return false;
    if (!m[6]) b = guess(b);
    if (!m[3]) {
      if (m[6]) {
        const pm = /^p/i.test(m[6]);
        const a2 = hm(m[1], m[2], pm ? "pm" : "am");
        a = a2 !== null && a2 < b ? a2 : hm(m[1], m[2], "am");
      } else a = guess(a);
    }
    if (a === null) return false;
    start = a;
    end = b > a ? b : b + 24 * 60;
  });
  if (start === null)
    cut(/(?:\b(?:at|@) ?)?\b(\d{1,2})(?::(\d{2}))? ?(a\.?m\.?|p\.?m\.?)(?=[\s,.]|$)/i, (m) => {
      start = hm(m[1], m[2], m[3]);
      if (start === null) return false;
    });
  if (start === null) cut(/\b(?:at )?(noon|midday)\b/i, () => { start = 12 * 60; });
  if (start === null) cut(/\b(?:at )?midnight\b/i, () => { start = 0; });
  if (start === null)
    cut(/(?:\b(?:at|@) ?)?\b([01]?\d|2[0-3]):([0-5]\d)\b/, (m) => { start = guess(hm(m[1], m[2], null)); });
  if (start === null)
    cut(/\b(?:at|@) ?(\d{1,2})\b(?!\s*(?:min|h|hour|day|week|people|guests))/i, (m) => {
      const v = hm(m[1], 0, null);
      if (v === null || +m[1] > 12) return false;
      start = guess(v);
    });

  // how long
  cut(/\bfor (an?|half an|\d+(?:\.\d+)?) ?(hours?|hrs?|h|minutes?|mins?|m)\b/i, (m) => {
    const n = /^half/i.test(m[1]) ? 0.5 : /^an?$/i.test(m[1]) ? 1 : parseFloat(m[1]);
    dur = Math.round(/^h/i.test(m[2]) ? n * 60 : n);
    if (/^half/i.test(m[1])) dur = 30;
  });

  if (day === null && start === null && rrule === null) return null;

  // where: "at <place>" in what's left
  let location = "";
  s = s.replace(/\s(?:at|@)\s+([^\uE000]+?)(?=\s\uE000|\s+with\s|$)/i, (all, place) => {
    if (/^\d/.test(place.trim())) return all;
    location = place.trim().replace(/[,.;]+$/, "");
    return " \uE000 ";
  });
  let title = s.replace(/\uE000/g, " ").replace(/\s+/g, " ").trim()
    .replace(/^(on|at|from|for)\s+/i, "").replace(/\s+(on|at|from|for|,)$/i, "").replace(/[,;]+$/, "").trim();
  title = title.replace(/\s+,/g, ",");

  if (day === null) {
    if (rrule && /BYDAY=/.test(rrule)) {
      const want = rrule.match(/BYDAY=([A-Z,]+)/)[1].split(",").map((x) => BYDAY.indexOf(x));
      let d = 0;
      while (d < 7 && !want.includes(weekday(addDays(today, d)))) d++;
      day = addDays(today, d);
      if (d === 0 && start !== null && start < nowMin && want.length === 1) day = addDays(today, 7);
    } else day = today;
  }
  const allDay = start === null;
  if (!allDay && end === null) end = start + (dur || length);
  if (!allDay && dur && end !== null && end - start !== dur && !/[-–]|to|until/.test(text)) end = start + dur;
  return {
    title, day, allDay, location, rrule,
    endDay: allDay ? (endDay || addDays(day, 1)) : addDays(day, Math.floor(end / 1440)),
    start: allDay ? null : start, end: allDay ? null : end,
  };
}
