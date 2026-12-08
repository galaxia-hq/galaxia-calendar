// The full editor: title, time, all day, time zone, repeat (presets and a custom rule), guests (with autocomplete from
// past events) and their permissions, place, video, description, calendar, colour, reminders, busy/free, visibility --
// and its "Find a time" tab: the guests' free/busy side by side, with open times suggested.
import { A, S, $, at, calendarOf, el, failed, get, hue, icon, initials, mark, multi, post, today, toast } from "./state.js";
import { addDays, dayLabel, dayOf, daysBetween, minutesOf, spanLabel, timeLabel, zoned } from "./tz.js";
import { buildRule, describe, parseRule, presetOf, presets } from "./rrule.js";
import { askScope } from "./pop.js";

export const COLORS = [["", "Calendar color"], ["11", "Tomato", "#d50000"], ["4", "Flamingo", "#e67c73"], ["6", "Tangerine", "#f4511e"],
  ["5", "Banana", "#f6bf26"], ["2", "Sage", "#33b679"], ["10", "Basil", "#0b8043"], ["7", "Peacock", "#039be5"],
  ["9", "Blueberry", "#3f51b5"], ["1", "Lavender", "#7986cb"], ["3", "Grape", "#8e24aa"], ["8", "Graphite", "#616161"]];

let E = null;               // the event being edited
const hhmm = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const minutes = (v) => { const [h, m] = String(v || "0:0").split(":").map(Number); return h * 60 + (m || 0); };

function fromOcc(o, copy) {
  const allDay = o.all_day;
  return {
    mode: copy ? "new" : "edit", occ: copy ? null : o, proposal: "", changed: false,
    title: o.title, allDay, tzid: o.tzid || S.tz,
    day0: allDay ? o.day0 : dayOf(o.start, S.tz), startMin: allDay ? 9 * 60 : minutesOf(o.start, S.tz),
    day1: allDay ? addDays(o.day1, -1) : dayOf(o.end, S.tz), endMin: allDay ? 10 * 60 : minutesOf(o.end, S.tz),
    rrule: ((o.recurrence || []).find((r) => /^RRULE:/i.test(r)) || "").replace(/^RRULE:/i, ""),
    location: o.location || "", description: o.description || "", video: !!o.video, videoInfo: copy ? null : o.video,
    attendees: o.attendees.filter((a) => !a.resource).map((a) => ({ ...a })),
    guestsCanModify: o.guestsCanModify, guestsCanInviteOthers: o.guestsCanInviteOthers, guestsCanSeeOtherGuests: o.guestsCanSeeOtherGuests,
    cal: o.writable ? o.cal : A.defaultCalendar(), colorId: o.colorId || "",
    reminders: JSON.parse(JSON.stringify(o.reminders || { useDefault: true })),
    transparency: o.transparency || "opaque", visibility: o.visibility || "default", tab: "details",
  };
}

function fresh(f) {
  const len = S.settings.default_length || 30;
  const t = today();
  const next = Math.ceil((minutesOf(Date.now() + S.skew, S.tz) + 1) / 30) * 30;
  const day = f.day || S.date || t;
  const start = f.allDay ? 9 * 60 : f.start ?? (day === t ? Math.min(next, 23 * 60) : 9 * 60);
  const end = f.allDay ? 10 * 60 : f.end ?? start + len;
  return {
    mode: "new", occ: null, proposal: f.proposal || "", changed: false, title: f.title || "", allDay: !!f.allDay, tzid: S.tz,
    day0: day, startMin: start, day1: f.allDay ? addDays(f.endDay || addDays(day, 1), -1) : addDays(day, Math.floor(end / 1440)),
    endMin: end % 1440, rrule: f.rrule || "", location: f.location || "", description: f.description || "", video: !!f.video,
    videoInfo: null, attendees: (f.attendees || []).map((a) => ({ email: a.email || a, name: a.name || "", status: "needsAction" })),
    guestsCanModify: false, guestsCanInviteOthers: true, guestsCanSeeOtherGuests: true, cal: f.cal || A.defaultCalendar(),
    colorId: "", reminders: { useDefault: true }, transparency: "opaque", visibility: "default", tab: f.tab || "details",
  };
}

