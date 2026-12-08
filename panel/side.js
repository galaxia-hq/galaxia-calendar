// Around the views: the bar (Today, previous/next, the title, the view menu), the side column (Create, a mini
// month, invitations, finding a time with someone, the calendars with their colours, grouped by account), the
// command palette, the settings (the accounts among them), the setup screen (signing in with the user's own Google
// OAuth client) and the connection's banner, which names an account that can't sync while the others do.
import { A, S, $, el, failed, icon, keep, keepFocus, multi, narrow, post, richText, toast, today } from "./state.js";
import { addDays, addMonths, dayLabel, monthGrid, startOfMonth } from "./tz.js";
import { eff, title as viewTitle } from "./grid.js";
import { whenText } from "./pop.js";

export const VIEWS = [["day", "Day", "D"], ["week", "Week", "W"], ["month", "Month", "M"], ["schedule", "Schedule", "A"], ["3day", "3 days", "X"]];

// -- the bar

export function drawBar() {
  $("title").textContent = S.search ? "Search" : viewTitle();
  const v = eff();
  $("view-name").textContent = (VIEWS.find((x) => x[0] === v) || VIEWS[1])[1];
  $("menu-btn").setAttribute("aria-expanded", String(sideOpen()));
  $("app").classList.toggle("side-closed", !sideOpen());
  $("app").classList.toggle("narrow", narrow());
}

export function openViewMenu() {
  const menu = $("menu");
  const btn = $("view-btn");
  const close = () => { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); document.removeEventListener("pointerdown", away, true); };
  const away = (e) => { if (!menu.contains(e.target) && e.target !== btn && !btn.contains(e.target)) close(); };
  menu.replaceChildren(...VIEWS.map(([k, t, key]) => el("button", { type: "button", role: "menuitemradio", "aria-checked": String(S.view === k),
    onclick: () => { close(); A.setView(k); } }, el("span", {}, t), el("kbd", {}, key))));
  menu.hidden = false;
  btn.setAttribute("aria-expanded", "true");
  const r = btn.getBoundingClientRect(), host = $("app").getBoundingClientRect();
  menu.style.top = `${r.bottom - host.top + 4}px`;
  menu.style.left = `${Math.max(8, Math.min(r.right - host.left - menu.offsetWidth, host.width - menu.offsetWidth - 8))}px`;
  menu.querySelector('[aria-checked="true"]')?.focus();
  menu.onkeydown = (e) => {
    const items = [...menu.querySelectorAll("button")];
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); btn.focus(); }
  };
  setTimeout(() => document.addEventListener("pointerdown", away, true), 0);
}

// -- the side column

export const sideOpen = () => (narrow() ? !!S.sideNarrow : keep.get("side", true));

export function toggleSide() {
  if (narrow()) S.sideNarrow = !S.sideNarrow;
  else keep.set("side", !keep.get("side", true));
  drawBar();
  drawSide();
  A.renderView();
}

export function drawSide() {
  const box = $("side");
  if (!sideOpen()) { box.hidden = true; return; }
  box.hidden = false;
  keepFocus(box, () => drawSideIn(box));
}

function drawSideIn(box) {
  const create = el("button", { type: "button", class: "create", onclick: () => A.openEditor({ fresh: { day: S.date } }), title: "Create (c)" },
    el("span", { class: "create-plus" }, icon("plus")), "Create");
  const parts = [create, miniMonth(), ...(A.peopleSide ? A.peopleSide() : [])];
  if (S.invitations.length) {
    parts.push(el("section", { class: "side-sec" }, el("h3", {}, "Invitations", el("span", { class: "count" }, String(S.invitations.length))),
      ...S.invitations.slice(0, 5).map((o) => el("div", { class: "invite" },
        el("button", { type: "button", class: "invite-t", onclick: () => A.openFound(o) }, o.title || "(No title)"),
        el("div", { class: "p-sub" }, whenText(o)),
        el("div", { class: "p-sub" }, `From ${o.organizer.name || o.organizer.email}`),
        el("div", { class: "seg sm", role: "group", "aria-label": `Answer ${o.title}` },
          ...[["accepted", "Yes"], ["declined", "No"], ["tentative", "Maybe"]].map(([v, t]) =>
            el("button", { type: "button", onclick: () => A.rsvp(o, v) }, t)))))));
  }
  const meet = el("form", { class: "meet", onsubmit: (e) => {
    e.preventDefault();
    const v = e.target.elements[0].value.trim();
    if (!v) return;
    if (/@/.test(v) || !S.settings.ai_find_time) A.openEditor({ fresh: { day: S.date, tab: "find", attendees: v.split(/[,;\s]+/).filter((x) => x.includes("@")) } });
    else A.findTimeAI(v);
    e.target.reset();
  } }, el("label", { class: "sr", for: "meet-input" }, "Meet with: an address, or ask AI to find a time"),
  el("span", { class: "meet-ic" }, icon("people")),
  el("input", { id: "meet-input", type: "text", placeholder: S.settings.ai_find_time ? "Find a time: 30 min with Maya…" : "Meet with… (email)" }));
  parts.push(meet);
  parts.push(el("section", { class: "side-sec cals" }, el("h3", {}, "My calendars"), ...accountGroups()));
  if (narrow()) parts.push(el("button", { type: "button", class: "btn side-set", onclick: () => { S.sideNarrow = false; drawBar(); drawSide(); openSettings(); } },
    el("span", {}, "Settings")));
  box.replaceChildren(...parts);
}

