// The views: Day, 3 days, Week (a time grid with an all-day row), Month, Schedule, and search results -- drawn from
// S.events (the occurrences of the range shown, as the backend gives them) with the user's changes not yet confirmed
// (S.pending) and the agents' proposals as ghost events. Dragging in the grid creates, moves and resizes events; each
// asks for a quick "Save" first (A.bubble).
import { A, S, $, accountName, accountOf, at, el, icon, keep, mark, narrow, now, today } from "./state.js";
import { columns, lanes, snap } from "./layout.js";
import {
  addDays, addMonths, dayLabel, dayOf, daysBetween, gmtLabel, minutesOf, monthGrid, spanLabel, startOfWeek,
  timeLabel, weekday, zoned,
} from "./tz.js";

export const HOUR = 48;                 // pixels an hour
const PPM = HOUR / 60;
const DAY_MIN = 24 * 60;

/** The view drawn: Week becomes 3 days in a narrow panel. */
export function eff() {
  return S.view === "week" && narrow() ? "3day" : S.view;
}

/** The days the view shows: [first day, how many]. */
export function span(view = eff(), day = S.date) {
  const ws = S.settings.week_start || 0;
  if (view === "day") return [day, 1];
  if (view === "3day") return [day, 3];
  if (view === "week") return [startOfWeek(day, ws), 7];
  if (view === "month") return monthGrid(day, ws);
  return [day, S.scheduleDays || 35];
}

export function step(dir) {
  const v = eff();
  if (v === "month") return addMonths(S.date, dir);
  return addDays(S.date, dir * ({ day: 1, "3day": 3, week: 7, schedule: 7 }[v] || 7));
}

export function title() {
  const v = eff();
  const [a, n] = span(v);
  if (v === "day") return dayLabel(S.date, narrow() ? { month: "short", day: "numeric", year: "numeric" } : { month: "long", day: "numeric", year: "numeric" });
  if (v === "month" || v === "schedule") return dayLabel(S.date, { month: narrow() ? "short" : "long", year: "numeric" });
  const b = addDays(a, n - 1);
  if (a.slice(0, 7) === b.slice(0, 7)) return dayLabel(a, { month: narrow() ? "short" : "long", year: "numeric" });
  if (a.slice(0, 4) === b.slice(0, 4)) return `${dayLabel(a, { month: "short" })} – ${dayLabel(b, { month: "short", year: "numeric" })}`;
  return `${dayLabel(a, { month: "short", year: "numeric" })} – ${dayLabel(b, { month: "short", year: "numeric" })}`;
}

// -- what is drawn

const shownCals = () => new Set(S.calendars.filter((c) => c.shown).map((c) => c.id));

/** The occurrences to draw: the backend's, with the user's pending changes, those just made, and proposals. An
 * event two accounts share is one occurrence (its copies), drawn if any copy's calendar is shown. */
export function drawn() {
  const cals = shownCals();
  const out = [];
  for (const o of S.events) {
    if (!cals.has(o.cal) && !(o.copies || []).some((x) => cals.has(x.cal))) continue;
    const p = S.pending.get(o.id);
    if (p && p.gone) continue;
    out.push(p ? { ...o, ...p } : o);
  }
  for (const [id, p] of S.pending) if (p.made && !S.events.some((o) => o.id === id)) out.push(p.made);
  for (const x of A.overlay ? A.overlay() : []) out.push(x);     // others' events and busy times (people.js)
  for (const g of ghosts()) out.push(g);
  return out;
}

/** The agents' pending proposals (and the quick add waiting to be saved) as ghost occurrences. */
function ghosts() {
  const out = [];
  for (const p of S.proposals) {
    const f = p.fields || {};
    if (p.action === "create" || (p.action === "change" && f.start !== undefined)) {
      const base = p.action === "change" ? S.events.find((o) => o.id === p.target) : null;
      const allDay = !!f.all_day;
      const start = allDay ? at(String(f.start).slice(0, 10), 0) : f.start;
      const endDay = allDay ? (f.end ? String(f.end).slice(0, 10) : addDays(String(f.start).slice(0, 10), 1)) : null;
      const end = allDay ? at(endDay, 0) : f.end;
      const cal = p.cal || (base && base.cal) || "";
      const c = S.calendars.find((x) => x.id === cal);
      out.push({
        id: `ghost:${p.id}`, ghost: p, title: f.title ?? (base ? base.title : p.target_title) ?? "", cal,
        color: (base && base.color) || (c && c.color) || "#1a73e8", start, end, all_day: allDay,
        day0: allDay ? String(f.start).slice(0, 10) : dayOf(start, S.tz), day1: allDay ? endDay : dayOf(end, S.tz),
        attendees: [], rsvp: "", transparency: "opaque",
      });
    }
  }
  if (S.ghost) out.push(S.ghost);
  return out;
}