/** The editor on an agent's suggestion: a new event as it proposes it, or the event it changes (`base`, as it is now)
 * with each change on it -- guests added and taken off (the rest kept, with their answers), text added under the
 * description, reminders, colour, busy/free, visibility, what guests may do, its calendar. */
function fromProposal(p, base) {
  const f = p.fields || {};
  base = p.action === "change" ? base || S.events.find((o) => o.id === p.target) || null : null;
  const e = base ? fromOcc(base, false) : fresh({});
  if (f.title !== undefined) e.title = f.title;
  if (f.start !== undefined) {
    e.allDay = !!f.all_day;
    if (e.allDay) {
      e.day0 = String(f.start).slice(0, 10);
      e.day1 = f.end ? addDays(String(f.end).slice(0, 10), -1) : e.day0;
    } else {
      e.day0 = dayOf(f.start, S.tz); e.startMin = minutesOf(f.start, S.tz);
      e.day1 = dayOf(f.end, S.tz); e.endMin = minutesOf(f.end, S.tz);
    }
  }
  if (f.location !== undefined) e.location = f.location;
  if (f.description !== undefined) e.description = f.description;
  if (f.description_add) e.description = e.description.trim() ? `${e.description.replace(/\s+$/, "")}\n\n${f.description_add}` : f.description_add;
  const was = new Map(e.attendees.map((a) => [a.email.toLowerCase(), a]));
  if (f.attendees) e.attendees = f.attendees.map((a) => was.get(a.email.toLowerCase()) || { email: a.email, name: "", status: "needsAction" });
  if (f.remove_attendees) e.attendees = e.attendees.filter((a) => !f.remove_attendees.some((r) => r.email.toLowerCase() === a.email.toLowerCase()));
  for (const a of f.add_attendees || [])
    if (!e.attendees.some((x) => x.email.toLowerCase() === a.email.toLowerCase())) e.attendees.push({ email: a.email, name: a.name || "", status: "needsAction" });
  if (f.video !== undefined) e.video = !!f.video;
  if (f.recurrence && f.recurrence.length) e.rrule = String(f.recurrence[0]).replace(/^RRULE:/i, "");
  if (f.reminders) e.reminders = JSON.parse(JSON.stringify(f.reminders));
  if (f.colorId !== undefined) e.colorId = f.colorId || "";
  if (f.transparency) e.transparency = f.transparency;
  if (f.visibility) e.visibility = f.visibility;
  for (const k of ["guestsCanModify", "guestsCanInviteOthers", "guestsCanSeeOtherGuests"]) if (f[k] !== undefined) e[k] = !!f[k];
  if (f.to_cal && base) e.cal = f.to_cal;
  if (p.cal && !base) e.cal = p.cal;
  e.proposal = p.id;
  e.scope = p.scope || "this";
  e.why = p.why;
  e.by = p.by;
  return e;
}

export function openEditor(opts = {}) {
  A.closePop();
  A.closeBubble();
  if (opts.occ) E = fromOcc(opts.occ, false);
  else if (opts.copy) E = fromOcc(opts.copy, true);
  else if (opts.proposal) E = fromProposal(opts.proposal, opts.base);
  else E = fresh(opts.fresh || {});
  E.start = JSON.stringify(payload());
  const box = $("editor");
  box.hidden = false;
  draw();
  setTimeout(() => box.querySelector("#e-title")?.focus(), 0);
}

export function closeEditor() {
  const box = $("editor");
  if (box.hidden) return false;
  box.hidden = true;
  box.replaceChildren();
  E = null;
  return true;
}