/** The calendars, each account a foldable header (its colour, its name and address, its state if it can't sync)
 * with its calendars under it. */
function accountGroups() {
  return S.accounts.map((a) => {
    const cals = S.calendars.filter((c) => c.account === a.email);
    const folded = keep.get(`fold:${a.email}`, false);
    const id = `acct-${a.email.replace(/[^a-z0-9]/gi, "-")}`;
    const trouble = a.status !== "connected" && a.status !== "connecting";
    const head = el("button", { type: "button", class: "acct-head", "aria-expanded": String(!folded), "aria-controls": id, "data-k": `acct:${a.email}`,
      title: a.email, onclick: () => { keep.set(`fold:${a.email}`, !folded); drawSide(); } },
    el("span", { class: "acct-caret", "aria-hidden": "true" }, icon("caret")),
    el("span", { class: "acct-dot", style: `--c:${a.color}`, "aria-hidden": "true" }),
    el("span", { class: "acct-names" },
      a.label ? el("span", { class: "acct-label" }, a.label) : null,
      el("span", { class: a.label ? "acct-mail" : "acct-label" }, a.pending ? "Connecting a new account…" : a.email)),
    trouble ? el("span", { class: `acct-state ${a.status}`, title: a.error || "" }, STATE_WORDS[a.status] || a.status) : null);
    const own = cals.filter((c) => c.own || c.primary), others = cals.filter((c) => !(c.own || c.primary));
    const list = el("div", { class: "acct-cals", id, hidden: folded },
      ...(cals.length ? [...own.map(calRow), ...(others.length ? [el("div", { class: "cal-sub" }, "Other calendars"), ...others.map(calRow)] : [])]
        : [el("div", { class: "p-sub acct-none" }, a.status === "connected" ? "No calendars" : "Not synced yet")]));
    return el("div", { class: "acct", "data-account": a.email }, head, list);
  });
}

const STATE_WORDS = { offline: "Offline", expired: "Sign in again", error: "Can't sync", off: "Off" };

function calRow(c) {
  return el("label", { class: "calrow", style: `--c:${c.color}` },
    el("input", { type: "checkbox", checked: c.shown, "data-k": `cal:${c.id}`, onchange: (e) => setShown(c, e.target.checked) }),
    el("span", { class: "cal-box", "aria-hidden": "true" }, icon("check")),
    el("span", { class: "cal-name" }, c.name),
    c.busy_only ? el("span", { class: "cal-ro", title: "Only free/busy is shared", "aria-label": "Free/busy only" }, icon("busy"))
      : !c.writable ? el("span", { class: "cal-ro", title: "Read only", "aria-label": "Read only" }, icon("lock")) : null,
    c.removable && A.calMenu ? A.calMenu(c) : null);
}

async function setShown(c, on) {
  c.shown = on;
  A.renderView();
  try {
    await post("settings", { shown: { [c.id]: on } });
    A.load();
  } catch (err) {
    c.shown = !on;
    A.renderView();
    drawSide();
    failed(err, "Couldn't change that");
  }
}