/** The proposal that targets an occurrence (a move, a deletion, an answer), if any. */
export function proposalOn(id) {
  return S.proposals.find((p) => p.target === id && p.status === "pending") || null;
}

// -- drawing

export function render() {
  const box = $("view");
  const v = S.search ? "search" : eff();
  box.className = `view view-${v}`;
  if (v === "search") drawSearch(box);
  else if (v === "month") drawMonth(box);
  else if (v === "schedule") drawSchedule(box);
  else drawGrid(box);
  A.reflow();
}
A.renderView = render;

function evClasses(o) {
  const c = ["ev"];
  if (o.other) c.push(o.other.kind === "busy" ? "ev-busy" : "ev-other");
  if (o.ghost) c.push("ghost");
  if (o.quick) c.push("ghost", "quick");
  if (o.rsvp === "needsAction") c.push("ev-invite");
  if (o.rsvp === "declined") c.push("ev-declined");
  if (o.rsvp === "tentative") c.push("ev-maybe");
  if (o.end <= now() && !o.ghost && !o.quick) c.push("ev-past");
  if (S.pop && S.pop.id === o.id) c.push("ev-open");
  if (S.sel === o.id) c.push("ev-sel");
  const prop = !o.ghost && proposalOn(o.id);
  if (prop) c.push(prop.action === "delete" || prop.response === "declined" ? "ev-out" : "ev-moving");
  if (S.pending.has(o.id) && S.pending.get(o.id).saving) c.push("ev-saving");
  return c.join(" ");
}

function label(o) {
  const t = o.title || "(No title)";
  const also = (o.accounts || []).length > 1 ? `, in ${o.accounts.map(accountName).join(" and ")}`
    : o.other ? `, ${o.other.name || o.other.email}${o.other.kind === "busy" ? ", free/busy only" : "'s calendar"}` : "";
  if (o.all_day) return `${t}, all day${also}`;
  return `${t}, ${spanLabel(minutesOf(o.start, S.tz), minutesOf(o.end, S.tz) || DAY_MIN)}${o.location ? `, ${o.location}` : ""}${also}`;
}

/** An event two (or more) of the user's accounts have: a small mark of each account's colour, drawn once. */
function shared(o) {
  if ((o.accounts || []).length < 2) return null;
  return el("span", { class: "ev-accts", title: `In ${o.accounts.map(accountName).join(" and ")}`, "aria-hidden": "true" },
    ...o.accounts.map((a) => el("span", { class: "acct-dot", style: `--c:${(accountOf(a) || {}).color || "#888"}` })));
}

/** A timed event's block in a day's column. */
function block(o, piece) {
  const top = piece.start * PPM, h = Math.max((piece.end - piece.start) * PPM, 14);
  let width = piece.cols > 1 ? (100 * piece.span) / piece.cols : 100;
  let left = (100 * piece.col) / piece.cols;
  if (piece.over) { const l2 = Math.max(16, left * 0.55); width += left - l2; left = l2; }   // indented over the one under it
  const short = piece.end - piece.start < 40;
  const startMin = minutesOf(o.start, S.tz), endMin = minutesOf(o.end, S.tz);
  const time = spanLabel(startMin, endMin || DAY_MIN);
  const kids = short
    ? [el("span", { class: "ev-line" }, el("span", { class: "ev-title" }, o.title || "(No title)"), `, ${timeLabel(startMin)}`)]
    : [el("span", { class: "ev-title" }, o.title || "(No title)"), el("span", { class: "ev-time" }, time),
      o.location && h > 50 ? el("span", { class: "ev-loc" }, o.location) : null];
  if (o.ghost || o.quick) kids.unshift(el("span", { class: "ev-mark" }, mark(14)));
  const both = shared(o);
  if (both) kids.push(both);
  return el("div", {
    class: `${evClasses(o)}${short ? " short" : ""}`, role: "button", tabindex: "0", "data-id": o.id,
    "aria-label": label(o) + (o.ghost ? ", suggested by an agent" : ""),
    style: `top:${top}px;height:${h}px;left:calc(${left}% + 1px);width:calc(${width}% - ${piece.col + piece.span >= piece.cols ? 8 : 3}px);--c:${o.color};--z:${Math.min(piece.z || 1, 9)}`,
  }, ...kids, o.ghost || o.quick || !o.can_edit ? null : el("span", { class: "ev-grip", "aria-hidden": "true" }));
}