function draw() {
  const box = $("editor");
  const head = el("div", { class: "e-bar" },
    el("button", { type: "button", class: "icon-btn", "aria-label": "Close without saving", onclick: closeEditor }, icon("x")),
    el("input", { id: "e-title", class: "e-title", type: "text", placeholder: "Add title", "aria-label": "Title", value: E.title,
      oninput: (e) => { E.title = e.target.value; } }),
    el("button", { type: "button", class: "btn primary", id: "e-save", onclick: save }, "Save"));
  const when = drawWhen();
  const tabs = el("div", { class: "tabs", role: "tablist" },
    ...[["details", "Event details"], ["find", "Find a time"]].map(([k, t]) => el("button", {
      type: "button", role: "tab", "aria-selected": String(E.tab === k), onclick: () => { E.tab = k; draw(); } }, t)));
  const main = E.tab === "find" ? drawFind() : drawDetails();
  const why = E.proposal ? el("div", { class: "e-why" }, mark(16), `Suggested by ${E.by || "an agent"}`, E.why ? `: ${E.why}` : "") : null;
  box.replaceChildren(el("div", { class: "e-in" }, head, why, when, tabs,
    el("div", { class: "e-cols" }, main, E.tab === "details" ? drawGuests() : null)));
  box.onkeydown = (e) => {
    if (e.key === "Escape" && !e.defaultPrevented) {
      const list = box.querySelector(".ac-list:not([hidden])");
      if (list) { list.hidden = true; e.preventDefault(); return; }
      e.preventDefault(); e.stopPropagation(); closeEditor();
    }
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); save(); }
  };
}

function drawWhen() {
  const set = (k) => (e) => { E[k] = e.target.value; fix(k); draw(); };
  const fix = (k) => {
    if (k === "day0" && E.day1 < E.day0) E.day1 = E.day0;
    if (!E.allDay && E.day0 === E.day1 && E.endMin <= E.startMin && (k === "startMin")) E.endMin = Math.min(E.startMin + (S.settings.default_length || 30), 24 * 60 - 1);
  };
  const date = (k, label) => el("input", { type: "date", class: "e-date", value: E[k], "aria-label": label, onchange: set(k) });
  const time = (k, label) => el("input", { type: "time", class: "e-time", step: "900", value: hhmm(E[k]), "aria-label": label,
    onchange: (e) => { E[k] = minutes(e.target.value); fix(k); draw(); } });
  const tzs = (() => { try { return Intl.supportedValuesOf("timeZone"); } catch { return [S.tz]; } })();
  const rp = presets(E.day0);
  const key = presetOf(E.rrule, E.day0);
  const repeat = el("select", { class: "e-repeat", "aria-label": "Repeat", onchange: (e) => {
    const v = e.target.value;
    if (v === "custom") { E.custom = true; E.rrule = E.rrule || `FREQ=WEEKLY;BYDAY=${["SU", "MO", "TU", "WE", "TH", "FR", "SA"][new Date(`${E.day0}T00:00:00Z`).getUTCDay()]}`; }
    else { E.custom = false; E.rrule = (rp.find((p) => p.key === v) || {}).rule || ""; }
    draw();
  } }, ...rp.map((p) => el("option", { value: p.key, selected: key === p.key }, p.label)),
  el("option", { value: "custom", selected: key === "custom" }, key === "custom" ? `Custom: ${describe(E.rrule)}` : "Custom…"));
  const row1 = E.allDay
    ? el("div", { class: "e-when" }, date("day0", "Start date"), el("span", {}, "to"), date("day1", "End date"))
    : el("div", { class: "e-when" }, date("day0", "Start date"), time("startMin", "Start time"), el("span", {}, "to"),
      time("endMin", "End time"), E.day1 !== E.day0 || E.endMin <= E.startMin ? date("day1", "End date") : null);
  const row2 = el("div", { class: "e-when e-opts" },
    el("label", { class: "check" }, el("input", { type: "checkbox", checked: E.allDay, onchange: (e) => { E.allDay = e.target.checked; if (!E.allDay && E.day1 > E.day0) E.day1 = E.day0; draw(); } }), "All day"),
    E.allDay ? null : el("select", { class: "e-tz", "aria-label": "Time zone", onchange: (e) => { E.tzid = e.target.value; } },
      ...[...new Set([E.tzid, S.tz, ...tzs])].map((z) => el("option", { value: z, selected: z === E.tzid }, z.replace(/_/g, " ")))),
    repeat);
  return el("div", { class: "e-whenbox" }, row1, row2, E.custom || key === "custom" ? drawCustom() : null);
}