function miniMonth() {
  const at_ = S.mini || S.date;
  const [first, n] = monthGrid(at_, S.settings.week_start || 0);
  const t = today(), month = at_.slice(0, 7);
  const [a, len] = A.span();
  const inView = (d) => d >= a && d < addDays(a, len);
  const head = el("div", { class: "mm-head" },
    el("span", { class: "mm-t" }, dayLabel(at_, { month: "long", year: "numeric" })),
    el("button", { type: "button", class: "icon-btn sm", "aria-label": "Previous month", onclick: () => { S.mini = addMonths(startOfMonth(at_), -1); drawSide(); } }, icon("left")),
    el("button", { type: "button", class: "icon-btn sm", "aria-label": "Next month", onclick: () => { S.mini = addMonths(startOfMonth(at_), 1); drawSide(); } }, icon("right")));
  const dows = Array.from({ length: 7 }, (_, i) => el("span", { class: "mm-dow", "aria-hidden": "true" }, dayLabel(addDays(first, i), { weekday: "narrow" })));
  const days = Array.from({ length: n }, (_, i) => {
    const d = addDays(first, i);
    return el("button", { type: "button", class: `mm-d${d.slice(0, 7) !== month ? " other" : ""}${d === t ? " today" : ""}${d === S.date ? " sel" : ""}${inView(d) ? " inview" : ""}`,
      "aria-label": dayLabel(d, { weekday: "long", month: "long", day: "numeric", year: "numeric" }), "aria-current": d === t ? "date" : null,
      onclick: () => { S.mini = null; A.go(d); if (narrow()) { S.sideNarrow = false; drawBar(); drawSide(); } } }, String(Number(d.slice(8))));
  });
  return el("div", { class: "mini", role: "group", "aria-label": "Mini calendar" }, head, el("div", { class: "mm-grid" }, ...dows, ...days));
}

// -- the command palette (⌘K): every command, with its key

export function commands() {
  return [
    ["Today", "T", () => A.go(today())],
    ["Next period", "J", () => A.step(1)],
    ["Previous period", "K", () => A.step(-1)],
    ["Day view", "D", () => A.setView("day")],
    ["Week view", "W", () => A.setView("week")],
    ["Month view", "M", () => A.setView("month")],
    ["Schedule view", "A", () => A.setView("schedule")],
    ["3-day view", "X", () => A.setView("3day")],
    ["Create event", "C", () => A.openEditor({ fresh: { day: S.date } })],
    ["Quick add in plain words", "Q", () => A.focusQuick()],
    ["Edit the selected event", "E", () => A.editSelected()],
    ["Delete the selected event", "⌫", () => A.deleteSelected()],
    ["Search events", "/", () => A.openSearch()],
    ["Find a time", "F", () => A.openEditor({ fresh: { day: S.date, tab: "find" } })],
    ["Brief me on today", "B", () => A.briefToday()],
    ["Show or hide the calendars", "", () => toggleSide()],
    ["Sync now", "", () => syncNow()],
    ["Add an account", "", () => addAccount()],
    ["Settings", "", () => openSettings()],
  ];
}

/** Every account synced now, and said so (or why not). */
async function syncNow() {
  try {
    const r = await post("sync");
    const bad = (S.accounts || []).filter((a) => ["offline", "expired", "error"].includes(a.status));
    toast(r.setup && r.setup.status === "connected" && !bad.length ? "Synced" : `Couldn't sync${bad.length ? `: ${bad.map((a) => a.label || a.email).join(", ")}` : ""}`);
    await A.loadState();
    await A.load();
  } catch (err) {
    failed(err, "Couldn't sync");
  }
}

