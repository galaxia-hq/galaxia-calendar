// The AI in the panel, all of it done by the app's own agent (or proposed by any attached agent): quick add in plain
// words (read here at once when it can be, else asked of the agent), the agents' suggestions waiting for the user
// (the tray, and ghost events in the grid), finding a time with AI, the daily brief at the top of Day and Week, and
// a muted pulse wherever the AI is working, and Galaxia's mark wherever AI is shown.
import { A, S, $, accountName, at, calendarOf, el, failed, get, icon, keep, mark, multi, now, nowMinutes, post, richText, toast, today } from "./state.js";
import { addDays, dayLabel, dayOf, minutesOf } from "./tz.js";
import { parseQuick } from "./quickadd.js";
import { describe } from "./rrule.js";
import { proposalWords, shimmer } from "./pop.js";
import { eff, span } from "./grid.js";

// -- quick add

export async function quickAdd(text) {
  text = String(text || "").trim();
  if (!text) return;
  const got = parseQuick(text, today(), nowMinutes(), S.settings.default_length || 30);
  if (got) {
    const c = S.calendars.find((x) => x.id === A.defaultCalendar()) || {};
    const start = got.allDay ? at(got.day, 0) : at(got.day, got.start);
    const end = got.allDay ? at(got.endDay, 0) : at(got.day, got.end);
    S.ghost = { id: "quick", quick: true, title: got.title || "(No title)", cal: c.id, color: c.color || "#1a73e8", start, end,
      all_day: got.allDay, day0: got.day, day1: got.allDay ? got.endDay : dayOf(end, S.tz), attendees: [], rsvp: "",
      location: got.location, transparency: "opaque" };
    S.quickParsed = got;
    $("quick-input").value = "";
    const [a, n] = span();
    if (got.day < a || got.day >= addDays(a, n)) await A.go(got.day);
    else A.renderView();
    quickBubble();
    return;
  }
  if (!S.settings.ai_quick_add) {
    toast("Couldn't read that as an event. Try “Lunch with Maya Fri 1pm”.");
    return;
  }
  try {
    await post("ask", { kind: "quick_add", text });
    $("quick-input").value = "";
    toast("Asked the Calendar agent to read it");
    await A.loadState();
  } catch (err) {
    failed(err, "Couldn't ask the Calendar agent");
  }
}

export function quickBubble() {
  const got = S.quickParsed;
  if (!got || !S.ghost) return;
  const anchor = document.querySelector('#view [data-id="quick"]');
  A.bubble({ kind: "create", day: got.day, start: got.start, end: got.end, allDay: got.allDay, endDay: got.endDay,
    title: got.title, location: got.location, rrule: got.rrule, repeatText: got.rrule ? describe(got.rrule) : "", anchor,
    onCancel: () => { S.ghost = null; S.quickParsed = null; } });
}

export async function findTimeAI(words) {
  try {
    await post("ask", { kind: "find_time", text: words });
    toast("Asked the Calendar agent to find a time");
    await A.loadState();
  } catch (err) {
    failed(err, "Couldn't ask the Calendar agent");
  }
}

// -- the agents' suggestions

export async function settle(p, action) {
  try {
    const r = await post("proposal", { id: p.id, action });
    A.closePop();
    if (action === "accept") toast(`Done: ${p.action === "create" ? "event added" : p.action === "delete" ? "event deleted" : p.action === "rsvp" ? "answer sent" : "event changed"}`);
    else toast("Suggestion discarded");
    await A.loadState();
    await A.load();
    return r;
  } catch (err) {
    failed(err, "Couldn't do that");
    return null;
  }
}

/** The editor opened on a suggestion: the event it changes as it is now (read, if it isn't in the range shown), with the
 * suggestion's changes on it. */
export async function editProposal(p) {
  A.closePop();
  let base = null;
  if (p.action === "change") {
    base = S.events.find((o) => o.id === p.target) || null;
    if (!base) {
      try { base = (await get("event", { id: p.target, ...(p.account ? { account: p.account } : {}) })).event; } catch { base = null; }
    }
  }
  A.openEditor({ proposal: p, base });
}

