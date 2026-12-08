// What the panel's modules share: the panel kit's `galaxia` (G), what the panel holds (S), the actions each module
// adds (A), and small helpers. Every text a user, an agent or Google wrote is drawn as text (el's children), never as
// markup.
import { dayOf, minutesOf, zoned } from "./tz.js";

export const S = {
  setup: null, settings: {}, accounts: [], calendars: [], defaultCal: "", tz: "UTC", skew: 0, asks: [], proposals: [],
  invitations: [], attached: [], agent: {}, connected: false,
  view: "week", date: "", events: [], prep: new Set(), range: null, loading: false,
  pop: null, sel: "", search: null, brief: null, width: 1200, mode: "whole",
  pending: new Map(),     // optimistic changes not yet confirmed: id -> {start, end, day0, day1, all_day} | {gone}
};
export const A = {};       // actions, added by the modules: render, load, openPop, closePop, openEditor, go, ...
export const G = { galaxia: null };

export const el = (...a) => window.agKit.el(...a);
export const $ = (id) => document.getElementById(id);

export const get = (path, query) => G.galaxia.request(query ? `${path}?${new URLSearchParams(query)}` : path);
export const post = (path, body) => G.galaxia.request(path, body || {});

export const keep = {
  get(k, d) {
    try { const v = localStorage.getItem(`calendar:${k}`); return v === null ? d : JSON.parse(v); } catch { return d; }
  },
  set(k, v) { try { localStorage.setItem(`calendar:${k}`, JSON.stringify(v)); } catch { /* storage off */ } },
};

/** Now, on the backend's clock (a test platform's may be held behind the computer's). */
export const now = () => Date.now() + S.skew;
export const today = () => dayOf(now(), S.tz);
export const nowMinutes = () => minutesOf(now(), S.tz);
export const at = (day, minutes) => zoned(day, minutes, S.tz);

export const SVG = {
  menu: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
  left: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 6l-6 6 6 6"/></svg>',
  right: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9.5 6l6 6-6 6"/></svg>',
  search: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/></svg>',
  gear: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"/></svg>',
  x: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  pen: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M4 20h4l10.5-10.5-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>',
  trash: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13"/></svg>',
  mail: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="3.5" y="5.5" width="17" height="13" rx="2"/><path d="M4 7l8 6 8-6"/></svg>',
  copy: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 00-2-2H6a2 2 0 00-2 2v8a2 2 0 002 2h2"/></svg>',
  clock: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>',
  pin: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M12 21s-6.5-6.2-6.5-11a6.5 6.5 0 0113 0c0 4.8-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/></svg>',
  people: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="9" cy="8.5" r="3.2"/><path d="M3.5 19c.7-3.3 2.9-5 5.5-5s4.8 1.7 5.5 5"/><path d="M15.5 5.6a3 3 0 010 5.8M17.3 14.3c1.6.6 2.7 2.1 3.2 4.7"/></svg>',
  text: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 6h16M4 10h16M4 14h10M4 18h12"/></svg>',
  bell: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M6 16.5V11a6 6 0 0112 0v5.5l1.5 1.5h-15z"/><path d="M10 20.5a2 2 0 004 0" stroke-linecap="round"/></svg>',
  cal: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="4" y="5.5" width="16" height="14.5" rx="2"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4" stroke-linecap="round"/></svg>',
  logo: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="12" fill="#0891B2"/><g fill="none" stroke="#fff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="7" width="12" height="11" rx="1.8"/><path d="M6 10.4h12M9.4 5.6v2.6M14.6 5.6v2.6"/></g><g fill="#fff"><circle cx="9.2" cy="13.2" r=".85"/><circle cx="12" cy="13.2" r=".85"/><circle cx="14.8" cy="13.2" r=".85"/><circle cx="9.2" cy="15.8" r=".85"/><circle cx="12" cy="15.8" r=".85"/><circle cx="14.8" cy="15.8" r=".85"/></g></svg>', // the app's mark (mark.svg)
  video: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="3.5" y="6.5" width="12" height="11" rx="2"/><path d="M15.5 10.5l5-3v9l-5-3z"/></svg>',
  repeat: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3l3 3-3 3"/><path d="M4 11V9a3 3 0 013-3h13M7 21l-3-3 3-3"/><path d="M20 13v2a3 3 0 01-3 3H4"/></svg>',
  check: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
  q: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M9.2 9a3 3 0 115 2.2c-.9.7-2.2 1.3-2.2 2.8"/><circle cx="12" cy="18" r=".6" fill="currentColor"/></svg>',
  caret: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10l5 5 5-5"/></svg>',
  plus: '<svg width="22" height="22" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
  lock: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V8a4 4 0 018 0v2.5"/></svg>',
  globe: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.5 2.6 2.5 14.4 0 17M12 3.5c-2.5 2.6-2.5 14.4 0 17"/></svg>',
  busy: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="4" y="5" width="16" height="15" rx="2"/><path d="M8 3v4M16 3v4M4 10h16"/><rect x="8" y="13" width="4" height="4" rx=".8" fill="currentColor" stroke="none"/></svg>',
  palette: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 3.5a8.5 8.5 0 100 17c1.3 0 1.8-.8 1.8-1.6 0-1.3-1.4-1.8-.6-2.9.6-.8 2-.6 3.6-.6 2.3 0 3.7-1.6 3.7-3.6 0-4.6-3.8-8.3-8.5-8.3z"/><circle cx="7.5" cy="11" r="1.1" fill="currentColor"/><circle cx="10" cy="7.5" r="1.1" fill="currentColor"/><circle cx="14.5" cy="7.5" r="1.1" fill="currentColor"/></svg>',
  undo: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 7L4 12l5 5"/><path d="M4 12h10a6 6 0 010 12h-1"/></svg>',
};