function drawGrid(box) {
  const [first, n] = span();
  const days = Array.from({ length: n }, (_, i) => addDays(first, i));
  const t = today();
  const ws = S.settings;
  const second = ws.second_tz && ws.second_tz !== S.tz ? ws.second_tz : "";
  const evs = drawn();
  const keepScroll = box.querySelector(".grid-scroll");
  const scrollTop = keepScroll && box.dataset.span === `${first}|${n}` ? keepScroll.scrollTop : null;
  box.dataset.span = `${first}|${n}`;

  // the heads: each day's name and number
  const heads = el("div", { class: "g-heads", style: `--n:${n}` },
    el("div", { class: "g-gut" }, second ? el("span", { class: "g-tz2" }, gmtLabel(now(), second)) : null,
      el("span", { class: "g-tz" }, gmtLabel(now(), S.tz))),
    ...days.map((d) => el("div", { class: `g-head${d === t ? " today" : ""}${d < t ? " past" : ""}` },
      el("span", { class: "g-dow" }, dayLabel(d, { weekday: "short" }).toUpperCase()),
      el("button", { type: "button", class: "g-num", "aria-label": dayLabel(d, { weekday: "long", month: "long", day: "numeric" }),
        onclick: () => A.go(d, "day") }, String(Number(d.slice(8)))))));

  // the all-day row: lanes across the days
  const allDay = [];
  for (const o of evs) {
    const long = o.all_day || o.end - o.start >= DAY_MIN * 60000;
    if (!long) continue;
    const d0 = o.all_day ? o.day0 : dayOf(o.start, S.tz);
    const d1 = o.all_day ? addDays(o.day1, -1) : dayOf(o.end - 1, S.tz);
    const a = Math.max(0, daysBetween(first, d0)), b = Math.min(n - 1, daysBetween(first, d1));
    if (b < 0 || a > n - 1 || b < a) continue;
    allDay.push({ o, first: a, last: b, cutL: daysBetween(first, d0) < 0, cutR: daysBetween(first, d1) > n - 1 });
  }
  const laid = lanes(allDay);
  const open = keep.get("allday-open", false);
  const most = Math.max(0, ...laid.map((x) => x.lane + 1));
  const showLanes = open || most <= 3 ? most : 2;
  const adBody = el("div", { class: "ad-body", style: `--n:${n};height:${Math.max(1, showLanes) * 24 + 4}px` },
    ...days.map((d, i) => el("div", { class: "ad-cell", "data-day": d, style: `left:calc(${i} * 100% / ${n})` })),
    ...laid.filter((x) => x.lane < showLanes).map((x) => el("div", {
      class: `${evClasses(x.o)} ad-ev${x.cutL ? " cut-l" : ""}${x.cutR ? " cut-r" : ""}`, role: "button", tabindex: "0", "data-id": x.o.id,
      "aria-label": label(x.o), style: `--c:${x.o.color};top:${x.lane * 24 + 2}px;left:calc(${x.first} * 100% / ${n} + 2px);width:calc(${x.last - x.first + 1} * 100% / ${n} - 5px)`,
    }, x.o.ghost ? el("span", { class: "ev-mark" }, mark(14)) : null,
    el("span", { class: "ev-title" }, x.o.title || "(No title)"),
    x.o.all_day ? null : el("span", { class: "ev-time" }, ` ${timeLabel(minutesOf(x.o.start, S.tz))}`))));
  if (!open && most > 3) {
    for (let i = 0; i < n; i++) {
      const hidden = laid.filter((x) => x.lane >= showLanes && x.first <= i && x.last >= i).length;
      if (hidden) adBody.append(el("button", { type: "button", class: "ad-more", style: `top:${showLanes * 24 + 2}px;left:calc(${i} * 100% / ${n} + 2px)`,
        onclick: () => { keep.set("allday-open", true); render(); } }, `${hidden} more`));
    }
    adBody.style.height = `${showLanes * 24 + 26}px`;
  }
  const adRow = el("div", { class: "ad-row" },
    el("div", { class: "g-gut ad-gut" }, most > 3 ? el("button", { type: "button", class: "ad-fold", "aria-label": open ? "Show fewer all-day events" : "Show all all-day events",
      "aria-expanded": String(open), onclick: () => { keep.set("allday-open", !open); render(); } }, icon("caret")) : null),
    adBody);

  // the hours, and each day's column with its events
  const hours = el("div", { class: "g-hours" }, ...Array.from({ length: 24 }, (_, h) =>
    el("div", { class: "g-hour", style: `top:${h * HOUR}px` }, h ? timeLabel(h * 60) : "")));
  const hours2 = second ? el("div", { class: "g-hours g-hours2" }, ...Array.from({ length: 24 }, (_, h) => {
    const m = minutesOf(zoned(first, h * 60, S.tz), second);
    return el("div", { class: "g-hour", style: `top:${h * HOUR}px` }, h ? timeLabel(m) : "");
  })) : null;
  const [w0, w1] = [S.settings.work_start || "09:00", S.settings.work_end || "17:00"].map((x) => {
    const [h, m] = x.split(":").map(Number);
    return h * 60 + m;
  });
  const workDays = new Set(S.settings.work_days || [1, 2, 3, 4, 5]);
  const cols = days.map((d) => {
    const pieces = [];
    for (const o of evs) {
      if (o.all_day || o.end - o.start >= DAY_MIN * 60000) continue;
      const a = Math.max(o.start, at(d, 0)), b = Math.min(o.end, at(addDays(d, 1), 0));
      if (b <= a && !(o.start === o.end && dayOf(o.start, S.tz) === d)) continue;
      const s = minutesOf(a, S.tz);
      const e = b >= at(addDays(d, 1), 0) ? DAY_MIN : minutesOf(b, S.tz);
      pieces.push({ o, start: s, end: Math.max(e, s + 1) });
    }
    const placed = columns(pieces);
    const col = el("div", { class: `col${d === t ? " today" : ""}`, "data-day": d },
      workDays.has(weekday(d)) ? el("div", { class: "work", style: `top:${w0 * PPM}px;height:${Math.max(0, w1 - w0) * PPM}px` }) : null,
      ...placed.map((p) => block(p.o, p)));
    if (d === t) col.append(el("div", { class: "now", style: `top:${nowMinutesIn() * PPM}px` }));
    return col;
  });
  const scroll = el("div", { class: "grid-scroll" },
    el("div", { class: "g-body", style: `height:${24 * HOUR}px;--n:${n}` },
      el("div", { class: "g-gut" }, hours2, hours),
      el("div", { class: "g-cols", style: `--n:${n}` }, ...cols)));
  box.replaceChildren(el("div", { class: `grid${second ? " two-tz" : ""}`, style: `--n:${n}` }, heads, adRow, scroll));
  if (scrollTop !== null) scroll.scrollTop = scrollTop;
  else {
    const nm = nowMinutesIn();
    const m = !days.includes(t) ? 7 * 60 + 30 : nm < 8 * 60 ? Math.max(0, nm - 60) : Math.max(7 * 60 + 30, nm - 210);
    scroll.scrollTop = m * PPM;
  }
  scroll.querySelector(".g-cols").addEventListener("pointerdown", pressGrid);
  adBody.addEventListener("pointerdown", pressAllDay);
  wireEvents(box);
}

