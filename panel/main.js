// The Calendar panel: Google Calendar's views, events and editor, on the app's backend (galaxia_calendar/backend.py),
// with AI done by agents that propose and never write. It connects with the panel kit (Galaxia.connect()), reads the
// backend's routes (galaxia.request), and follows what the backend tells it (ui.onMessage). Keys act only when focus
// isn't in a text field; Esc and ⌘ keys it doesn't use go on to the page.
import { A, G, S, $, at, failed, get, icon, keep, mark, now, post, toast, today } from "./state.js";
import { addDays, dayOf } from "./tz.js";
import { eff, render, span, step, tickNow } from "./grid.js";
import "./pop.js";
import "./editor.js";
import "./ai.js";
import "./people.js";
import { drawBar, drawSide, openPalette, openSettings, openViewMenu, toggleSide } from "./side.js";

const galaxia = await Galaxia.connect();
G.galaxia = galaxia;
A.galaxia = () => galaxia;
S.view = keep.get("view", "week");

// -- what the panel loads

/** Settings heard (a route's answer, or the backend telling every panel): kept unless older than those held -- a
 * change's telling may come after the answer to the next change -> whether they were taken. */
export function takeSettings(s) {
  if (!s || (S.settings && (s._v || 0) < (S.settings._v || 0))) return false;
  S.settings = s;
  return true;
}

let loading = 0, stating = 0;
const OTHERS_WAIT = 150;     // ms the grid waits at most for others' calendars, so they don't move it a moment later
export async function loadState() {
  const mine = ++stating;
  try {
    const st = await get("state");
    if (mine !== stating) return;                     // (a later one asked: its answer, not this older one, is drawn)
    S.setup = st.setup;
    takeSettings(st.settings);
    S.accounts = st.accounts || [];
    const cals = (list) => JSON.stringify((list || []).map((x) => [x.id, x.shown, x.color]));
    const redraw = cals(S.calendars) !== cals(st.calendars);
    S.calendars = st.calendars;
    S.defaultCal = st.default_cal || "";
    S.tz = st.tz || "UTC";
    S.skew = Math.round(st.now * 1000 - Date.now());
    S.asks = st.asks;
    S.proposals = st.proposals;
    S.invitations = st.invitations;
    S.attached = st.attached;
    S.agent = st.agent;
    if (!S.date) S.date = today();
    A.drawSetup();
    A.drawBanner();
    drawSide();
    A.drawTray();
    A.drawBrief();
    A.drawSettings();
    drawBar();
    if (redraw && S.range) render();                 // (another account's calendars: the events drawn are filtered by them)
    staleLater();
  } catch (err) {
    failed(err, "Couldn't reach Calendar's backend");
  }
}

/** An ask of the Calendar agent still working shows "No answer yet" once its time is up, though nothing else told the
 * panel: the state read again then, so nothing stays "working" for ever. */
let staleTimer = 0;
function staleLater() {
  clearTimeout(staleTimer);
  const due = S.asks.filter((a) => a.status === "waiting" && !a.stale && a.stale_at).map((a) => a.stale_at * 1000 - now());
  if (!due.length) return;
  staleTimer = setTimeout(() => loadState().then(() => { render(); A.refreshPop(); A.loadBrief(); }), Math.max(1000, Math.min(...due) + 500));
}

export async function load() {
  if (!S.date) return;
  const v = eff();
  const [a, n] = v === "schedule" ? [S.date, S.scheduleDays || 35] : span();
  const start = at(a, 0), end = at(addDays(a, n), 0);
  const mine = ++loading;
  S.loading = true;
  $("view").setAttribute("aria-busy", "true");
  const others = A.fetchOverlay ? A.fetchOverlay(start, end) : null;   // (others' calendars: asked alongside)
  try {
    const r = await get("events", { start, end });
    if (mine !== loading) return;
    S.events = r.events;
    S.prep = new Set(r.prep);
    S.range = [start, end];
  } catch (err) {
    if (mine === loading) failed(err, "Couldn't load events");
  } finally {
    if (mine === loading) { S.loading = false; $("view").removeAttribute("aria-busy"); }
  }
  if (others) await Promise.race([others, new Promise((ok) => setTimeout(ok, OTHERS_WAIT))]);
  if (mine !== loading) return;
  render();                                          // (others drawn with the grid if they came quickly)
  if (A.drawnWithGrid) A.drawnWithGrid();
  A.refreshPop();
  if (others) others.then((latest) => { if (latest) A.drawOthers(); });     // (else when they come)
  if (S.mode === "compact") loadUpcoming();
}

