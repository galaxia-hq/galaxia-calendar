// Other people's calendars in the panel (the backend's people.py): the side column's "Search for people" box --
// people met before suggested as you type, any address typed in full looked up -- and the people looked up this
// session under "People": their events (read only), their busy times, or "Doesn't share their calendar with you",
// each with Keep (into the account's calendar list) and × (gone until looked up again). The busy blocks of the
// calendars shared as free/busy only, hatched in their calendar's colour, and the popovers of both. A calendar shared
// with the user gets "Remove from list" in its menu. Fetched per range shown, after the grid is drawn (A.loadOverlay):
// opening or closing a person never waits on Google before the grid.
import { A, S, $, accountName, el, failed, get, icon, multi, post, richText, toast } from "./state.js";
import { dayOf } from "./tz.js";
import { place, whenText } from "./pop.js";
import { tellBox } from "./tell.js";

const COLORS = ["#8e24aa", "#e67c73", "#f4511e", "#009688", "#795548", "#3f51b5", "#d81b60", "#7cb342"];
const EMAIL = /^[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+$/;
const MORE = '<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="5.5" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="12" cy="18.5" r="1.7"/></svg>';

S.people = [];     // looked up this session: {email, name, color, access (full | busy | none | unknown | ""), account, events, busy, error, kept}
S.busyCals = [];   // the busy blocks of the free/busy-only calendars shown: [{cal, busy: [[start, end]], error}]

function svg(markup) {
  const t = document.createElement("template");
  t.innerHTML = markup;
  const s = t.content.firstChild;
  s.setAttribute("aria-hidden", "true");
  s.setAttribute("focusable", "false");
  return s;
}

// -- fetched for the range shown: asked with the grid's own events (main.js's load), drawn with them when they come
// quickly, else drawn when they come; a person picked or dropped, or the backend's "others", asks again

let asked = 0, gridSig = "", sideSig = "", pressed = false, owed = { grid: false, side: false };

/** Others over [start, end) asked of the backend and kept in S -> whether this answer is the latest asked. */
export async function fetchOverlay(start, end) {
  const mine = ++asked;
  try {
    const r = await get("overlay", { start, end, people: S.people.map((p) => p.email).join(",") });
    if (mine !== asked) return false;
    S.busyCals = r.busy || [];
    for (const got of r.people || []) {
      const p = S.people.find((x) => x.email === got.email);
      if (p) Object.assign(p, { ...got, name: got.name || p.name, loading: false });
    }
  } catch (err) {
    if (mine !== asked) return false;
    for (const p of S.people) if (p.loading) Object.assign(p, { loading: false, access: p.access || "unknown", error: err.message || String(err) });
  }
  return true;
}

const sigs = () => [
  JSON.stringify([S.busyCals.map((b) => [b.cal, b.busy]), S.people.map((p) => [p.email, p.color, p.access, p.busy,
    (p.events || []).map((o) => [o.id, o.start, o.end, o.title])])]),
  JSON.stringify(S.people.map((p) => [p.email, p.name, p.access, p.loading, p.error, p.account])),
];

/** The grid has just been drawn with others as they are now (main.js). */
export function drawnWithGrid() { gridSig = sigs()[0]; }

/** What changed of others since drawn: the grid drawn again if their events or busy times did, the side column if
 * the people's rows did -- once a press on the panel is over, so a click on an event isn't lost to a redraw. */
export function drawOthers() {
  const [g, s] = sigs();
  if (g !== gridSig) { gridSig = g; owed.grid = true; }
  if (s !== sideSig) { sideSig = s; owed.side = true; }
  if (pressed) return;
  if (owed.grid) { owed.grid = false; A.renderView(); }
  if (owed.side) { owed.side = false; A.drawSide(); }
}
document.addEventListener("pointerdown", () => { pressed = true; }, true);
for (const ev of ["pointerup", "pointercancel"]) document.addEventListener(ev, () => {
  pressed = false;
  if (owed.grid || owed.side) setTimeout(drawOthers, 60);
}, true);

export async function loadOverlay() {
  if (S.range && (await fetchOverlay(S.range[0], S.range[1]))) drawOthers();
}

/** Occurrences of others to draw with the user's (grid.js's drawn()): busy blocks and people's events. */
export function overlay() {
  const out = [];
  const cals = new Map(S.calendars.map((c) => [c.id, c]));
  for (const b of S.busyCals) {
    const c = cals.get(b.cal);
    if (!c || !c.shown) continue;
    for (const [s, e] of b.busy || []) out.push(busy(`busy:${b.cal}:${s}`, s, e, c.color,
      { kind: "busy", name: c.name, email: c.person ? c.cal_id : "", cal: c.id, account: c.account }));
  }
  for (const p of S.people) {
    if (p.access === "full") for (const o of p.events || []) out.push({ ...o, color: p.color, cal_color: p.color });
    else if (p.access === "busy") for (const [s, e] of p.busy || []) out.push(busy(`busy:${p.email}:${s}`, s, e, p.color,
      { kind: "busy", name: p.name, email: p.email, account: p.account }));
  }
  return out;
}

function busy(id, start, end, color, other) {
  return { id, title: "Busy", start, end, all_day: false, day0: dayOf(start, S.tz), day1: dayOf(end, S.tz), color, cal: other.cal || "",
    attendees: [], organizer: {}, rsvp: "", transparency: "opaque", can_edit: false, writable: false, copies: [], accounts: [], other };
}

// -- the side column: the box, and the people looked up

let box = null, sugg = [], at_ = -1, timer = 0, typed = "", suggFor = "";

/** "Search for people": made once, so the side column drawn again keeps what is typed and the focus. */
function searchBox() {
  if (box) return box;
  const input = el("input", { id: "people-input", type: "text", role: "combobox", "aria-expanded": "false", "aria-controls": "people-sugg",
    "aria-autocomplete": "list", placeholder: "Search for people", autocomplete: "off", spellcheck: "false", "data-k": "people-input" });
  const list = el("div", { id: "people-sugg", class: "pp-sugg", role: "listbox", "aria-label": "People", hidden: true });
  input.addEventListener("input", () => {
    typed = input.value.trim();
    clearTimeout(timer);
    timer = setTimeout(suggest, 120);
  });
  input.addEventListener("focus", () => { if (input.value.trim()) suggest(); });
  input.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== input) shut(); }, 150));
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" && sugg.length) { e.preventDefault(); at_ = (at_ + 1) % sugg.length; drawSugg(); }
    else if (e.key === "ArrowUp" && sugg.length) { e.preventDefault(); at_ = (at_ - 1 + sugg.length) % sugg.length; drawSugg(); }
    else if (e.key === "Enter") {
      e.preventDefault();
      pickNow(input.value.trim());
    } else if (e.key === "Escape") {
      e.stopPropagation();
      e.preventDefault();
      if (!list.hidden) shut();
      else if (input.value) { input.value = ""; typed = ""; }
      else input.blur();
    }
  });
  box = el("div", { class: "pp-search" }, el("label", { class: "sr", for: "people-input" }, "Search for people"),
    el("span", { class: "pp-ic", "aria-hidden": "true" }, icon("people")), input, list);
  return box;
}