const nowMinutesIn = () => minutesOf(now(), S.tz);

/** Keeps the current-time line where now is. */
export function tickNow() {
  const line = document.querySelector("#view .now");
  if (line) line.style.top = `${nowMinutesIn() * PPM}px`;
}

function wireEvents(box) {
  box.querySelectorAll(".ev, .mev, .s-ev").forEach((node) => {
    node.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openOf(node); }
    });
    node.addEventListener("focus", () => { S.sel = node.dataset.id; });
  });
}

function find(id) {
  return drawn().find((o) => o.id === id) || null;
}

function openOf(node) {
  const o = find(node.dataset.id);
  if (!o) return;
  S.sel = o.id;
  if (o.other) return A.openOther(o, node);
  if (o.ghost) return A.openProposal(o.ghost, node);
  if (o.quick) return A.quickBubble(node);
  A.openPop(o, node);
}

// -- the grid's presses: create by dragging in empty space, move an event, resize it by its bottom edge

function colAt(x) {
  const cols = [...document.querySelectorAll("#view .col")];
  return cols.find((c) => { const r = c.getBoundingClientRect(); return x >= r.left && x < r.right; }) ||
    (cols.length && x < cols[0].getBoundingClientRect().left ? cols[0] : cols[cols.length - 1]);
}

function minutesAt(col, y) {
  const r = col.getBoundingClientRect();
  return Math.max(0, Math.min(DAY_MIN, (y - r.top) / PPM));
}