export function openPalette() {
  const box = $("palette");
  const all = commands();
  let at_ = 0, shown = all;
  const input = el("input", { type: "text", class: "pal-input", placeholder: "Type a command", "aria-label": "Command", role: "combobox", "aria-controls": "pal-list", "aria-expanded": "true" });
  const list = el("div", { class: "pal-list", id: "pal-list", role: "listbox" });
  const close = () => { box.hidden = true; box.replaceChildren(); };
  const run = (c) => { close(); c[2](); };
  const draw = () => {
    list.replaceChildren(...shown.map((c, i) => el("div", { role: "option", class: "pal-item", "aria-selected": String(i === at_), onmousedown: (e) => { e.preventDefault(); run(c); } },
      el("span", {}, c[0]), c[1] ? el("kbd", {}, c[1]) : null)));
    const sel = list.children[at_];
    if (sel) sel.scrollIntoView({ block: "nearest" });
  };
  input.addEventListener("input", () => {
    const q = input.value.toLowerCase().trim();
    shown = all.filter((c) => !q || c[0].toLowerCase().includes(q));
    at_ = 0;
    draw();
  });
  box.onkeydown = (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); at_ = Math.min(shown.length - 1, at_ + 1); draw(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); at_ = Math.max(0, at_ - 1); draw(); }
    else if (e.key === "Enter") { e.preventDefault(); if (shown[at_]) run(shown[at_]); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
  };
  box.onclick = (e) => { if (e.target === box) close(); };
  box.replaceChildren(el("div", { class: "pal-in" }, input, list));
  box.hidden = false;
  draw();
  input.focus();
}

// -- settings

export function openSettings() {
  A.closeAll();
  const box = $("settings");
  box.hidden = false;
  drawSettings();
  box.querySelector("button, input, select")?.focus();
}

export function closeSettings() {
  const box = $("settings");
  if (box.hidden) return false;
  box.hidden = true;
  box.replaceChildren();
  return true;
}

async function set(k, v) {
  try {
    const r = await post("settings", { [k]: v });
    A.takeSettings(r.settings);
    if (k === "default_account" || k === "default_calendar") await A.loadState();   // (where new events go)
    A.renderAll();
    if (k === "timezone" || k === "ai_brief" || k === "week_start") A.loadBrief();
  } catch (err) {
    failed(err, "Couldn't save that setting");
    drawSettings();
  }
}

export function drawSettings() {
  const box = $("settings");
  if (box.hidden) return;
  keepFocus(box, () => drawSettingsIn(box));
}