function drawCustom() {
  const r = parseRule(E.rrule);
  const st = { freq: r.freq, interval: r.interval, byday: r.byday, ends: r.count ? "after" : r.until ? "on" : "never",
    until: r.until || addDays(E.day0, 90), count: r.count || 10 };
  const startDay = new Date(`${E.day0}T00:00:00Z`).getUTCDay();
  const upd = () => {
    if (st.freq === "WEEKLY" && !st.byday.length) st.byday = [startDay];     // (weekly again: on the event's day)
    E.rrule = buildRule(st);
    draw();
  };
  const names = ["S", "M", "T", "W", "T", "F", "S"];
  const full = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
  return el("div", { class: "e-custom", role: "group", "aria-label": "Custom repeat" },
    el("div", { class: "row" }, "Repeat every",
      el("input", { type: "number", min: "1", max: "99", value: st.interval, class: "num", "aria-label": "Interval", onchange: (e) => { st.interval = Math.max(1, +e.target.value || 1); upd(); } }),
      el("select", { "aria-label": "Unit", onchange: (e) => { st.freq = e.target.value; upd(); } },
        ...[["DAILY", "day"], ["WEEKLY", "week"], ["MONTHLY", "month"], ["YEARLY", "year"]].map(([v, t]) =>
          el("option", { value: v, selected: st.freq === v }, st.interval > 1 ? `${t}s` : t)))),
    st.freq === "WEEKLY" ? el("div", { class: "row days" }, "Repeat on", ...names.map((n, i) => el("button", {
      type: "button", class: "dayb", "aria-pressed": String(st.byday.includes(i)), "aria-label": full[i],
      onclick: () => { st.byday = st.byday.includes(i) ? st.byday.filter((x) => x !== i) : [...st.byday, i]; if (!st.byday.length) st.byday = [i]; upd(); } }, n))) : null,
    el("div", { class: "row" }, "Ends",
      el("select", { "aria-label": "Ends", onchange: (e) => { st.ends = e.target.value; upd(); } },
        el("option", { value: "never", selected: st.ends === "never" }, "Never"),
        el("option", { value: "on", selected: st.ends === "on" }, "On"),
        el("option", { value: "after", selected: st.ends === "after" }, "After")),
      st.ends === "on" ? el("input", { type: "date", value: st.until, "aria-label": "Ends on", onchange: (e) => { st.until = e.target.value; upd(); } }) : null,
      st.ends === "after" ? el("span", { class: "row" }, el("input", { type: "number", min: "1", value: st.count, class: "num", "aria-label": "Occurrences", onchange: (e) => { st.count = Math.max(1, +e.target.value || 1); upd(); } }), "occurrences") : null),
    el("div", { class: "p-sub" }, describe(E.rrule)));
}

/** The Calendar picker: every account's calendars, grouped by account -- an event already made, only its own
 * account's (an event moves only within one account). */
function calendarPicker() {
  const own = E.occ ? E.occ.account : "";
  const cals = S.calendars.filter((c) => c.writable && (!own || c.account === own));
  const label = (c) => (multi() ? `${c.name} · ${(S.accounts.find((a) => a.email === c.account) || {}).said || c.account}` : c.name);
  const opt = (c) => el("option", { value: c.id, selected: c.id === E.cal }, label(c));   // (the account said: closed, only the option shows)
  const groups = S.accounts.filter((a) => cals.some((c) => c.account === a.email));
  return el("select", { "aria-label": "Calendar", class: "e-cal", onchange: (e) => { E.cal = e.target.value; draw(); } },
    ...(multi() ? groups.map((a) => el("optgroup", { label: a.label ? `${a.label} · ${a.email}` : a.email },
      ...cals.filter((c) => c.account === a.email).map(opt))) : cals.map(opt)));
}