async function loadUpcoming() {
  const n = now();
  try {
    S.upcoming = (await get("events", { start: n - 3600000, end: n + 2 * 86400000 })).events;
  } catch { S.upcoming = []; }
  A.drawCompact();
}

export function renderAll() {
  drawBar();
  drawSide();
  render();
  A.drawTray();
  A.drawBrief();
  A.drawSettings();
}

// -- where the panel is

export async function go(day, view) {
  if (view) { S.view = view; keep.set("view", view); }
  S.date = day;
  S.search = null;
  $("search").hidden = true;
  $("quick").hidden = false;
  S.scheduleScrolled = false;
  A.closePop();
  A.closeBubble();
  drawBar();
  drawSide();
  render();
  viewChanged();
  A.loadBrief();
  await load();
}

function setView(v) {
  S.scheduleDays = 35;
  go(S.date || today(), v);
}

let viewTimer = 0;
function viewChanged() {
  clearTimeout(viewTimer);
  viewTimer = setTimeout(() => {
    const [a, n] = span();
    post("view", { view: S.search ? "search" : eff(), date: S.date, start: at(a, 0), end: at(addDays(a, n), 0),
      event: S.pop && S.pop.id && !String(S.pop.id).startsWith("ghost:") ? S.pop.id : "" }).catch(() => {});
  }, 300);
}

async function openFound(o) {
  S.search = null;
  $("search").hidden = true;
  $("quick").hidden = false;
  const day = o.all_day ? o.day0 : dayOf(o.start, S.tz);
  await go(day, eff() === "month" || eff() === "schedule" ? "week" : null);
  const node = document.querySelector(`#view [data-id="${CSS.escape(o.id)}"]`);
  const fresh = S.events.find((x) => x.id === o.id) || o;
  if (node) node.scrollIntoView({ block: "center" });
  A.openPop(fresh, node);
}

async function openEventById(id) {
  try {
    const r = await get("event", { id });
    await openFound(r.event);
  } catch (err) {
    failed(err, "Couldn't open that event");
  }
}

// -- search

function openSearch() {
  A.closeAll();
  $("quick").hidden = true;
  $("search").hidden = false;
  S.search = { q: "", results: null };
  drawBar();
  render();
  A.drawBrief();
  $("search-input").focus();
}

function closeSearch() {
  if (!S.search) return false;
  const inside = $("search").contains(document.activeElement);
  S.search = null;
  $("search").hidden = true;
  $("quick").hidden = false;
  $("search-input").value = "";
  drawBar();
  render();
  A.loadBrief();
  if (inside) $("search-btn").focus({ preventScroll: true });   // (back to the button that opens it, not to nothing)
  return true;
}

$("search").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("search-input").value.trim();
  S.search = { q, results: null };
  render();
  if (!q) return;
  try {
    const r = await get("search", { q });
    if (S.search && S.search.q === q) { S.search.results = r.events; render(); }
  } catch (err) { failed(err, "Couldn't search"); }
});
$("search-input").addEventListener("keydown", (e) => {
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeSearch(); }
});

// -- the bar's controls