/** The tray over the grid: what the agents suggest, and what the Calendar agent is working on. */
export function drawTray() {
  const box = $("tray");
  const asks = S.asks.filter((a) => a.kind === "quick_add" || a.kind === "find_time" || (a.kind === "tell" && a.reply));
  const props = S.proposals;
  if (!asks.length && !props.length) { box.hidden = true; box.replaceChildren(); A.reflow(); return; }
  const cards = [];
  const groups = new Map();
  for (const p of props) {
    const k = p.ask || p.id;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(p);
  }
  for (const a of asks) {
    if (groups.has(a.id) && a.kind !== "tell") continue;
    const what = a.kind === "quick_add" ? `Reading “${a.text}”` : `Finding a time: “${a.text}”`;
    if (a.reply) {
      cards.push(el("div", { class: "card" }, el("div", { class: "card-k" }, mark(16), "Calendar agent"),
        el("div", { class: "card-t" }, a.kind === "quick_add" ? `“${a.text}”` : a.kind === "tell" ? `You: “${a.text}”` : `Find a time: “${a.text}”`),
        a.kind === "tell" && a.title ? el("div", { class: "p-sub" }, `About ${a.title}`) : null,
        el("div", { class: "card-why" }, richText(a.reply)),
        el("div", { class: "row" }, el("button", { type: "button", class: "btn", onclick: () => drop(a) }, "Dismiss"))));
    } else if (a.stale) {
      cards.push(el("div", { class: "card" }, el("div", { class: "card-k" }, mark(16), "Calendar agent"),
        el("div", { class: "card-t" }, what), el("div", { class: "p-sub" }, "No answer yet."),
        el("div", { class: "row" },
          el("button", { type: "button", class: "btn", onclick: async () => { await drop(a); a.kind === "quick_add" ? post("ask", { kind: "quick_add", text: a.text }).then(A.loadState) : findTimeAI(a.text); } }, "Ask again"),
          el("button", { type: "button", class: "btn", onclick: () => drop(a) }, "Dismiss"))));
    } else {
      cards.push(el("div", { class: "card working", "aria-busy": "true" }, el("div", { class: "card-k" }, el("span", { class: "spin" }), "Calendar agent"),
        el("div", { class: "card-t" }, `${what}…`), shimmer(2),
        el("div", { class: "row" }, el("button", { type: "button", class: "btn", onclick: () => drop(a) }, "Cancel"))));
    }
  }
  for (const [key, list] of groups) {
    const a = S.asks.find((x) => x.id === key) || (list[0].ask_kind ? { id: key, kind: list[0].ask_kind, text: list[0].ask_text } : null);
    if (a && a.kind === "tell" && list.length > 1) {                 // (what the user told it: each its own card)
      for (const p of list) cards.push(oneCard(p));
      continue;
    }
    const slots = list.length > 1 || (a && a.kind === "find_time");
    if (slots) {
      cards.push(el("div", { class: "card" }, el("div", { class: "card-k" }, mark(16), list[0].by || "An agent"),
        el("div", { class: "card-t" }, a ? `Times for “${a.text}”` : `${list.length} suggested times`),
        el("div", { class: "slots" }, ...list.map((p) => el("div", { class: "slot" },
          el("button", { type: "button", class: "chip", onclick: () => focusProposal(p), title: p.why || "" }, proposalWords(p)),
          el("button", { type: "button", class: "btn primary sm", onclick: () => editProposal(p) }, "Pick")))),
        list[0].why ? el("div", { class: "card-why" }, list[0].why) : null,
        el("div", { class: "row" }, el("button", { type: "button", class: "btn", onclick: async () => {
          for (const p of list) await post("proposal", { id: p.id, action: "discard" }).catch(() => {});
          if (a) await post("drop_ask", { id: a.id }).catch(() => {});
          await A.loadState();
        } }, "Discard all"))));
      continue;
    }
    cards.push(oneCard(list[0]));
  }
  box.replaceChildren(el("div", { class: "tray-in" }, ...cards));
  box.hidden = false;
  A.reflow();
}

/** One agent's suggestion as a card: what it would do -- each change, for a change ("+ Maya Chen, − Sam Okafor") --
 * why, what Google emails on Accept, and Accept / Edit / Discard. */