function drawDetails() {
  const cal = calendarOf(E.cal);
  const rems = E.reminders.useDefault ? ((cal || {}).reminders || []).map((m) => ({ minutes: m })) : (E.reminders.overrides || []);
  const setRems = (list) => { E.reminders = { useDefault: false, overrides: list.map((m) => ({ method: "popup", minutes: m.minutes })) }; draw(); };
  const remRow = (r, i) => {
    const unit = r.minutes % 10080 === 0 && r.minutes ? 10080 : r.minutes % 1440 === 0 && r.minutes ? 1440 : r.minutes % 60 === 0 && r.minutes ? 60 : 1;
    const n = r.minutes / unit;
    const change = (nn, uu) => { const list = rems.map((x) => ({ ...x })); list[i] = { minutes: nn * uu }; setRems(list); };
    return el("div", { class: "row rem" },
      el("input", { type: "number", min: "0", class: "num", value: n, "aria-label": "Notify before", onchange: (e) => change(Math.max(0, +e.target.value || 0), unit) }),
      el("select", { "aria-label": "Unit", onchange: (e) => change(n, +e.target.value) },
        ...[[1, "minutes"], [60, "hours"], [1440, "days"], [10080, "weeks"]].map(([u, t]) => el("option", { value: u, selected: u === unit }, t))),
      el("span", { class: "p-sub" }, "before"),
      el("button", { type: "button", class: "icon-btn", "aria-label": "Remove notification", onclick: () => setRems(rems.filter((_, j) => j !== i)) }, icon("x")));
  };
  return el("div", { class: "e-details" },
    field("pin", el("input", { type: "text", placeholder: "Add location", "aria-label": "Location", value: E.location, oninput: (e) => { E.location = e.target.value; } })),
    field("video", E.videoInfo && E.video
      ? el("div", { class: "row" }, el("a", { class: "btn primary", href: E.videoInfo.url, target: "_blank", rel: "noopener noreferrer" }, `Join with ${E.videoInfo.label}`),
        el("button", { type: "button", class: "icon-btn", "aria-label": "Remove video conferencing", onclick: () => { E.video = false; draw(); } }, icon("x")))
      : E.video ? el("div", { class: "row" }, el("span", {}, "A Google Meet link is added when you save"),
        el("button", { type: "button", class: "icon-btn", "aria-label": "Don't add video conferencing", onclick: () => { E.video = false; draw(); } }, icon("x")))
        : el("button", { type: "button", class: "btn", onclick: () => { E.video = true; draw(); } }, "Add Google Meet video conferencing")),
    field("bell", el("div", { class: "rems" }, ...rems.map(remRow),
      rems.length < 5 ? el("button", { type: "button", class: "link-btn", onclick: () => setRems([...rems, { minutes: S.settings.default_reminder || 10 }]) }, "Add notification") : null)),
    field("cal", el("div", { class: "row wrap" }, calendarPicker(),
      el("select", { "aria-label": "Event color", class: "e-color", style: `--c:${(COLORS.find((x) => x[0] === E.colorId) || [])[2] || (cal || {}).color || "#039be5"}`,
        onchange: (e) => { E.colorId = e.target.value; draw(); } },
      ...COLORS.map(([v, t]) => el("option", { value: v, selected: v === E.colorId }, t))))),
    field("busy", el("div", { class: "row wrap" },
      el("select", { "aria-label": "Show as", onchange: (e) => { E.transparency = e.target.value; } },
        el("option", { value: "opaque", selected: E.transparency !== "transparent" }, "Busy"),
        el("option", { value: "transparent", selected: E.transparency === "transparent" }, "Free")),
      el("select", { "aria-label": "Visibility", onchange: (e) => { E.visibility = e.target.value; } },
        ...[["default", "Default visibility"], ["public", "Public"], ["private", "Private"]].map(([v, t]) => el("option", { value: v, selected: E.visibility === v }, t))))),
    field("text", el("textarea", { rows: "6", placeholder: "Add description", "aria-label": "Description", value: E.description,
      oninput: (e) => { E.description = e.target.value; } })));
}

function field(iconName, ...kids) {
  return el("div", { class: "e-field" }, el("span", { class: "p-ic" }, icon(iconName)), el("div", { class: "e-val" }, ...kids));
}