$("menu-btn").append(icon("menu"));
$("prev").append(icon("left"));
$("next").append(icon("right"));
$("search-btn").append(icon("search"));
$("settings-btn").append(icon("gear"));
$("quick-btn").append(icon("plus"));
$("view-btn").append(icon("caret"));
document.querySelector(".quick-icon").append(mark(16));
document.querySelector(".brand-mark").append(icon("logo"));
$("menu-btn").onclick = toggleSide;
$("today-btn").onclick = () => go(today());
$("prev").onclick = () => go(step(-1));
$("next").onclick = () => go(step(1));
$("search-btn").onclick = () => (S.search ? closeSearch() : openSearch());
$("settings-btn").onclick = openSettings;
$("view-btn").onclick = openViewMenu;
$("quick-btn").onclick = () => focusQuick();
$("quick").addEventListener("submit", (e) => { e.preventDefault(); A.quickAdd($("quick-input").value); });
$("quick-input").addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("quick-input").value) { e.preventDefault(); e.stopPropagation(); $("quick-input").value = ""; }
  else if (e.key === "Escape") { $("quick-input").blur(); if (narrow_()) $("app").classList.remove("quick-open"); }
});
const narrow_ = () => S.width < 640;

function focusQuick() {
  $("app").classList.add("quick-open");
  $("quick").hidden = false;
  $("quick-input").focus();
}

// -- keys: only when focus isn't in a text field; what the panel doesn't use goes on to the page

const typing = (t) => t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));

function selected() {
  const id = (S.pop && S.pop.id) || S.sel;
  return id ? S.events.find((o) => o.id === id) || null : null;
}

function editSelected() {
  const o = selected();
  if (o && o.can_edit) A.openEditor({ occ: o });
  else if (o) toast("You can't edit this event");
}

function deleteSelected() {
  const o = selected();
  if (o && o.writable) A.remove(o);
}

function closeAll() {
  A.closeBubble();
  A.closePop();
  $("menu").hidden = true;
}

/** Esc: the topmost thing open closed -> whether there was one. */
function closeTop() {
  if (!$("palette").hidden) { $("palette").hidden = true; return true; }
  if (!$("modal").hidden) return false;
  if (!$("menu").hidden) { $("menu").hidden = true; return true; }
  if (A.closeBubble()) return true;
  if (A.closePop()) return true;
  if (A.closeEditor()) return true;
  if (A.closeSettings()) return true;
  if (closeSearch()) return true;
  if (narrow_() && S.sideNarrow) { toggleSide(); return true; }
  return false;
}

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
    e.preventDefault();
    openPalette();
    return;
  }
  if (e.key === "Escape") {
    if (closeTop()) e.preventDefault();
    return;                                         // nothing to close: on to the page
  }
  if (e.metaKey || e.ctrlKey || e.altKey || typing(e.target) || e.isComposing) return;
  if (!$("editor").hidden || !$("settings").hidden || !$("palette").hidden || !$("modal").hidden) return;
  const k = e.key;
  const keys = {
    d: () => setView("day"), w: () => setView("week"), m: () => setView("month"), a: () => setView("schedule"), x: () => setView("3day"),
    t: () => go(today()), j: () => go(step(1)), k: () => go(step(-1)), ArrowRight: () => go(step(1)), ArrowLeft: () => go(step(-1)),
    n: () => go(step(1)), p: () => go(step(-1)),
    c: () => A.openEditor({ fresh: { day: S.date } }), e: editSelected, Delete: deleteSelected, Backspace: deleteSelected,
    "/": openSearch, q: focusQuick, f: () => A.openEditor({ fresh: { day: S.date, tab: "find" } }),
    b: () => A.briefToday(), "?": openPalette,
  };
  const fn = keys[k.length === 1 ? k.toLowerCase() : k];
  if (!fn) return;
  if ((k === "ArrowRight" || k === "ArrowLeft") && document.activeElement && document.activeElement.closest(".seg, .tabs, .mini")) return;
  e.preventDefault();
  fn();
});

document.addEventListener("pointerdown", (e) => {
  const pop = $("pop"), bub = $("bubble");
  if (!pop.hidden && !pop.contains(e.target) && !e.target.closest("#view .ev, #view .mev, #view .s-ev, #modal")) A.closePop();
  if (!bub.hidden && !bub.contains(e.target) && !e.target.closest("#modal")) A.closeBubble();
});