function pressGrid(ev) {
  if (ev.button !== 0 || ev.target.closest("a")) return;
  const evEl = ev.target.closest(".ev");
  if (evEl) return pressEvent(ev, evEl);
  const col = ev.target.closest(".col");
  if (!col) return;
  ev.preventDefault();
  A.closeAll();
  const day = col.dataset.day;
  const m0 = Math.floor(minutesAt(col, ev.clientY) / 15) * 15;
  const ghost = el("div", { class: "ev ghost drawing", style: `top:${m0 * PPM}px;height:${15 * PPM}px;left:1px;width:calc(100% - 8px);--c:${A.defaultColor()}` },
    el("span", { class: "ev-title" }, "(No title)"), el("span", { class: "ev-time" }, ""));
  col.append(ghost);
  let s = m0, e = m0 + (S.settings.default_length || 30), moved = false;
  const show = () => {
    ghost.style.top = `${s * PPM}px`;
    ghost.style.height = `${Math.max(15, e - s) * PPM}px`;
    ghost.querySelector(".ev-time").textContent = spanLabel(s, e);
  };
  show();
  G_follow(col, ev, {
    move: (m) => {
      const cur = snap(minutesAt(col, m.clientY));
      if (!moved && Math.abs(cur - m0) < 15) return;
      moved = true;
      s = Math.min(m0, cur);
      e = Math.max(m0 + 15, cur);
      if (e === s) e = s + 15;
      show();
    },
    end: (up) => {
      if (!up) { ghost.remove(); return; }
      A.bubble({ kind: "create", day, start: s, end: Math.min(e, DAY_MIN), anchor: ghost, onCancel: () => ghost.remove() });
    },
  });
}

function pressEvent(ev, node) {
  const o = find(node.dataset.id);
  if (!o) return;
  const grip = ev.target.closest(".ev-grip");
  if (o.ghost || o.quick || !o.can_edit) {
    ev.preventDefault();
    const x0 = ev.clientX, y0 = ev.clientY;
    G_follow(node, ev, { end: (up) => { if (up && Math.hypot(up.clientX - x0, up.clientY - y0) < 5) openOf(node); } });
    return;
  }
  ev.preventDefault();
  const col0 = node.closest(".col");
  const grab = minutesAt(col0, ev.clientY);
  const s0 = minutesOf(o.start, S.tz), len = Math.round((o.end - o.start) / 60000);
  const x0 = ev.clientX, y0 = ev.clientY;
  let dragging = false, ghost = null, day = col0.dataset.day, s = s0, e = s0 + len;
  G_follow(node, ev, {
    move: (m) => {
      if (!dragging && Math.hypot(m.clientX - x0, m.clientY - y0) < 5) return;
      if (!dragging) {
        dragging = true;
        A.closeAll();
        ghost = node.cloneNode(true);
        ghost.classList.add("dragging");
        ghost.style.left = "1px";
        ghost.style.width = "calc(100% - 8px)";
        node.classList.add("drag-src");
      }
      if (grip) {
        e = Math.max(s0 + 15, snap(minutesAt(col0, m.clientY)));
        s = s0;
        ghost.style.height = `${(e - s) * PPM}px`;
        if (!ghost.isConnected) col0.append(ghost);
      } else {
        const col = colAt(m.clientX, m.clientY);
        day = col.dataset.day;
        s = Math.max(0, Math.min(DAY_MIN - 15, snap(s0 + (minutesAt(col, m.clientY) - grab))));
        e = s + len;
        if (ghost.parentNode !== col) col.append(ghost);
        ghost.style.top = `${s * PPM}px`;
      }
      const t = ghost.querySelector(".ev-time");
      if (t) t.textContent = spanLabel(s, Math.min(e, DAY_MIN));
    },
    end: (up) => {
      if (!dragging) {
        if (up && Math.hypot(up.clientX - x0, up.clientY - y0) < 5) openOf(node);
        return;
      }
      const same = day === dayOf(o.start, S.tz) && s === s0 && e === s0 + len;
      if (!up || same) { ghost.remove(); node.classList.remove("drag-src"); return; }
      const start = at(day, s), end = start + (e - s) * 60000;
      A.bubble({ kind: grip ? "resize" : "move", o, start, end, anchor: ghost,
        onCancel: () => { ghost.remove(); node.classList.remove("drag-src"); } });
    },
  });
}