function drawGuests() {
  const list = el("div", { class: "ac-list", role: "listbox", hidden: true });
  const input = el("input", { type: "text", placeholder: "Add guests", "aria-label": "Add guests", autocomplete: "off",
    role: "combobox", "aria-expanded": "false", "aria-autocomplete": "list" });
  let found = [], at_ = -1, timer = 0;
  const add = (email, name = "") => {
    email = String(email).trim().replace(/[<>,;]/g, "");
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { toast(`${email || "That"} isn't an email address`); return; }
    if (!E.attendees.some((a) => a.email.toLowerCase() === email.toLowerCase())) E.attendees.push({ email, name, status: "needsAction" });
    draw();
    setTimeout(() => $("editor").querySelector(".e-guests input")?.focus(), 0);
  };
  const show = () => {
    list.replaceChildren(...found.map((p, i) => el("div", { role: "option", class: "ac-item", "aria-selected": String(i === at_),
      onmousedown: (e) => { e.preventDefault(); add(p.email, p.name); } },
    el("span", { class: "face sm", style: `--h:${hue(p.email)}` }, initials(p.name || p.email)),
    el("span", {}, p.name || p.email, p.name ? el("span", { class: "p-sub" }, ` ${p.email}`) : null))));
    list.hidden = !found.length;
    input.setAttribute("aria-expanded", String(!list.hidden));
  };
  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = input.value.trim();
      if (!q) { found = []; show(); return; }
      try { found = (await get("people", { q })).people.filter((p) => !E.attendees.some((a) => a.email === p.email)); } catch { found = []; }
      at_ = found.length ? 0 : -1;
      show();
    }, 120);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" && found.length) { e.preventDefault(); at_ = (at_ + 1) % found.length; show(); }
    else if (e.key === "ArrowUp" && found.length) { e.preventDefault(); at_ = (at_ - 1 + found.length) % found.length; show(); }
    else if (e.key === "Enter" || e.key === "," || e.key === "Tab") {
      if (!input.value.trim()) return;
      e.preventDefault();
      if (at_ >= 0 && found[at_] && !list.hidden) add(found[at_].email, found[at_].name);
      else add(input.value);
    }
  });
  input.addEventListener("blur", () => setTimeout(() => { list.hidden = true; }, 150));
  const others = E.attendees.filter((a) => !a.self || E.attendees.length > 1);
  const status = { accepted: "Yes", declined: "No", tentative: "Maybe", needsAction: "Awaiting" };
  return el("div", { class: "e-guests" },
    el("h3", {}, "Guests"),
    el("div", { class: "ac" }, input, list),
    others.length ? el("ul", { class: "p-guests" }, ...others.map((a) => el("li", {},
      el("span", { class: "face", style: `--h:${hue(a.email)}` }, initials(a.name || a.email)),
      el("span", { class: "g-name" }, a.name || a.email, a.self ? " (you)" : "", a.organizer ? el("span", { class: "g-role" }, "Organizer") : null,
        el("span", { class: "p-sub" }, ` ${status[a.status] || ""}`)),
      a.self ? null : el("button", { type: "button", class: "icon-btn", "aria-label": `Remove ${a.name || a.email}`, onclick: () => { E.attendees = E.attendees.filter((x) => x !== a); draw(); } }, icon("x"))))) : null,
    el("div", { class: "perms" }, el("div", { class: "p-strong" }, "Guest permissions"),
      ...[["guestsCanModify", "Modify event"], ["guestsCanInviteOthers", "Invite others"], ["guestsCanSeeOtherGuests", "See guest list"]].map(([k, t]) =>
        el("label", { class: "check" }, el("input", { type: "checkbox", checked: !!E[k], onchange: (e) => { E[k] = e.target.checked; } }), t))));
}

// -- find a time: each person's busy times on a day, side by side, and suggested open times