function drawSettingsIn(box) {
  const s = S.settings;
  const tzs = (() => { try { return Intl.supportedValuesOf("timeZone"); } catch { return [S.tz]; } })();
  const setup = S.setup || {};
  const sel = (k, opts, label, conv = (x) => x) => el("select", { "aria-label": label, onchange: (e) => set(k, conv(e.target.value)) },
    ...opts.map(([v, t]) => el("option", { value: String(v), selected: String(s[k] ?? "") === String(v) }, t)));
  const toggle = (k, t, sub) => el("label", { class: "toggle" }, el("input", { type: "checkbox", role: "switch", checked: !!s[k], onchange: (e) => set(k, e.target.checked) }),
    el("span", { class: "tg" }), el("span", {}, el("span", { class: "tg-t" }, t), sub ? el("span", { class: "p-sub" }, sub) : null));
  const time = (k, label) => el("input", { type: "time", step: "900", value: s[k], "aria-label": label, onchange: (e) => e.target.value && set(k, e.target.value) });
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const sec = (t, ...kids) => el("section", { class: "set-sec" }, el("h2", {}, t), ...kids);
  const line = (t, ...kids) => el("div", { class: "set-row" }, el("span", { class: "set-l" }, t), el("div", { class: "set-v" }, ...kids));
  const lengths = [[15, "15 minutes"], [20, "20 minutes"], [30, "30 minutes"], [45, "45 minutes"], [60, "1 hour"], [90, "1.5 hours"], [120, "2 hours"]];
  box.replaceChildren(el("div", { class: "set-in" },
    el("div", { class: "e-bar" }, el("button", { type: "button", class: "icon-btn", "aria-label": "Close settings", onclick: closeSettings }, icon("x")),
      el("h1", { class: "set-title" }, "Settings")),
    sec("Accounts", ...accountRows(), ...offerRows(), el("div", { class: "row wrap" },
      el("button", { type: "button", class: "btn", onclick: addAccount, disabled: !!setup.signing }, icon("plus"), "Add account"),
      setup.signing ? el("span", { class: "row p-sub", role: "status" }, el("span", { class: "spin" }), "Waiting for Google…",
        el("button", { type: "button", class: "link-btn", onclick: cancelSignIn }, "Cancel")) : null,
      setup.signin_error ? el("span", { class: "err", role: "alert" }, setup.signin_error) : null),
    S.accounts.length ? line("New events go to", el("select", { "aria-label": "Default account", onchange: (e) => set("default_account", e.target.value) },
      el("option", { value: "", selected: !s.default_account }, "The account last used"),
      ...S.accounts.map((a) => el("option", { value: a.email, selected: s.default_account === a.email }, a.label ? `${a.label} (${a.email})` : a.email)))) : null,
    S.accounts.length ? line("Default calendar", defaultCalSelect(s)) : null),
    sec("Calendars shown", ...S.accounts.map((a) => el("div", { class: "set-acct" },
      el("div", { class: "p-strong set-acct-t" }, el("span", { class: "acct-dot", style: `--c:${a.color}`, "aria-hidden": "true" }), a.label || a.email),
      ...S.calendars.filter((c) => c.account === a.email).map((c) => el("label", { class: "calrow", style: `--c:${c.color}` },
        el("input", { type: "checkbox", checked: c.shown, "data-k": `cal:${c.id}`, onchange: (e) => setShown(c, e.target.checked) }),
        el("span", { class: "cal-box", "aria-hidden": "true" }, icon("check")), el("span", { class: "cal-name" }, c.name)))))),
    sec("View",
      line("Week starts on", sel("week_start", [[0, "Sunday"], [1, "Monday"], [6, "Saturday"]], "Week starts on", Number)),
      line("Time zone", el("select", { "aria-label": "Time zone", onchange: (e) => set("timezone", e.target.value) },
        el("option", { value: "", selected: !s.timezone }, `The account's (${(S.setup && S.tz) || "UTC"})`),
        ...tzs.map((z) => el("option", { value: z, selected: s.timezone === z }, z.replace(/_/g, " "))))),
      line("Second time zone", el("select", { "aria-label": "Second time zone", onchange: (e) => set("second_tz", e.target.value) },
        el("option", { value: "", selected: !s.second_tz }, "None"),
        ...tzs.map((z) => el("option", { value: z, selected: s.second_tz === z }, z.replace(/_/g, " "))))),
      line("Working hours", time("work_start", "Working hours start"), el("span", {}, "to"), time("work_end", "Working hours end")),
      line("Working days", el("div", { class: "row days" }, ...days.map((d, i) => el("button", { type: "button", class: "dayb", "aria-pressed": String((s.work_days || []).includes(i)), "aria-label": d,
        onclick: () => set("work_days", (s.work_days || []).includes(i) ? s.work_days.filter((x) => x !== i) : [...(s.work_days || []), i].sort()) }, d[0]))))),
    sec("New events",
      line("Default length", sel("default_length", lengths, "Default length", Number)),
      line("Default notification", sel("default_reminder", [[0, "At the start"], [5, "5 minutes before"], [10, "10 minutes before"], [15, "15 minutes before"], [30, "30 minutes before"], [60, "1 hour before"]], "Default notification", Number))),
    sec("AI",
      el("p", { class: "p-sub" }, "Done by the app's own agent. It proposes; nothing changes in your calendar until you accept."),
      toggle("ai_quick_add", "Quick add with AI", "Phrases Calendar can't read go to the agent"),
      toggle("ai_find_time", "Find a time with AI", "“30 min with Maya next week, mornings”"),
      toggle("ai_brief", "Daily brief", "Each morning, and on demand"),
      line("Brief time", time("brief_time", "Daily brief time")),
      toggle("ai_proposals", "Agents' suggestions", "Agents working with Calendar may suggest changes for you to accept")),
    sec("Agents and notifications",
      line("Tell agents about", sel("tell_agents", [["changes", "Changes by others and invitations"], ["none", "Nothing"]], "Tell agents about")),
      toggle("notify_system", "Notifications on the computer", "Reminders and invitations pop up outside Galaxia too"))));
  box.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeSettings(); } };
}

const ACCOUNT_COLORS = [["#1a73e8", "Blue"], ["#0b8043", "Green"], ["#8e24aa", "Purple"], ["#e8710a", "Orange"],
  ["#d81b60", "Pink"], ["#3f51b5", "Indigo"], ["#00897b", "Teal"], ["#616161", "Gray"]];

/** Each account in the settings: its colour, its name (editable), its address and state, and Sign in again /
 * Remove. */