function pressAllDay(ev) {
  if (ev.button !== 0 || ev.target.closest("button")) return;            // ("N more": its own click)
  const evEl = ev.target.closest(".ev");
  const cells = [...ev.currentTarget.querySelectorAll(".ad-cell")];
  const cellAt = (x) => cells.find((c) => { const r = c.getBoundingClientRect(); return x >= r.left && x < r.right; }) || cells[x < cells[0].getBoundingClientRect().left ? 0 : cells.length - 1];
  ev.preventDefault();
  const x0 = ev.clientX, y0 = ev.clientY;
  if (evEl) {
    const o = find(evEl.dataset.id);
    if (!o) return;
    const from = cellAt(ev.clientX).dataset.day;
    let to = from, moved = false;
    G_follow(evEl, ev, {
      move: (m) => {
        if (!moved && Math.hypot(m.clientX - x0, m.clientY - y0) < 5) return;
        if (o.ghost || o.quick || !o.can_edit) return;
        moved = true;
        to = cellAt(m.clientX).dataset.day;
        evEl.classList.add("dragging");
        evEl.style.transform = `translateX(${(cells.findIndex((c) => c.dataset.day === to) - cells.findIndex((c) => c.dataset.day === from)) * cells[0].getBoundingClientRect().width}px)`;
      },
      end: (up) => {
        if (!moved) { if (up) openOf(evEl); return; }
        const d = daysBetween(from, to);
        if (!up || !d) { evEl.style.transform = ""; evEl.classList.remove("dragging"); return; }
        const start = o.all_day ? at(addDays(o.day0, d), 0) : o.start + d * 86400000;
        const end = o.all_day ? at(addDays(o.day1, d), 0) : o.end + d * 86400000;
        A.bubble({ kind: "move", o, start, end, days: d, anchor: evEl,
          onCancel: () => { evEl.style.transform = ""; evEl.classList.remove("dragging"); } });
      },
    });
    return;
  }
  A.closeAll();
  const cell = cellAt(ev.clientX);
  const d0 = cell.dataset.day;
  let d1 = d0;
  const ghost = el("div", { class: "ev ghost drawing ad-ev", style: `--c:${A.defaultColor()};top:2px;left:${cell.style.left};width:calc(100% / ${cells.length} - 5px)` },
    el("span", { class: "ev-title" }, "(No title)"));
  ev.currentTarget.append(ghost);
  const box = ev.currentTarget;
  G_follow(box, ev, {
    move: (m) => {
      d1 = cellAt(m.clientX).dataset.day;
      const a = d1 < d0 ? d1 : d0, b = d1 < d0 ? d0 : d1;
      const ia = cells.findIndex((c) => c.dataset.day === a), ib = cells.findIndex((c) => c.dataset.day === b);
      ghost.style.left = `calc(${ia} * 100% / ${cells.length} + 2px)`;
      ghost.style.width = `calc(${ib - ia + 1} * 100% / ${cells.length} - 5px)`;
    },
    end: (up) => {
      if (!up) { ghost.remove(); return; }
      const a = d1 < d0 ? d1 : d0, b = d1 < d0 ? d0 : d1;
      A.bubble({ kind: "create", day: a, endDay: addDays(b, 1), allDay: true, anchor: ghost, onCancel: () => ghost.remove() });
    },
  });
}

/** galaxia.ui.followPress (ends however the press ends), or plain listeners where the kit has none. */
function G_follow(node, ev, on) {
  const g = A.galaxia();
  if (g && g.ui && g.ui.followPress) return g.ui.followPress(node, ev, on);
  const move = (m) => on.move && on.move(m);
  const up = (u) => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); on.end(u); };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
  return () => up(null);
}

// -- month