function oneCard(p) {
  const f = p.fields || {};
  const changes = p.action === "change" ? A.changesOf(p).filter((t) => !t.startsWith("Moves to ")) : [];
  const mail = A.mailNote(p);
  return el("div", { class: "card" },
    el("div", { class: "card-k" }, mark(16), `${p.by || "An agent"} suggests`),
    el("button", { type: "button", class: "card-t linkish", onclick: () => focusProposal(p) },
      p.action === "create" ? `${f.title || "(No title)"} · ${proposalWords(p)}` : p.action === "change" && f.start !== undefined
        ? `Move “${p.target_title || "(No title)"}” to ${proposalWords(p)}` : proposalWords(p)),
    changes.length ? el("div", { class: "card-changes" }, changes.join(" · ")) : null,
    p.why ? el("div", { class: "card-why" }, p.why) : null,
    multi() && p.action === "create" && calendarOf(p.cal) ? el("div", { class: "p-sub" }, `To ${calendarOf(p.cal).name} · ${accountName(p.account)}`) : null,
    mail ? el("div", { class: "p-sub p-mail" }, icon("mail"), mail) : null,
    el("div", { class: "row" },
      el("button", { type: "button", class: "btn primary sm", onclick: () => settle(p, "accept") }, "Accept"),
      p.action === "create" || p.action === "change" ? el("button", { type: "button", class: "btn sm", onclick: () => editProposal(p) }, "Edit") : null,
      el("button", { type: "button", class: "btn sm", onclick: () => settle(p, "discard") }, "Discard")));
}

async function drop(a) {
  try { await post("drop_ask", { id: a.id }); } catch { /* gone already */ }
  await A.loadState();
}

async function focusProposal(p) {
  const f = p.fields || {};
  let day = null;
  if (f.start !== undefined) day = f.all_day ? String(f.start).slice(0, 10) : dayOf(f.start, S.tz);
  else if (p.target_start) day = dayOf(p.target_start, S.tz);
  if (day) {
    const [a, n] = span();
    if (day < a || day >= addDays(a, n)) await A.go(day);
  }
  const node = document.querySelector(`#view [data-id="ghost:${p.id}"]`) || document.querySelector(`#view [data-id="${CSS.escape(p.target || "")}"]`);
  if (node) { node.scrollIntoView({ block: "center", behavior: "smooth" }); A.openProposal(p, node); }
  else A.openProposal(p, null);
}

// -- the daily brief, at the top of Day and Week

export function briefDay() {
  const v = eff();
  if (v === "day") return S.date;
  if (v === "week" || v === "3day") {
    const [a, n] = span();
    const t = today();
    return t >= a && t < addDays(a, n) ? t : null;
  }
  return null;
}

export async function loadBrief() {
  const d = briefDay();
  if (!d || S.search || (!S.settings.ai_brief && !keep.get("facts", true))) { S.brief = null; drawBrief(); return; }
  try {
    S.brief = await get("brief", { day: d });
  } catch {
    S.brief = null;
  }
  drawBrief();
}

const FACT_WORDS = { conflict: ["conflict", "conflicts"], stretch: ["back-to-back", "back-to-back"],
  no_agenda: ["no agenda", "no agenda"], unanswered: ["to answer", "to answer"] };

export function drawBrief() {
  const box = $("brief");
  const b = S.brief;
  const d = briefDay();
  if (!b || !d || b.day !== d || S.search) { box.hidden = true; box.replaceChildren(); return; }
  const waiting = S.asks.find((a) => a.kind === "brief" && a.day === d && !a.stale) || (b.ask && !b.ask.stale ? b.ask : null);
  const facts = b.facts || [];
  const counts = {};
  for (const f of facts) counts[f.kind] = (counts[f.kind] || 0) + 1;
  const chips = Object.keys(FACT_WORDS).filter((k) => counts[k]).map((k) =>
    el("span", { class: `fact f-${k}` }, `${counts[k]} ${FACT_WORDS[k][counts[k] === 1 ? 0 : 1]}`));
  const hasBody = !!(b.note || facts.length || waiting);
  const folded = keep.get(`brief-folded:${b.note ? "note" : "facts"}`, !b.note);
  const open = hasBody && !folded;
  const toggle = () => { keep.set(`brief-folded:${b.note ? "note" : "facts"}`, !folded); drawBrief(); };
  const head = el("div", { class: "brief-head" },
    el("button", { type: "button", class: "brief-tog", "aria-expanded": String(open), disabled: !hasBody, onclick: toggle },
      el("span", { class: "brief-ic" }, mark(18)),
      el("span", { class: "brief-t" }, d === today() ? "Your day" : dayLabel(d, { weekday: "long" }),
        el("span", { class: "p-sub" }, ` · ${dayLabel(d, { weekday: "short", month: "short", day: "numeric" })}`)),
      b.note && !open ? el("span", { class: "brief-peek" }, b.note.text.split("\n").find((x) => x.trim())?.replace(/^\s*[-•*]\s*/, "") || "") : null,
      !b.note && chips.length ? el("span", { class: "facts-chips" }, ...chips) : null,
      !b.note && !chips.length && !waiting ? el("span", { class: "p-sub" }, "No conflicts, and every meeting has an agenda or a link") : null),
    waiting ? el("span", { class: "brief-busy", role: "status" }, el("span", { class: "spin" }), "Writing your brief…") :
      S.settings.ai_brief ? el("button", { type: "button", class: "btn ai sm", onclick: () => askBrief(d) }, mark(18), b.note ? "Again" : "Brief me") : null,
    hasBody ? el("button", { type: "button", class: `icon-btn sm brief-caret${open ? " open" : ""}`, "aria-label": open ? "Fold the brief" : "Unfold the brief", onclick: toggle }, icon("caret")) : null);
  let body = null;
  if (open) {
    const kids = [];
    if (b.note) kids.push(el("div", { class: "brief-text" }, ...b.note.text.split("\n").filter((x) => x.trim()).map((ln) =>
      el("div", { class: /^\s*[-•*]/.test(ln) ? "b-line" : "b-para" }, richText(ln.replace(/^\s*[-•*]\s*/, ""))))));
    else if (waiting) kids.push(shimmer(3));
    else kids.push(el("ul", { class: "facts" }, ...facts.slice(0, 8).map((f) => el("li", {}, f.text))));
    body = el("div", { class: "brief-body" }, ...kids);
  }
  box.replaceChildren(...[head, body].filter(Boolean));
  box.hidden = false;
  A.reflow();
}