function accountRows() {
  return S.accounts.map((a) => {
    const name = el("input", { type: "text", class: "acct-name", value: a.label, placeholder: a.name || "Name, such as Work", "aria-label": `Name of ${a.email}`, maxlength: "40",
      onchange: (e) => setAccount(a, { label: e.target.value }),
      onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } } });
    const colors = ACCOUNT_COLORS.some(([v]) => v === a.color) ? ACCOUNT_COLORS : [[a.color, "Custom"], ...ACCOUNT_COLORS];
    const color = el("select", { class: "e-color acct-color", "aria-label": `Colour of ${a.label || a.email}`, style: `--c:${a.color}`,
      onchange: (e) => setAccount(a, { color: e.target.value }) }, ...colors.map(([v, t]) => el("option", { value: v, selected: v === a.color }, t)));
    return el("div", { class: "acct-row", "data-account": a.email },
      el("span", { class: "acct-dot lg", style: `--c:${a.color}`, "aria-hidden": "true" }),
      el("div", { class: "acct-who" }, name, el("div", { class: "p-sub" }, a.pending ? "Connecting…" : a.email, " · ", statusWords(a))),
      el("div", { class: "row wrap acct-acts" }, color,
        S.setup && S.setup.provider === "google" && (a.status === "expired" || a.status === "error") ?
          el("button", { type: "button", class: "btn primary sm", onclick: () => signInAgain(a.email) }, "Sign in again") : null,
        el("button", { type: "button", class: "btn sm", onclick: () => removeAccount(a) }, "Remove")));
  });
}

/** Accounts another app signed in without Calendar's access: one click (an incremental consent) connects each. */
function offerRows() {
  return ((S.setup && S.setup.google && S.setup.google.offers) || []).map((addr) => el("div", { class: "acct-row offer", "data-offer": addr },
    el("span", { class: "acct-dot lg", style: "--c:var(--axis)", "aria-hidden": "true" }),
    el("div", { class: "acct-who" }, el("div", {}, addr), el("div", { class: "p-sub" }, "Signed in for another app")),
    el("div", { class: "row wrap acct-acts" }, el("button", { type: "button", class: "btn primary sm", onclick: () => signInAgain(addr) }, `Connect ${addr}`))));
}

function defaultCalSelect(s) {
  const acct = s.default_account || "";
  const cals = S.calendars.filter((c) => c.writable && (!acct || c.account === acct));
  return el("select", { "aria-label": "Default calendar", onchange: (e) => set("default_calendar", e.target.value) },
    el("option", { value: "", selected: !s.default_calendar }, acct ? "Its primary calendar" : "That account's primary calendar"),
    ...(acct ? cals.map((c) => el("option", { value: c.id, selected: s.default_calendar === c.id }, c.name))
      : S.accounts.map((a) => el("optgroup", { label: a.label || a.email }, ...cals.filter((c) => c.account === a.email).map((c) =>
        el("option", { value: c.id, selected: s.default_calendar === c.id }, c.name))))));
}

async function setAccount(a, changes) {
  try {
    await post("account", { email: a.email, ...changes });
    await A.loadState();
    A.renderView();
  } catch (err) {
    failed(err, "Couldn't change the account");
    drawSettings();
  }
}

/** Another account: Google's consent page with the client kept (the sample: its next made-up account). With no
 * client kept yet, the setup screen asks for it. */
export async function addAccount() {
  try {
    const r = await post("signin", { client: null });
    if (r.url) openConsent(r.url);
    else if (r.added) toast(`Added ${r.added}`);
    await A.loadState();
    A.load();
  } catch (err) {
    failed(err, "Couldn't add an account");
  }
}

async function cancelSignIn() {
  try { await post("cancel_signin"); } catch { /* over already */ }
  await A.loadState();
}

function removeAccount(a) {
  const box = $("modal");
  const finish = async (yes) => {
    box.hidden = true;
    box.replaceChildren();
    if (!yes) { box.dataset.back && document.querySelector(box.dataset.back)?.focus(); return; }
    try {
      await post("remove_account", { email: a.email });
      toast(`Removed ${a.label || a.email}`);
      await A.loadState();
      A.load();
    } catch (err) {
      failed(err, "Couldn't remove the account");
    }
  };
  box.replaceChildren(el("div", { class: "modal-in", role: "alertdialog", "aria-labelledby": "rm-t" },
    el("h2", { id: "rm-t" }, `Remove ${a.label || a.email}?`),
    el("p", { class: "p-sub" }, `Its calendars leave Calendar, and the copy kept here is deleted. ` +
      ((a.others || []).length ? `${a.others.join(" and ")} still uses its Google sign-in. ` : "Its Google sign-in is turned off, since no other app uses it. ") +
      "Nothing changes in Google; you can add the account again."),
    el("div", { class: "b-actions" },
      el("button", { type: "button", class: "btn", onclick: () => finish(false) }, "Cancel"),
      el("button", { type: "button", class: "btn primary danger", onclick: () => finish(true) }, "Remove"))));
  box.hidden = false;
  box.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); } };
  box.querySelector(".btn.danger").focus();
}