function drawMonth(box) {
  const [first, n] = span("month");
  const weeks = n / 7;
  const t = today();
  const month = S.date.slice(0, 7);
  const evs = drawn();
  const rows = [];
  const rowH = Math.max(80, ((box.clientHeight || 600) - 28) / weeks);
  const fits = Math.max(1, Math.floor((rowH - 28) / 22));
  for (let w = 0; w < weeks; w++) {
    const d0 = addDays(first, w * 7);
    const pieces = [];
    for (const o of evs) {
      const a = o.all_day ? o.day0 : dayOf(o.start, S.tz);
      const b = o.all_day ? addDays(o.day1, -1) : dayOf(Math.max(o.start, o.end - 1), S.tz);
      const i = Math.max(0, daysBetween(d0, a)), j = Math.min(6, daysBetween(d0, b));
      if (j < 0 || i > 6 || j < i) continue;
      pieces.push({ o, first: i, last: j, multi: o.all_day || a !== b });
    }
    const laid = lanes(pieces.sort((x, y) => (y.multi - x.multi) || (!!x.o.other - !!y.o.other) || (x.o.start - y.o.start)));   // (others' after the user's own: they never push theirs out)
    const cells = Array.from({ length: 7 }, (_, i) => {
      const d = addDays(d0, i);
      const here = laid.filter((x) => x.first <= i && x.last >= i);
      const hidden = here.filter((x) => x.lane >= fits - (here.some((y) => y.lane >= fits) ? 1 : 0)).length;
      return el("div", { class: `mcell${d.slice(0, 7) !== month ? " other" : ""}${d === t ? " today" : ""}`, "data-day": d },
        el("button", { type: "button", class: "m-num", "aria-label": dayLabel(d, { weekday: "long", month: "long", day: "numeric" }), onclick: () => A.go(d, "day") },
          d.slice(8) === "01" ? dayLabel(d, { month: "short", day: "numeric" }) : String(Number(d.slice(8)))),
        hidden ? el("button", { type: "button", class: "m-more", style: `top:${(fits - 1) * 22 + 28}px`, onclick: () => A.go(d, "day") }, `${hidden} more`) : null);
    });
    const shown = laid.filter((x) => {
      const crowded = (i) => laid.some((y) => y.first <= i && y.last >= i && y.lane >= fits);
      const limit = [...Array(x.last - x.first + 1).keys()].some((k) => crowded(x.first + k)) ? fits - 1 : fits;
      return x.lane < limit;
    });
    const bars = shown.map((x) => {
      const o = x.o;
      const timed = !x.multi;
      return el("div", {
        class: `${evClasses(o)} mev${timed ? " timed" : ""}`, role: "button", tabindex: "0", "data-id": o.id, "aria-label": label(o),
        style: `--c:${o.color};top:${x.lane * 22 + 28}px;left:calc(${x.first} * 100% / 7 + 3px);width:calc(${x.last - x.first + 1} * 100% / 7 - 7px)`,
      }, timed ? el("span", { class: "m-dot" }) : null,
      timed ? el("span", { class: "ev-time" }, timeLabel(minutesOf(o.start, S.tz))) : null,
      el("span", { class: "ev-title" }, o.title || "(No title)"));
    });
    rows.push(el("div", { class: "mrow", "data-first": d0 }, ...cells, ...bars));
  }
  const heads = el("div", { class: "m-heads" }, ...Array.from({ length: 7 }, (_, i) =>
    el("div", { class: "m-head" }, dayLabel(addDays(first, i), { weekday: narrow() ? "narrow" : "short" }).toUpperCase())));
  box.replaceChildren(el("div", { class: "month", style: `--weeks:${weeks}` }, heads, el("div", { class: "m-rows" }, ...rows)));
  box.querySelector(".m-rows").addEventListener("pointerdown", pressMonth);
  wireEvents(box);
}

function pressMonth(ev) {
  if (ev.button !== 0 || ev.target.closest("button")) return;
  const evEl = ev.target.closest(".mev");
  const cellAt = (x, y) => document.elementsFromPoint(x, y).find((n) => n.classList && n.classList.contains("mcell"));
  const x0 = ev.clientX, y0 = ev.clientY;
  ev.preventDefault();
  if (evEl) {
    const o = find(evEl.dataset.id);
    if (!o) return;
    const from = (cellAt(x0, y0) || {}).dataset?.day || o.day0;
    let to = from, moved = false, over = null;
    G_follow(evEl, ev, {
      move: (m) => {
        if (!moved && Math.hypot(m.clientX - x0, m.clientY - y0) < 5) return;
        if (o.ghost || o.quick || !o.can_edit) return;
        moved = true;
        evEl.classList.add("dragging");
        evEl.style.pointerEvents = "none";
        const c = cellAt(m.clientX, m.clientY);
        if (over) over.classList.remove("drop");
        if (c) { over = c; c.classList.add("drop"); to = c.dataset.day; }
      },
      end: (up) => {
        if (over) over.classList.remove("drop");
        evEl.style.pointerEvents = "";
        evEl.classList.remove("dragging");
        if (!moved) { if (up) openOf(evEl); return; }
        const d = daysBetween(from, to);
        if (!up || !d) return;
        const start = o.all_day ? at(addDays(o.day0, d), 0) : o.start + d * 86400000;
        const end = o.all_day ? at(addDays(o.day1, d), 0) : o.end + d * 86400000;
        A.bubble({ kind: "move", o, start, end, days: d, anchor: evEl });
      },
    });
    return;
  }
  const cell = cellAt(x0, y0);
  if (!cell) return;
  A.closeAll();
  G_follow(cell, ev, {
    end: (up) => {
      if (!up) return;
      const g = el("div", { class: "m-pick" });
      cell.append(g);
      A.bubble({ kind: "create", day: cell.dataset.day, endDay: addDays(cell.dataset.day, 1), allDay: true, anchor: cell, onCancel: () => g.remove() });
    },
  });
}

// -- schedule: an agenda list, a day at a time