/** Enter: the suggestion chosen, the first if none is (asked now if those shown aren't for what is typed), else the
 * address typed. */
async function pickNow(q) {
  if (!q) return;
  clearTimeout(timer);
  typed = q;
  if (suggFor !== q) await suggest();
  if (typed !== q) return;
  const pick = sugg[at_ >= 0 ? at_ : 0];
  if (pick) choose(pick);
  else if (EMAIL.test(q)) choose({ email: q.toLowerCase(), name: "" });
}

async function suggest() {
  const q = typed;
  if (!q) { shut(); return; }
  let got;
  try { got = (await get("people", { q })).people || []; } catch { got = []; }
  if (q !== typed) return;
  const low = q.toLowerCase();
  sugg = got.filter((p) => !S.accounts.some((a) => a.email.toLowerCase() === p.email));
  if (EMAIL.test(q) && !sugg.some((p) => p.email === low)) sugg.push({ email: low, name: "", typed: true });
  suggFor = q;
  at_ = sugg.length ? 0 : -1;
  drawSugg();
}

function drawSugg() {
  const input = $("people-input"), list = $("people-sugg");
  if (!input || !list) return;
  if (!sugg.length) {
    list.replaceChildren(el("div", { class: "pp-none" }, EMAIL.test(typed) ? "" : "No one met before by that name. Type their full address."));
    list.hidden = !typed;
    input.setAttribute("aria-expanded", String(!list.hidden));
    input.removeAttribute("aria-activedescendant");
    return;
  }
  list.replaceChildren(...sugg.map((p, i) => el("div", { id: `pp-o-${i}`, role: "option", class: "pp-opt", "aria-selected": String(i === at_),
    onmousedown: (e) => { e.preventDefault(); choose(p); } },
  el("span", { class: "pp-face", style: `--c:${COLORS[i % COLORS.length]}`, "aria-hidden": "true" }, (p.name || p.email)[0].toUpperCase()),
  el("span", { class: "pp-o-t" }, p.typed ? `Look up ${p.email}` : p.name || p.email, p.name && !p.typed ? el("span", { class: "pp-o-m" }, p.email) : null))));
  list.hidden = false;
  input.setAttribute("aria-expanded", "true");
  if (at_ >= 0) input.setAttribute("aria-activedescendant", `pp-o-${at_}`);
}