function statusWords(setup) {
  const word = { connected: "Connected", connecting: "Connecting…", offline: "Offline", expired: "Sign-in expired", error: "Can't sync",
    "signing-in": "Waiting for Google…", off: "Not connected" }[setup.status] || setup.status || "";
  return word + (setup.last_sync ? ` · synced ${ago(setup.last_sync)}` : "");
}

/** How long ago a moment of the backend's clock was (seconds), on that clock (a test platform's may be held). */
const ago = (t) => window.agKit.ago(t - S.skew / 1000);

// -- the connection: its banner, and the setup screen

export function drawBanner() {
  const box = $("banner");
  const s = S.setup || {};
  let kids = null;
  const bad = S.accounts.filter((a) => ["offline", "expired", "error"].includes(a.status));
  const who = (a) => (multi() ? `${a.label || a.email}: ` : "");
  const one = bad[0];
  if (one && one.status === "offline") kids = [el("span", {}, `${who(one)}Offline · showing ${multi() ? "its" : "your"} calendar as of ${(one.last_sync && ago(one.last_sync)) || "the last sync"}`), el("button", { type: "button", class: "link-btn", onclick: syncNow }, "Try again")];
  else if (one && one.status === "expired" && S.calendars.length) kids = [el("span", {}, multi() ? `${who(one)}the Google sign-in expired. Its calendars can't sync until you sign in again.` : "Your Google sign-in expired. Calendar can't sync until you sign in again."), el("button", { type: "button", class: "btn primary sm", onclick: () => signInAgain(one.email) }, "Sign in again")];
  else if (one && one.status === "error") kids = [el("span", {}, `${who(one)}Can't sync: ${one.error}`), el("button", { type: "button", class: "link-btn", onclick: syncNow }, "Try again")];
  else if (s.signing && S.calendars.length) kids = [el("span", {}, "Finish signing in to Google in your browser…"), el("button", { type: "button", class: "link-btn", onclick: cancelSignIn }, "Cancel")];
  if (kids && bad.length > 1) kids.splice(1, 0, el("span", { class: "p-sub" }, `and ${bad.length - 1} more in settings`));
  box.className = `banner ${(one || {}).status || ""}`;
  if (!kids) { box.hidden = true; box.replaceChildren(); return; }
  box.replaceChildren(...kids);
  box.hidden = false;
}

async function signInAgain(email = "") {
  try {
    const r = await post("signin", { client: null, hint: email || "" });
    openConsent(r.url);
    await A.loadState();
  } catch (err) {
    failed(err, "Couldn't start signing in");
  }
}

function openConsent(url) {
  S.consentUrl = url;
  const w = window.open(url, "_blank", "noopener");
  if (!w) toast("Open Google's sign-in page with the link in the panel.");
  drawSetup();
}

const STEPS = [
  ["Make a Google Cloud project", "https://console.cloud.google.com/projectcreate", "Name it anything, such as “My calendar”."],
  ["Turn on the Google Calendar API", "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com", "Click Enable, in the project you made."],
  ["Set up the consent screen", "https://console.cloud.google.com/auth/branding", "Choose External. Under Audience, add your own address as a test user, or publish the app for your own use."],
  ["Create an OAuth client", "https://console.cloud.google.com/auth/clients/create", "Application type: Desktop app. Create it, then download its JSON."],
];