function drawSchedule(box) {
  const [first, n] = span("schedule");
  const t = today();
  const evs = drawn().filter((o) => !o.ghost || true);
  const days = [];
  for (let i = 0; i < n; i++) {
    const d = addDays(first, i);
    const here = evs.filter((o) => {
      const a = o.all_day ? o.day0 : dayOf(o.start, S.tz);
      const b = o.all_day ? addDays(o.day1, -1) : dayOf(Math.max(o.start, o.end - 1), S.tz);
      return a <= d && d <= b;
    }).sort((x, y) => (y.all_day - x.all_day) || x.start - y.start);
    if (!here.length && d !== t) continue;
    days.push(el("section", { class: `s-day${d === t ? " today" : ""}`, "data-day": d },
      el("button", { type: "button", class: "s-date", onclick: () => A.go(d, "day"), "aria-label": dayLabel(d, { weekday: "long", month: "long", day: "numeric" }) },
        el("span", { class: "s-num" }, String(Number(d.slice(8)))),
        el("span", { class: "s-dow" }, dayLabel(d, { month: "short", weekday: "short" }).toUpperCase())),
      el("div", { class: "s-list" }, ...(here.length ? here.map((o) => scheduleRow(o, d)) : [el("div", { class: "s-none" }, "Nothing planned")]))));
  }
  const more = el("button", { type: "button", class: "btn s-more", onclick: () => { S.scheduleDays = (S.scheduleDays || 35) + 35; A.load(); } }, "Show more");
  box.replaceChildren(el("div", { class: "schedule" }, ...(days.length ? days : [el("div", { class: "s-empty" }, "Nothing on your calendar in these weeks.")]), more));
  if (first <= t) {
    const tEl = box.querySelector(".s-day.today");
    if (tEl && !S.scheduleScrolled) { tEl.scrollIntoView({ block: "start" }); S.scheduleScrolled = true; }
  }
  wireEvents(box);
  box.querySelectorAll(".s-ev").forEach((r) => r.addEventListener("click", () => openOf(r)));
}

function scheduleRow(o, d) {
  let when;
  if (o.all_day) when = "All day";
  else {
    const a = dayOf(o.start, S.tz) === d ? minutesOf(o.start, S.tz) : 0;
    const b = dayOf(o.end, S.tz) === d ? minutesOf(o.end, S.tz) : DAY_MIN;
    when = a === 0 && b === DAY_MIN ? "All day" : spanLabel(a, b);
  }
  return el("div", { class: `s-ev ${evClasses(o).replace(/\bev\b/, "")}`, role: "button", tabindex: "0", "data-id": o.id, "aria-label": label(o) },
    o.ghost ? el("span", { class: "s-dot s-mark" }, mark(16)) : el("span", { class: "s-dot", style: `--c:${o.color}` }),
    el("span", { class: "s-when" }, when),
    el("span", { class: "s-title" }, o.title || "(No title)",
      o.location ? el("span", { class: "s-loc" }, ` · ${o.location}`) : null, shared(o)));
}

// -- search results

function drawSearch(box) {
  const r = S.search;
  if (!r.results) {
    box.replaceChildren(el("div", { class: "s-empty" }, r.q ? "Searching…" : "Search your events by title, place, description or guest."));
    return;
  }
  if (!r.results.length) {
    box.replaceChildren(el("div", { class: "s-empty" }, `No events match “${r.q}”.`));
    return;
  }
  const byDay = new Map();
  for (const o of r.results) {
    const d = o.all_day ? o.day0 : dayOf(o.start, S.tz);
    if (!byDay.has(d)) byDay.set(d, []);
    byDay.get(d).push(o);
  }
  box.replaceChildren(el("div", { class: "schedule results" },
    el("div", { class: "s-head" }, `${r.results.length} result${r.results.length === 1 ? "" : "s"} for “${r.q}”`),
    ...[...byDay].map(([d, list]) => el("section", { class: "s-day", "data-day": d },
      el("div", { class: "s-date static" }, el("span", { class: "s-num" }, String(Number(d.slice(8)))),
        el("span", { class: "s-dow" }, dayLabel(d, { month: "short", weekday: "short", year: d.slice(0, 4) !== today().slice(0, 4) ? "numeric" : undefined }).toUpperCase())),
      el("div", { class: "s-list" }, ...list.map((o) => {
        const row = scheduleRow(o, d);
        row.addEventListener("click", () => A.openFound(o));
        row.addEventListener("keydown", (e) => { if (e.key === "Enter") A.openFound(o); });
        return row;
      }))))));
}

export { DAY_MIN, PPM };