function drawFind() {
  const box = el("div", { class: "find" });
  const people = [{ email: "me", name: "You" }, ...E.attendees.filter((a) => !a.self).map((a) => ({ email: a.email, name: a.name || a.email }))];
  const day = E.findDay || E.day0;
  const len = E.allDay ? 30 : Math.max(15, (daysBetween(E.day0, E.day1) * 1440 + E.endMin - E.startMin) || 30);
  const h0 = 7, h1 = 20, ppm = 36 / 60;
  const head = el("div", { class: "row find-nav" },
    el("button", { type: "button", class: "icon-btn", "aria-label": "Previous day", onclick: () => { E.findDay = addDays(day, -1); draw(); } }, icon("left")),
    el("button", { type: "button", class: "icon-btn", "aria-label": "Next day", onclick: () => { E.findDay = addDays(day, 1); draw(); } }, icon("right")),
    el("b", {}, dayLabel(day, { weekday: "long", month: "long", day: "numeric" })),
    el("span", { class: "p-sub" }, people.length > 1 ? `${people.length - 1} guest${people.length > 2 ? "s" : ""}` : "Add guests to compare their times"));
  const grid = el("div", { class: "fb", style: `--p:${people.length};height:${(h1 - h0) * 36 + 30}px` },
    el("div", { class: "fb-hours" }, ...Array.from({ length: h1 - h0 }, (_, i) => el("div", { class: "g-hour", style: `top:${i * 36 + 30}px` }, timeLabel((h0 + i) * 60)))),
    ...people.map((p, i) => el("div", { class: "fb-col", "data-who": p.email, style: `left:calc(52px + ${i} * (100% - 52px) / var(--p))` },
      el("div", { class: "fb-name", title: p.email }, el("span", { class: "face sm", style: `--h:${hue(p.email)}` }, initials(p.name)), p.name.split(" ")[0]))));
  const pick = el("div", { class: "fb-pick", style: `top:${(E.startMin - h0 * 60) * ppm + 30}px;height:${len * ppm}px` });
  if (day === E.day0 && !E.allDay) grid.append(pick);
  grid.addEventListener("click", (e) => {
    const r = grid.getBoundingClientRect();
    const m = Math.round(((e.clientY - r.top - 30) / ppm + h0 * 60) / 15) * 15;
    if (m < h0 * 60 || m >= h1 * 60) return;
    setTime(day, m, len);
  });
  const slots = el("div", { class: "fb-slots" }, el("div", { class: "p-sub" }, "Looking for open times…"));
  const ai = S.settings.ai_find_time ? el("form", { class: "fb-ai", onsubmit: (e) => {
    e.preventDefault();
    const words = e.target.elements[0].value.trim();
    if (words) A.findTimeAI(words).then(() => closeEditor());
  } }, el("span", { class: "p-ic" }, mark(16)),
  el("input", { type: "text", "aria-label": "Find a time with AI", placeholder: `Find a time with AI: ${len} min with ${people[1] ? people[1].name.split(" ")[0] : "Maya"} next week, mornings` }),
  el("button", { type: "submit", class: "btn" }, "Ask")) : null;
  box.append(head, slots, grid, ai);
  const a = at(day, 0), b = at(addDays(day, 1), 0);
  post("freebusy", { emails: people.slice(1).map((p) => p.email), start: a, end: b, minutes: len }).then((r) => {
    for (const p of people) {
      const col = grid.querySelector(`.fb-col[data-who="${CSS.escape(p.email)}"]`);
      if (!col) continue;
      const busy = r.busy[p.email] || r.busy[p.email.toLowerCase()] || [];
      for (const [s, e] of busy) {
        const sm = Math.max(h0 * 60, s <= a ? 0 : minutesOf(s, S.tz)), em = Math.min(h1 * 60, e >= b ? 24 * 60 : minutesOf(e, S.tz));
        if (em <= sm) continue;
        col.append(el("div", { class: "fb-busy", style: `top:${(sm - h0 * 60) * ppm + 30}px;height:${(em - sm) * ppm}px`, title: `Busy ${spanLabel(sm, em)}` }));
      }
      if (r.errors[p.email]) col.append(el("div", { class: "fb-err" }, "Free/busy not shared"));
    }
  }).catch(() => {});
  const from = Math.max(at(E.day0 < today() ? today() : E.day0, 0), Date.now() + S.skew);
  post("freebusy", { emails: people.slice(1).map((p) => p.email), start: from, end: from + 7 * 86400000, minutes: len, most: 8 }).then((r) => {
    slots.replaceChildren(el("div", { class: "p-strong" }, "Suggested times"),
      el("div", { class: "chips" }, ...(r.slots.length ? r.slots.map(([s]) => el("button", { type: "button", class: "chip",
        onclick: () => setTime(dayOf(s, S.tz), minutesOf(s, S.tz), len) },
      `${dayLabel(dayOf(s, S.tz), { weekday: "short", month: "short", day: "numeric" })} · ${timeLabel(minutesOf(s, S.tz))}`)) : [el("span", { class: "p-sub" }, "No open time in the next week within working hours.")])));
  }).catch((err) => slots.replaceChildren(el("span", { class: "p-sub" }, `Couldn't read free/busy: ${err.message}`)));
  return box;
}