// -- what the backend tells the panel

galaxia.ui.onMessage((m) => {
  if (!m || typeof m !== "object") return;
  if (m.kind === "status") {
    const was = S.setup && S.setup.status;
    S.setup = m.setup;
    if (m.accounts) S.accounts = m.accounts;
    A.drawSetup(); A.drawBanner(); A.drawSettings(); drawSide();
    if (m.setup.status === "connected" && was !== "connected") loadState().then(load);
  } else if (m.kind === "accounts") loadState().then(load);
  else if (m.kind === "synced") { if (S.setup) S.setup.last_sync = m.at; if (m.changed) { loadState(); load(); } }
  else if (m.kind === "changed") { load(); loadState(); }
  else if (m.kind === "settings") { if (takeSettings(m.settings)) { renderAll(); load(); A.loadBrief(); } }   // (the day's brief: another zone, AI on or off)
  else if (m.kind === "asks" || m.kind === "proposals") loadState().then(() => { render(); A.refreshPop(); A.loadBrief(); });
  else if (m.kind === "note") {
    if (String(m.key).startsWith("brief:")) { loadState().then(() => A.loadBrief()); }
    else { loadState(); load(); }
  } else if (m.kind === "agents") S.attached = m.attached;
  else if (m.kind === "others") A.loadOverlay();      // (busy times of others fetched again)
  else if (m.kind === "failed") { toast(`Couldn't ${m.what}: ${m.message}`); load(); }
});

galaxia.links.onOpen(async (form, values) => {
  if (form === "event/<id>") return openEventById(values.id);
  if (form === "day/<day>" && /^\d{4}-\d{2}-\d{2}$/.test(values.day)) return go(values.day, "day");
  if (form === "week/<day>" && /^\d{4}-\d{2}-\d{2}$/.test(values.day)) return go(values.day, "week");
});

galaxia.notices.onOpen(async (where) => {
  post("notified", { where: where || {} }).catch(() => {});
  if (where && where.event) return openEventById(where.event);
  if (where && where.day) return go(where.day, S.view === "month" || S.view === "schedule" ? "day" : null);
  if (where && where.signin) return A.openSettings();        // a sign-in lapsed: its "Sign in again" there (and the banner)
});

// -- the compact (minimized) form

galaxia.ui.mode((mode) => {
  S.mode = mode;
  const compact = mode === "compact";
  document.body.classList.toggle("is-compact", compact);
  $("compact").hidden = !compact;
  if (compact) { loadUpcoming(); galaxia.ui.compactHeight(40).catch(() => {}); }
});

// -- size: a narrow panel draws 3 days for a week, and the side column over the grid

new ResizeObserver(() => {
  const w = $("app").clientWidth;
  const was = S.width < 640;
  S.width = w;
  if (was !== (w < 640)) { S.sideNarrow = false; drawBar(); drawSide(); render(); load(); }
  else if (eff() === "month") render();
}).observe($("app"));

Object.assign(A, {
  load, loadState, renderAll, takeSettings, go, setView, step: (d) => go(step(d)), viewChanged, openFound, openSearch, closeAll, focusQuick, editSelected, deleteSelected,
  span: () => span(),
  defaultCalendar: () => (S.calendars.some((c) => c.id === S.defaultCal && c.writable) ? S.defaultCal : "") ||
    (S.calendars.find((c) => c.primary && c.writable) || S.calendars.find((c) => c.writable) || {}).id || "",
  defaultColor: () => (S.calendars.find((c) => c.id === A.defaultCalendar()) || {}).color || "#039be5",
});

// -- start: the state, then the range shown; the time line kept up each minute, the data each few minutes

S.width = $("app").clientWidth || 1200;
await loadState();
S.date = today();
drawBar();
drawSide();
render();
A.loadBrief();
await load();
viewChanged();
setInterval(() => { tickNow(); if (S.mode === "compact") A.drawCompact(); }, 30000);
setInterval(() => { if (!document.hidden) load(); }, 5 * 60000);
$("app").classList.add("ready");