export function drawSetup() {
  const box = $("setup");
  const s = S.setup || {};
  const need = !!S.setup && !S.accounts.length;
  $("body").hidden = need;
  $("app").classList.toggle("in-setup", need);
  if (!need) { box.hidden = true; box.replaceChildren(); S.pasted = ""; return; }
  box.hidden = false;
  if (s.provider !== "google") {                      // (the sample, every made-up account removed)
    box.replaceChildren(el("div", { class: "setup-in" },
      el("div", { class: "setup-mark", "aria-hidden": "true" }, icon("logo")),
      el("h2", {}, "No accounts"),
      el("p", {}, "This is the sample calendar. Add one of its made-up accounts to see it again."),
      el("div", { class: "row" }, el("button", { type: "button", class: "btn primary", onclick: addAccount }, "Add a sample account"))));
    return;
  }
  if (s.signing) {
    box.replaceChildren(el("div", { class: "setup-in" },
      el("h2", {}, "Finish signing in in your browser"),
      el("p", {}, "Google's sign-in page opened in a browser tab. Choose your account and allow Calendar access; this panel connects by itself."),
      S.consentUrl ? el("p", {}, el("a", { href: S.consentUrl, target: "_blank", rel: "noopener" }, "Open Google's sign-in page again")) : null,
      el("div", { class: "row" }, el("span", { class: "spin" }), el("span", { class: "p-sub" }, "Waiting for Google…")),
      el("button", { type: "button", class: "link-btn", onclick: cancelSignIn }, "Start over")));
    return;
  }
  if (s.google) {                                     // the setup both apps share (google-setup.js)
    const inner = el("div");
    window.GoogleSetup.draw(inner, { app: "Calendar", google: s.google, signing: s.signing, error: s.signin_error || "",
      post, open: (url) => { const w = window.open(url, "_blank", "noopener"); if (!w) toast("Open the page with the link in the panel."); },
      signIn: async (client, address) => { const r = await post("signin", { client: client || null, hint: address || "" }); openConsent(r.url); await A.loadState(); },
      manual: STEPS.map(([t, href, sub]) => [t, href, sub]),
      lead: "Calendar signs in to Google with a client of your own, so your calendar goes only between this computer and Google. You make it once in Google Cloud; Mail uses it too." });
    box.replaceChildren(el("div", { class: "setup-in" },
      el("div", { class: "setup-mark", "aria-hidden": "true" }, icon("logo")),
      el("h2", {}, "Connect your Google Calendar"), inner));
    return;
  }
  // (what was pasted kept in S: the screen is drawn again as the connection's state changes)
  const area = el("textarea", { rows: "4", class: "mono", placeholder: '{"installed": {"client_id": "…", "client_secret": "…", …}}', "aria-label": "Your OAuth client's JSON",
    oninput: (e) => { S.pasted = e.target.value; err.textContent = ""; } });
  area.value = S.pasted || "";
  const err = el("div", { class: "err", role: "alert" }, s.signin_error || s.error || "");
  const go = el("button", { type: "button", class: "btn primary google", onclick: async () => {
    go.disabled = true;
    try {
      const r = await post("signin", { client: S.pasted || null });
      openConsent(r.url);
      await A.loadState();
    } catch (e) {
      err.textContent = e.message || String(e);
    } finally { go.disabled = false; }
  } }, "Sign in with Google");
  const drop = el("div", { class: "drop" }, area, el("div", { class: "p-sub" }, "Paste the JSON file's text, or drop the file here."));
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", async (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    const f = e.dataTransfer.files[0];
    if (f) { area.value = await f.text(); S.pasted = area.value; }
  });
  box.replaceChildren(el("div", { class: "setup-in" },
    el("div", { class: "setup-mark", "aria-hidden": "true" }, icon("logo")),
    el("h2", {}, "Connect your Google Calendar"),
    el("p", {}, "Calendar talks to Google with an OAuth client of your own, so your calendar goes only between this computer and Google. Making one takes a few minutes, once."),
    el("ol", { class: "steps" }, ...STEPS.map(([t, href, sub]) => el("li", {},
      el("a", { href, target: "_blank", rel: "noopener noreferrer" }, t), el("div", { class: "p-sub" }, sub)))),
    s.has_client ? el("p", { class: "p-sub" }, "Your client is kept from before: sign in with it, or paste a new one.") : null,
    drop, err, el("div", { class: "row" }, go),
    el("p", { class: "p-sub" }, richText("Calendar asks only for Google Calendar access. Your client and sign-ins stay in Calendar's data folder on this computer; removing an account in settings deletes its sign-in. You can add more accounts (work and personal) from settings once one is connected."))));
}

Object.assign(A, { drawBar, drawSide, toggleSide, openPalette, openSettings, closeSettings, drawSettings, drawBanner, drawSetup, openViewMenu, signInAgain, addAccount });