function shut() {
  const input = $("people-input"), list = $("people-sugg");
  sugg = [];
  suggFor = "";
  at_ = -1;
  if (list) { list.hidden = true; list.replaceChildren(); }
  if (input) { input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }
}

/** Someone picked: their calendar put on the grid for this session (or, kept already, its calendar shown). */
async function choose(p) {
  const input = $("people-input");
  if (input) input.value = "";
  typed = "";
  shut();
  const email = p.email.toLowerCase();
  const kept = S.calendars.find((c) => c.cal_id.toLowerCase() === email);
  if (kept) {
    if (!kept.shown) {
      try { await post("settings", { shown: { [kept.id]: true } }); } catch (err) { failed(err, "Couldn't show that calendar"); }
      await A.loadState();
      A.load();
    }
    toast(`${kept.name} is in your calendars`);
    return;
  }
  if (S.people.some((x) => x.email === email)) { toast(`${p.name || email} is shown already`); return; }
  const used = new Set([...S.people.map((x) => x.color), ...S.calendars.filter((c) => c.shown).map((c) => c.color)]);
  const color = COLORS.find((c) => !used.has(c)) || COLORS[S.people.length % COLORS.length];
  S.people.push({ email, name: p.name || email, color, access: "", loading: true, events: [], busy: [], account: "", error: "" });
  drawOthers();
  loadOverlay();
}

function drop(p) {
  S.people = S.people.filter((x) => x !== p);
  drawOthers();
  $("people-input")?.focus();
}

async function keepIt(p, btn) {
  btn.disabled = true;
  try {
    const r = await post("keep", { email: p.email, account: p.account || undefined });
    S.people = S.people.filter((x) => x !== p);
    toast(`${r.name || p.name}'s calendar is kept in ${accountName(p.account) || "your calendars"}`);
    await A.loadState();
    await A.load();
  } catch (err) {
    btn.disabled = false;
    failed(err, "Couldn't keep their calendar");
  }
}

const SAID = { busy: "Free/busy only", none: "Doesn't share their calendar with you" };