function setTime(day, m, len) {
  E.allDay = false;
  E.day0 = day;
  E.startMin = m;
  const end = m + len;
  E.day1 = addDays(day, Math.floor(end / 1440));
  E.endMin = end % 1440;
  E.findDay = day;
  draw();
}

// -- saving

function payload() {
  const ev = {
    title: E.title.trim(), all_day: E.allDay, tzid: E.tzid,
    location: E.location, description: E.description,
    attendees: E.attendees.map((a) => ({ email: a.email, optional: !!a.optional })),
    recurrence: E.rrule ? [`RRULE:${E.rrule}`] : [],
    reminders: E.reminders, colorId: E.colorId, transparency: E.transparency, visibility: E.visibility,
    guestsCanModify: !!E.guestsCanModify, guestsCanInviteOthers: !!E.guestsCanInviteOthers, guestsCanSeeOtherGuests: !!E.guestsCanSeeOtherGuests,
    video: !!E.video,
  };
  if (E.allDay) { ev.start = E.day0; ev.end = addDays(E.day1 < E.day0 ? E.day0 : E.day1, 1); }
  else {
    ev.start = zoned(E.day0, E.startMin, E.tzid || S.tz);
    let end = zoned(E.day1 < E.day0 ? E.day0 : E.day1, E.endMin, E.tzid || S.tz);
    if (end <= ev.start) end = ev.start + 30 * 60000;
    ev.end = end;
  }
  return ev;
}

async function save() {
  const ev = payload();
  const changed = JSON.stringify(ev) !== E.start;
  const btn = $("e-save");
  if (E.mode === "new") {
    btn.disabled = true;
    try {
      const fromProposal = !!E.proposal;
      const r = await post("create", { cal: E.cal, event: ev, ...(E.proposal ? { proposal: E.proposal, changed } : {}) });
      closeEditor();
      S.events.push(r.event);
      A.renderView();
      toast(fromProposal ? "Event saved from the suggestion" : "Event saved", "Undo", () => A.removeNow(r.event));
      A.load();
      A.loadState();
    } catch (err) {
      btn.disabled = false;
      failed(err, "Couldn't save the event");
    }
    return;
  }
  const o = E.occ;
  let scope = "this";
  if (o.series) {
    scope = await askScope("Edit", ["this", "following", "all"], E.scope);       // (a suggestion's own, first)
    if (!scope) return;
  }
  const send = { ...ev };
  if (o.series && scope === "this") delete send.recurrence;
  if (!E.videoInfo && !E.video) delete send.video;
  if (E.cal !== o.cal) send.to_cal = E.cal;
  btn.disabled = true;
  try {
    await post("update", { id: o.id, account: o.account, scope, event: send, ...(E.proposal ? { proposal: E.proposal, changed } : {}) });
    closeEditor();
    toast("Event saved");
    await A.load();
    A.loadState();
  } catch (err) {
    btn.disabled = false;
    failed(err, "Couldn't save the event");
  }
}

Object.assign(A, { openEditor, closeEditor, editing: () => !$("editor").hidden });