/** "Brief me" for today (B, the palette): today shown in Day or Week, the brief asked of the agent and unfolded. */
export async function briefToday() {
  if (!S.settings.ai_brief) { toast("The daily brief is off in Calendar's settings"); return; }
  const v = eff();
  await A.go(today(), v === "month" || v === "schedule" ? "day" : null);
  keep.set("brief-folded:facts", false);
  keep.set("brief-folded:note", false);
  await askBrief(today());
}

async function askBrief(d) {
  try {
    const got = await post("ask", { kind: "brief", day: d });
    await A.loadState();
    // (nothing left of today: the backend briefs tomorrow, shown on its day)
    if (got && got.ask && got.ask.day && got.ask.day !== d) { await A.go(got.ask.day, "day"); return; }
    drawBrief();
  } catch (err) {
    failed(err, "Couldn't ask for the brief");
  }
}

/** The compact (minimized) form: the next event and how long until it. */
export function drawCompact() {
  const box = $("compact");
  const n = now();
  const next = S.upcoming || [];
  const cur = next.find((o) => !o.all_day && o.start <= n && o.end > n && o.rsvp !== "declined");
  const up = next.find((o) => !o.all_day && o.start > n && o.rsvp !== "declined");
  const parts = [];
  const mark = el("span", { class: "c-mark", "aria-hidden": "true" });
  if (cur) {
    parts.push(el("span", { class: "c-dot", style: `--c:${cur.color}` }), el("b", {}, cur.title || "(No title)"),
      el("span", { class: "p-sub" }, ` · now, until ${minutesLabel(cur.end)}`));
    if (cur.video) parts.push(el("a", { class: "btn primary sm", href: cur.video.url, target: "_blank", rel: "noopener noreferrer" }, "Join"));
  } else if (up) {
    const mins = Math.max(0, Math.round((up.start - n) / 60000));
    const when = mins < 60 ? `in ${mins} min` : dayOf(up.start, S.tz) === today() ? `at ${minutesLabel(up.start)}` :
      `${dayLabel(dayOf(up.start, S.tz), { weekday: "short" })} ${minutesLabel(up.start)}`;
    parts.push(el("span", { class: "c-dot", style: `--c:${up.color}` }), el("b", {}, up.title || "(No title)"), el("span", { class: "p-sub" }, ` · ${when}`));
    if (up.video && mins <= 15) parts.push(el("a", { class: "btn primary sm", href: up.video.url, target: "_blank", rel: "noopener noreferrer" }, "Join"));
  } else parts.push(el("span", { class: "p-sub" }, "Nothing else today"));
  box.replaceChildren(mark, el("span", { class: "c-text" }, ...parts));
}

function minutesLabel(ms) {
  const m = minutesOf(ms, S.tz);
  const h = Math.floor(m / 60) % 24;
  return `${h % 12 || 12}:${String(m % 60).padStart(2, "0")}${h < 12 ? "am" : "pm"}`;
}

Object.assign(A, { quickAdd, quickBubble, findTimeAI, settle, editProposal, drawTray, loadBrief, drawBrief, drawCompact, briefToday });