/** Galaxia's mark, where AI is shown: its own picture, at the size of the line it sits in (never recoloured). */
export function mark(size = 16, cls = "") {
  return el("img", { src: "galaxia.svg", class: `gx${cls ? ` ${cls}` : ""}`, width: String(size), height: String(size),
    alt: "", "aria-hidden": "true", draggable: "false" });
}

export function icon(name, cls) {
  const t = document.createElement("template");
  t.innerHTML = SVG[name];
  const s = t.content.firstChild;
  s.setAttribute("aria-hidden", "true");
  s.setAttribute("focusable", "false");
  if (cls) s.setAttribute("class", cls);
  return s;
}

/** `box` drawn again by `draw()` with the keyboard's focus kept: the control focused before (by its data-k, else its
 * place among the box's controls) focused again after, so a change made by keyboard doesn't drop the focus. */
export function keepFocus(box, draw) {
  const was = document.activeElement;
  let key = null, at_ = -1;
  if (was && box.contains(was) && was !== box) {
    key = was.dataset ? was.dataset.k || null : null;
    at_ = [...box.querySelectorAll(FOCUSABLE)].indexOf(was);
  }
  draw();
  if (key === null && at_ < 0) return;
  const back = (key !== null && box.querySelector(`[data-k="${CSS.escape(key)}"]`)) || box.querySelectorAll(FOCUSABLE)[at_];
  if (back && back !== document.activeElement) back.focus({ preventScroll: true });
}
const FOCUSABLE = "button, input, select, textarea, a[href], [tabindex]";

/** A short message at the bottom, said by screen readers (aria-live), with an action such as Undo. */
export function toast(text, action, fn, ms = 6000) {
  const box = $("toasts");
  const t = el("div", { class: "toast", role: "status" }, el("span", { class: "toast-text" }, text),
    action ? el("button", { type: "button", class: "toast-act", onclick: () => { t.remove(); fn(); } }, action) : null,
    el("button", { type: "button", class: "toast-x", "aria-label": "Dismiss", onclick: () => t.remove() }, icon("x")));
  box.replaceChildren(t);
  setTimeout(() => t.remove(), ms);
  return t;
}

export function failed(err, what) {
  const why = (err && (err.message || String(err))) || "something went wrong";
  toast(`${what}: ${why}`);
}

/** Text with its links made links (http, https, mailto only); everything else drawn as text. An event's description
 * from Google may be HTML: read as text first (DOMParser runs no scripts), its line breaks kept. */
export function richText(text) {
  let plain = String(text || "");
  if (/<[a-z][\s\S]*>/i.test(plain)) {
    const doc = new DOMParser().parseFromString(plain.replace(/<br\s*\/?>/gi, "\n").replace(/<\/(p|div|li)>/gi, "\n"), "text/html");
    for (const a of doc.querySelectorAll("a[href]")) {
      const href = a.getAttribute("href") || "";
      if (/^(https?:|mailto:)/i.test(href) && !a.textContent.includes(href)) a.textContent = `${a.textContent} (${href})`;
    }
    plain = doc.body.textContent || "";
  }
  const frag = document.createDocumentFragment();
  const re = /\b(https?:\/\/[^\s<>"')]+[^\s<>"'),.;:!?]|mailto:[^\s<>"')]+)/gi;
  let last = 0, m;
  while ((m = re.exec(plain))) {
    if (m.index > last) frag.append(plain.slice(last, m.index));
    frag.append(el("a", { href: m[0], target: "_blank", rel: "noopener noreferrer" }, m[0].replace(/^mailto:/i, "")));
    last = m.index + m[0].length;
  }
  frag.append(plain.slice(last).replace(/\n{3,}/g, "\n\n"));
  return frag;
}

export function initials(name) {
  const p = String(name || "?").replace(/@.*/, "").split(/[\s._-]+/).filter(Boolean);
  return ((p[0] || "?")[0] + (p.length > 1 ? p[p.length - 1][0] : "")).toUpperCase();
}

export function hue(s) {
  let h = 7;
  for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return h % 360;
}

export function calendarOf(id) {
  return S.calendars.find((c) => c.id === id) || null;
}

/** An account by its address. */
export function accountOf(email) {
  return S.accounts.find((a) => a.email === email) || null;
}

/** Whether the user has two or more accounts (then what is shown names each event's account). */
export const multi = () => S.accounts.length > 1;

/** An account's name, as the user set it, else its address. */
export const accountName = (email) => (accountOf(email) || {}).said || email || "";

/** Whether the panel is narrow (a 3-day week, the side column over the grid). */
export const narrow = () => S.width < 640;