function personRow(p) {
  const reader = p.account ? `read with ${accountName(p.account)}${multi() && accountName(p.account) !== p.account ? ` (${p.account})` : ""}` : "";
  const sub = p.loading ? el("span", { class: "pp-sub" }, el("span", { class: "spin", "aria-hidden": "true" }), "Looking…")
    : p.access === "unknown" ? el("span", { class: "pp-sub err" }, p.error || "Couldn't read their calendar")
      : SAID[p.access] ? el("span", { class: `pp-sub${p.access === "none" ? " none" : ""}` }, SAID[p.access]) : null;
  const can = p.access === "full" || p.access === "busy";
  return el("div", { class: `pp-row${p.access === "none" ? " off" : ""}`, style: `--c:${p.color}`, title: [p.email, reader].filter(Boolean).join(" · "), "data-person": p.email },
    el("span", { class: `pp-dot${p.access === "busy" ? " hatch" : ""}`, "aria-hidden": "true" }),
    el("div", { class: "pp-who" }, el("span", { class: "pp-name" }, p.name || p.email), sub,
      p.error && p.access !== "unknown" ? el("span", { class: "pp-sub err" }, `Showing what was fetched before: ${p.error}`) : null),
    can ? el("button", { type: "button", class: "btn sm pp-keep", "data-k": `keep:${p.email}`, title: `Keep in ${accountName(p.account) || "your calendars"}, under Other calendars`,
      onclick: (e) => keepIt(p, e.currentTarget) }, "Keep") : null,
    el("button", { type: "button", class: "icon-btn sm pp-x", "aria-label": `Take ${p.name || p.email} off the calendar`, title: "Take off", "data-k": `drop:${p.email}`,
      onclick: () => drop(p) }, icon("x")));
}

/** What the side column shows under the mini month: the box, and the people looked up. */
export function peopleSide() {
  const parts = [searchBox()];
  if (S.people.length) parts.push(el("section", { class: "side-sec people", "aria-label": "People" }, el("h3", {}, "People"), ...S.people.map(personRow)));
  return parts;
}

// -- a calendar shared with the user: its menu, "Remove from list"

export function calMenu(c) {
  return el("button", { type: "button", class: "icon-btn sm cal-more", "aria-label": `Options for ${c.name}`, "aria-haspopup": "menu", title: "Options", "data-k": `more:${c.id}`,
    onclick: (e) => { e.preventDefault(); e.stopPropagation(); openCalMenu(c, e.currentTarget); } }, svg(MORE));
}

function openCalMenu(c, btn) {
  const menu = $("menu");
  const close = () => { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); document.removeEventListener("pointerdown", away, true); };
  const away = (e) => { if (!menu.contains(e.target) && e.target !== btn && !btn.contains(e.target)) close(); };
  menu.replaceChildren(el("button", { type: "button", role: "menuitem", onclick: () => { close(); confirmRemove(c, btn); } }, el("span", {}, "Remove from list")));
  menu.hidden = false;
  btn.setAttribute("aria-expanded", "true");
  const r = btn.getBoundingClientRect(), host = $("app").getBoundingClientRect();
  menu.style.top = `${r.bottom - host.top + 4}px`;
  menu.style.left = `${Math.max(8, Math.min(r.left - host.left, host.width - menu.offsetWidth - 8))}px`;
  menu.querySelector("button").focus();
  menu.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); btn.focus(); } };
  setTimeout(() => document.addEventListener("pointerdown", away, true), 0);
}

function confirmRemove(c, back) {
  const modal = $("modal");
  const finish = async (yes) => {
    modal.hidden = true;
    modal.replaceChildren();
    if (!yes) { back?.focus(); return; }
    try {
      await post("unsubscribe", { cal: c.id });
      toast(`Removed ${c.name} from your list`);
      await A.loadState();
      A.load();
    } catch (err) {
      failed(err, "Couldn't remove it");
    }
  };
  modal.replaceChildren(el("div", { class: "modal-in", role: "alertdialog", "aria-labelledby": "rmc-t" },
    el("h2", { id: "rmc-t" }, `Remove ${c.name} from your list?`),
    el("p", { class: "p-sub" }, `It leaves ${multi() ? `${accountName(c.account)}'s` : "your"} calendars, here and in Google Calendar. Nothing of theirs changes; you can add it again with Search for people.`),
    el("div", { class: "b-actions" },
      el("button", { type: "button", class: "btn", onclick: () => finish(false) }, "Cancel"),
      el("button", { type: "button", class: "btn primary danger", onclick: () => finish(true) }, "Remove"))));
  modal.hidden = false;
  modal.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); } };
  modal.querySelector(".btn.danger").focus();
}

// -- the popover of someone else's event or busy block

function row(name, ...kids) {
  return el("div", { class: "p-row" }, el("span", { class: "p-ic" }, icon(name)), el("div", { class: "p-val" }, ...kids));
}

export function openOther(o, anchor) {
  const pop = $("pop");
  A.closeBubble();
  S.pop = o;
  S.sel = o.id;
  S.popAnchor = anchor && anchor.dataset ? anchor.dataset.id : "";
  document.querySelectorAll("#view .ev-open").forEach((n) => n.classList.remove("ev-open"));
  if (anchor) anchor.classList.add("ev-open");
  const x = o.other;
  const whose = x.name || x.email || "Someone";
  const body = [el("div", { class: "p-head" }, el("span", { class: `p-swatch${x.kind === "busy" ? " hatch" : ""}`, style: `--c:${o.color}` }),
    el("div", {}, el("h2", { class: "p-title" }, x.kind === "busy" ? "Busy" : o.title || "(No title)"), el("div", { class: "p-when" }, whenText(o))))];
  if (x.kind === "busy") {
    body.push(row("busy", el("span", { class: "p-strong" }, whose), el("span", { class: "p-sub" }, " · only free/busy is shared")));
  } else {
    if (o.video) body.push(row("video", el("a", { href: o.video.url, target: "_blank", rel: "noopener noreferrer" }, `Join with ${o.video.label}`)));
    if (o.location) body.push(row("pin", o.location));
    const guests = (o.attendees || []).filter((a) => !a.resource);
    if (guests.length) body.push(row("people", el("div", { class: "p-strong" }, `${guests.length} guest${guests.length === 1 ? "" : "s"}`),
      el("div", { class: "p-sub" }, guests.slice(0, 6).map((a) => a.name || a.email).join(", ") + (guests.length > 6 ? `, +${guests.length - 6}` : ""))));
    if (o.description) body.push(row("text", el("div", { class: "p-desc" }, richText(o.description))));
    body.push(row("cal", el("span", {}, `${whose}'s calendar`), el("span", { class: "p-sub" }, " · read only")));
  }
  if (multi() && x.account) body.push(el("div", { class: "p-sub p-reader" }, `Seen through ${accountName(x.account)}`));
  const find = x.email && x.email.includes("@") ? el("button", { type: "button", class: "btn", onclick: () => {
    A.closePop();
    A.openEditor({ fresh: { day: dayOf(o.start, S.tz), tab: "find", attendees: [x.email] } });
  } }, "Find a time with them") : null;
  if (find) body.push(el("div", { class: "p-actions" }, find));
  // "Tell the agent", about this time: the slot, with whose busy time or event it is (never the user's own)
  const tell = o.all_day ? null : tellBox({ slot: { start: o.start, end: o.end, all_day: false, other: whose, other_kind: x.kind === "busy" ? "busy" : "event" } });
  if (tell) body.push(tell);
  pop.replaceChildren(el("div", { class: "p-tools" }, el("button", { type: "button", class: "icon-btn", "aria-label": "Close", title: "Close", onclick: () => A.closePop() }, icon("x"))),
    el("div", { class: "p-body" }, ...body));
  pop.hidden = false;
  pop.setAttribute("aria-label", x.kind === "busy" ? `Busy, ${whose}` : o.title || "Event");
  place(pop, anchor);
  pop.tabIndex = -1;
  pop.focus({ preventScroll: true });
}

Object.assign(A, { loadOverlay, fetchOverlay, drawnWithGrid, drawOthers, overlay, peopleSide, calMenu, openOther });
