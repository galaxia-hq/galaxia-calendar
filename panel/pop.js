// An event's popover (its details and actions), an agent's proposal's popover, the quick "Save" bubble a drag or a
// quick add asks, and the "This event / This and following / All events" question a series' change asks.
import { A, S, $, accountName, accountOf, at, calendarOf, el, failed, get, hue, icon, initials, mark, multi, post, richText, toast } from "./state.js";
import { addDays, dayLabel, dayOf, minutesOf, spanLabel, timeLabel } from "./tz.js";
import { proposalOn } from "./grid.js";
import { describe } from "./rrule.js";
import { keepTell, tellBox } from "./tell.js";

// -- placing a floating box beside what it is about

export function place(box, anchor, prefer = "right") {
  const host = $("app").getBoundingClientRect();
  const r = anchor ? anchor.getBoundingClientRect() : { left: host.width / 2, right: host.width / 2, top: 120, bottom: 120, width: 0, height: 0 };
  box.style.left = "0px";
  box.style.top = "0px";
  box.style.maxHeight = `${host.height - 16}px`;
  const w = box.offsetWidth, h = box.offsetHeight;
  let x, y;
  if (host.width < 520) {
    x = (host.width - w) / 2;
    y = Math.min(Math.max(8, r.bottom + 6), host.height - h - 8);
    if (y + h > host.height - 8) y = Math.max(8, r.top - h - 6);
  } else {
    const right = r.right + 8, left = r.left - w - 8;
    x = prefer === "right" ? (right + w <= host.width - 8 ? right : left >= 8 ? left : host.width - w - 8)
      : (left >= 8 ? left : right + w <= host.width - 8 ? right : 8);
    y = Math.min(Math.max(8, r.top), host.height - h - 8);
  }
  box.style.left = `${Math.max(8, x)}px`;
  box.style.top = `${Math.max(8, y)}px`;
}

const fullDay = (d) => dayLabel(d, { weekday: "long", month: "long", day: "numeric" });

/** When an occurrence is, in words: "Monday, December 7 · 10:00 – 11:00am", "December 8 – 10" (all day). */
export function whenText(o) {
  if (o.all_day) {
    const last = addDays(o.day1, -1);
    return last === o.day0 ? fullDay(o.day0) : `${dayLabel(o.day0, { month: "long", day: "numeric" })} – ${dayLabel(last, { month: "long", day: "numeric", year: "numeric" })}`;
  }
  const d0 = dayOf(o.start, S.tz), d1 = dayOf(o.end - 1, S.tz);
  const a = minutesOf(o.start, S.tz), b = minutesOf(o.end, S.tz);
  if (d0 === d1 || (b === 0 && addDays(d0, 1) === dayOf(o.end, S.tz)))
    return `${fullDay(d0)} · ${spanLabel(a, b || 24 * 60)}`;
  return `${dayLabel(d0, { month: "long", day: "numeric" })}, ${timeLabel(a)} – ${dayLabel(d1, { month: "long", day: "numeric" })}, ${timeLabel(b)}`;
}

function face(person) {
  const name = person.name || person.email;
  return el("span", { class: "face", style: `--h:${hue(person.email)}`, "aria-hidden": "true" }, initials(name),
    person.status === "accepted" ? el("span", { class: "rs yes" }, icon("check")) :
      person.status === "declined" ? el("span", { class: "rs no" }, icon("x")) :
        person.status === "tentative" ? el("span", { class: "rs maybe" }, icon("q")) : null);
}

function row(iconName, ...kids) {
  return el("div", { class: "p-row" }, el("span", { class: "p-ic" }, icon(iconName)), el("div", { class: "p-val" }, ...kids));
}

const said = { accepted: "Yes", declined: "No", tentative: "Maybe", needsAction: "Awaiting" };

export function reminderText(o) {
  const r = o.reminders || {};
  let mins;
  if (r.useDefault !== false) mins = (calendarOf(o.cal) || {}).reminders || [];
  else mins = (r.overrides || []).map((x) => x.minutes);
  if (!mins.length) return "";
  return mins.map(minutesText).join(", ") + " before";
}

export function minutesText(m) {
  if (m % 10080 === 0 && m) return `${m / 10080} week${m === 10080 ? "" : "s"}`;
  if (m % 1440 === 0 && m) return `${m / 1440} day${m === 1440 ? "" : "s"}`;
  if (m % 60 === 0 && m) return `${m / 60} hour${m === 60 ? "" : "s"}`;
  return `${m} minute${m === 1 ? "" : "s"}`;
}

/** An open bubble or popover kept beside what it is about, as the layout around it moves (the tray or the brief shown
 * or hidden, the grid drawn again): its anchor found again by its data-id. */
export function reflow() {
  for (const [id, box] of [[S.bubbleAnchor, $("bubble")], [S.popAnchor, $("pop")]]) {
    if (box.hidden || !id) continue;
    const a = document.querySelector(`#view [data-id="${CSS.escape(id)}"]`);
    if (a) place(box, a);
  }
}

// -- the event's popover

export function openPop(o, anchor) {
  const box = $("pop");
  const was = S.pop && S.pop.id === o.id && !box.hidden ? box.querySelector(".tell") : null;   // (drawn again: kept)
  const refocus = keepTell(was);
  closeBubble();
  S.pop = o;
  S.sel = o.id;
  S.popAnchor = anchor && anchor.dataset ? anchor.dataset.id : "";
  document.querySelectorAll("#view .ev-open").forEach((n) => n.classList.remove("ev-open"));
  if (anchor) anchor.classList.add("ev-open");
  const cal = calendarOf(o.cal);
  const others = o.attendees.filter((a) => !a.resource);
  const counts = { accepted: 0, declined: 0, tentative: 0, needsAction: 0 };
  for (const a of others) counts[a.status] = (counts[a.status] || 0) + 1;
  const me = o.attendees.find((a) => a.self);
  const guest = me && !o.organizer.self;
  const prop = proposalOn(o.id);

  const tools = el("div", { class: "p-tools" },
    o.can_edit ? el("button", { type: "button", class: "icon-btn", "aria-label": "Edit event (e)", title: "Edit event", onclick: () => A.openEditor({ occ: o }) }, icon("pen")) : null,
    o.writable ? el("button", { type: "button", class: "icon-btn", "aria-label": "Delete event", title: "Delete event", onclick: () => A.remove(o) }, icon("trash")) : null,
    others.length ? el("a", { class: "icon-btn", "aria-label": "Email guests", title: "Email guests",
      href: `mailto:${others.filter((a) => !a.self).map((a) => a.email).join(",")}?subject=${encodeURIComponent(o.title || "")}` }, icon("mail")) : null,
    el("button", { type: "button", class: "icon-btn", "aria-label": "Duplicate", title: "Duplicate", onclick: () => A.openEditor({ copy: o }) }, icon("copy")),
    el("button", { type: "button", class: "icon-btn", "aria-label": "Close", title: "Close", onclick: () => closePop() }, icon("x")));

  const body = [
    el("div", { class: "p-head" }, el("span", { class: "p-swatch", style: `--c:${o.color}` }),
      el("div", {}, el("h2", { class: "p-title" }, o.title || "(No title)"),
        el("div", { class: "p-when" }, whenText(o)),
        o.repeat ? el("div", { class: "p-sub" }, o.repeat) : null)),
  ];
  if (prop) body.push(proposalBanner(prop));
  if (o.video) {
    body.push(el("div", { class: "p-row p-join" }, el("span", { class: "p-ic" }, icon("video")),
      el("div", { class: "p-val" }, el("a", { class: "btn primary join", href: o.video.url, target: "_blank", rel: "noopener noreferrer" },
        `Join with ${o.video.label}`), el("div", { class: "p-sub link-line" }, o.video.url.replace(/^https:\/\//, "")))));
  }
  if (o.location) {
    body.push(row("pin", el("a", { href: `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(o.location)}`,
      target: "_blank", rel: "noopener noreferrer", title: "Open in Google Maps" }, o.location)));
  }
  if (others.length) {
    const summary = [counts.accepted && `${counts.accepted} yes`, counts.tentative && `${counts.tentative} maybe`,
      counts.declined && `${counts.declined} no`, counts.needsAction && `${counts.needsAction} awaiting`].filter(Boolean).join(", ");
    const list = el("ul", { class: "p-guests" }, ...others.map((a) => el("li", {},
      face(a), el("span", { class: "g-name" }, a.name || a.email,
        a.self ? " (you)" : accountOf(a.email) ? ` (you · ${accountName(a.email)})` : "",
        a.organizer ? el("span", { class: "g-role" }, "Organizer") : a.optional ? el("span", { class: "g-role" }, "Optional") : null),
      el("span", { class: "sr" }, `, ${said[a.status] || a.status}`))));
    body.push(row("people", el("div", { class: "p-strong" }, `${others.length} guest${others.length === 1 ? "" : "s"}`),
      el("div", { class: "p-sub" }, summary), list));
  }
  if (o.description) body.push(row("text", el("div", { class: "p-desc" }, richText(o.description))));
  const rem = reminderText(o);
  if (rem) body.push(row("bell", rem));
  const also = (o.accounts || []).filter((a) => a !== o.account);
  body.push(row("cal", el("span", {}, cal ? cal.name : o.cal,
    multi() ? el("span", { class: "p-acct" }, el("span", { class: "acct-dot", style: `--c:${(accountOf(o.account) || {}).color || "#888"}`, "aria-hidden": "true" }), accountName(o.account)) : null),
    also.length ? el("div", { class: "p-sub p-also" }, `Also in ${also.map(accountName).join(" and ")}: the same event, drawn once`) : null,
    o.organizer.email && !o.organizer.self && o.organizer.email !== o.cal_id ? el("div", { class: "p-sub" }, `Created by ${o.organizer.name || o.organizer.email}`) : null,
    o.transparency === "transparent" ? el("div", { class: "p-sub" }, "Free") : null,
    o.visibility && o.visibility !== "default" ? el("div", { class: "p-sub" }, o.visibility === "private" ? "Private" : "Public") : null));

  // a note an agent kept on the event (calendar_note)
  const note = el("div", { class: "p-prep", id: "pop-note" });
  body.push(note);
  fillNote(o, note);

  const guests = (o.copies || []).filter((x) => x.guest);
  if (guest || guests.length) {
    let as = (guests.find((x) => x.rsvp === "needsAction") || guests[0] || { account: o.account, rsvp: o.rsvp });
    const seg = () => el("div", { class: "seg", role: "group", "aria-label": "Your answer" },
      ...[["accepted", "Yes"], ["declined", "No"], ["tentative", "Maybe"]].map(([v, t]) =>
        el("button", { type: "button", "aria-pressed": String(as.rsvp === v), onclick: () => A.rsvp(o, v, as.account) }, t)));
    const segBox = el("span", {}, seg());
    const pick = guests.length > 1 ? el("select", { class: "p-as", "aria-label": "Answer as", onchange: (e) => {
      as = guests.find((x) => x.account === e.target.value) || as; segBox.replaceChildren(seg()); } },
    ...guests.map((x) => el("option", { value: x.account, selected: x.account === as.account }, `as ${accountName(x.account)}`))) : null;
    body.push(el("div", { class: "p-rsvp" }, el("span", {}, "Going?"), segBox, pick));
  }
  body.push(was || tellBox({ event: o.id, account: o.account }));
  box.replaceChildren(tools, el("div", { class: "p-body" }, ...body.filter(Boolean)));
  box.hidden = false;
  box.setAttribute("aria-label", o.title || "Event");
  place(box, anchor);
  box.tabIndex = -1;
  if (!refocus()) box.focus({ preventScroll: true });
  A.viewChanged();
}

function fillNote(o, box) {
  const draw = (note) => box.replaceChildren(...(note ? [el("div", { class: "p-prep-head" }, mark(16), "Note"),
    el("div", { class: "p-note" }, richText(note.text))] : []));
  if (S.prep.has(o.id)) {
    box.replaceChildren(shimmer(2));
    get("event", { id: o.id }).then((r) => { if (S.pop && S.pop.id === o.id) draw(r.note); }).catch(() => draw(null));
  } else draw(null);
}

export function shimmer(lines) {
  return el("div", { class: "shimmer", "aria-hidden": "true" }, ...Array.from({ length: lines }, (_, i) =>
    el("span", { style: `width:${[92, 78, 64, 85][i % 4]}%` })));
}

export function refreshPop() {
  if (!S.pop || $("pop").hidden) return;
  const fresh = S.events.find((o) => o.id === S.pop.id);
  const anchor = document.querySelector(`#view [data-id="${CSS.escape(S.pop.id)}"]`);
  if (fresh) openPop(fresh, anchor);
}

export function closePop() {
  const box = $("pop");
  if (box.hidden) return false;
  box.hidden = true;
  S.pop = null;
  document.querySelectorAll("#view .ev-open").forEach((n) => n.classList.remove("ev-open"));
  A.viewChanged();
  return true;
}

// -- proposals

function proposalBanner(p) {
  let what;
  if (p.action === "delete") what = "suggests deleting this event";
  else if (p.action === "rsvp") what = `suggests answering ${said[p.response] || p.response}`;
  else what = "suggests a change";
  const changes = p.action === "change" ? changesOf(p) : [];
  const mail = mailNote(p);
  return el("div", { class: "p-prop" }, el("div", { class: "p-prop-t" }, mark(16), el("span", {}, el("b", {}, p.by || "An agent"), ` ${what}`)),
    changes.length ? el("ul", { class: "p-changes" }, ...changes.map((t) => el("li", {}, t))) : null,
    p.why ? el("div", { class: "p-sub" }, p.why) : null,
    mail ? el("div", { class: "p-sub p-mail" }, icon("mail"), mail) : null,
    el("div", { class: "row" },
      el("button", { type: "button", class: "btn primary", onclick: () => A.settle(p, "accept") }, "Accept"),
      p.action === "change" ? el("button", { type: "button", class: "btn", onclick: () => A.editProposal(p) }, "Edit") : null,
      el("button", { type: "button", class: "btn", onclick: () => A.settle(p, "discard") }, "Discard")));
}

const COLOR_NAMES = { 1: "Lavender", 2: "Sage", 3: "Grape", 4: "Flamingo", 5: "Banana", 6: "Tangerine", 7: "Peacock",
  8: "Graphite", 9: "Blueberry", 10: "Basil", 11: "Tomato" };
const PERMS = [["guestsCanModify", "modify the event"], ["guestsCanInviteOthers", "invite others"], ["guestsCanSeeOtherGuests", "see the guest list"]];
const who = (a) => a.name || a.email;

/** What an agent's proposal would change, a short line each: "+ Maya Chen, − Sam Okafor", "Notify 30 minutes before". */
export function changesOf(p) {
  const f = p.fields || {};
  const out = [];
  const change = p.action === "change";
  if (change && f.start !== undefined) out.push(`Moves to ${proposalWords(p)}`);
  if (change && f.title !== undefined) out.push(`Title: ${f.title || "(No title)"}`);
  if (change && f.location !== undefined) out.push(f.location ? `Place: ${f.location}` : "No place");
  if (change && f.description !== undefined) out.push(f.description ? "A new description" : "No description");
  const plus = (f.add_attendees || []).map(who), minus = (f.remove_attendees || []).map(who);
  if (plus.length || minus.length) out.push([plus.length ? `+ ${plus.join(", ")}` : "", minus.length ? `− ${minus.join(", ")}` : ""].filter(Boolean).join(", "));
  if (change && f.attendees) out.push(f.attendees.length ? `Guests: ${f.attendees.map(who).join(", ")}` : "No guests");
  if (f.description_add) out.push(`Adds to the description: “${f.description_add.length > 90 ? `${f.description_add.slice(0, 89)}…` : f.description_add}”`);
  if (change && f.video !== undefined) out.push(f.video ? "Adds a Google Meet link" : "Removes the video call");
  const rule = ((f.recurrence || []).find((r) => /^RRULE:/i.test(r)) || (f.recurrence || [])[0] || "").replace(/^RRULE:/i, "");
  if (rule) out.push(`Repeats: ${describe(rule)}`);
  if (f.reminders) {
    const mins = (f.reminders.overrides || []).map((x) => x.minutes);
    out.push(f.reminders.useDefault ? "The calendar's default notifications" : mins.length ? `Notify ${mins.map(minutesText).join(", ")} before` : "No notifications");
  }
  if (f.colorId !== undefined) out.push(f.colorId ? `Colour: ${COLOR_NAMES[f.colorId] || f.colorId}` : "The calendar's colour");
  if (f.transparency) out.push(f.transparency === "transparent" ? "Show as free" : "Show as busy");
  if (f.visibility) out.push({ default: "Default visibility", public: "Public", private: "Private" }[f.visibility] || f.visibility);
  for (const [k, t] of PERMS) if (f[k] !== undefined) out.push(`Guests ${f[k] ? "can" : "can't"} ${t}`);
  if (f.to_cal) out.push(`To the calendar ${(calendarOf(f.to_cal) || {}).name || f.to_cal}`);
  return out;
}

/** What Google emails when a proposal is accepted -- sent as the editor's Save sends it (sendUpdates "all"). */
export function mailNote(p) {
  const f = p.fields || {};
  if (p.action === "create") return (f.attendees || []).length ? "On Accept, Google sends the guests invitations." : "";
  if (p.action !== "change") return "";
  const target = S.events.find((o) => o.id === p.target);
  const others = target && target.organizer.self && target.attendees.some((a) => !a.self && !a.resource);
  if (f.add_attendees || f.remove_attendees || f.attendees || (others && ["start", "title", "location", "description", "description_add", "video"].some((k) => f[k] !== undefined)))
    return "On Accept, Google emails the guests the change, as saving in the editor does.";
  return "";
}

export function proposalWords(p) {
  const f = p.fields || {};
  if (p.action === "delete") return `Delete “${p.target_title || "(No title)"}”`;
  if (p.action === "rsvp") return `Answer ${said[p.response] || p.response} to “${p.target_title || "(No title)"}”`;
  if (f.start === undefined) return `Change “${p.target_title || "(No title)"}”`;
  if (f.all_day) return dayLabel(String(f.start).slice(0, 10), { weekday: "short", month: "short", day: "numeric" }) + " · all day";
  return `${dayLabel(dayOf(f.start, S.tz), { weekday: "short", month: "short", day: "numeric" })} · ${spanLabel(minutesOf(f.start, S.tz), minutesOf(f.end, S.tz) || 1440)}`;
}

export function openProposal(p, anchor) {
  const box = $("pop");
  closeBubble();
  S.pop = { id: `ghost:${p.id}` };
  const f = p.fields || {};
  const slot = p.ask_kind === "find_time" || (p.ask && S.proposals.filter((q) => q.ask === p.ask).length > 1);
  box.replaceChildren(
    el("div", { class: "p-tools" }, el("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: () => closePop() }, icon("x"))),
    el("div", { class: "p-body" },
      el("div", { class: "p-head" }, el("span", { class: "p-swatch ghosty", style: "--c:var(--accent)" }),
        el("div", {}, el("div", { class: "p-kicker" }, mark(16), `Suggested by ${p.by || "an agent"}`),
          el("h2", { class: "p-title" }, f.title || p.target_title || "(No title)"),
          el("div", { class: "p-when" }, proposalWords(p)))),
      p.why ? row("text", p.why) : null,
      p.action === "create" && f.location ? row("pin", f.location) : null,
      p.action === "create" && (f.attendees || []).length ? row("people", (f.attendees || []).map((a) => a.email).join(", ")) : null,
      p.action === "create" && f.video ? row("video", "Google Meet link added when saved") : null,
      p.action === "create" && f.description ? row("text", el("div", { class: "p-desc" }, richText(f.description))) : null,
      (() => { const list = changesOf(p);
        return list.length ? row("pen", el("ul", { class: "p-changes" }, ...list.map((t) => el("li", {}, t)))) : null; })(),
      p.action === "create" && calendarOf(p.cal) ? row("cal", calendarOf(p.cal).name, multi() ? el("span", { class: "p-acct" }, el("span", { class: "acct-dot", style: `--c:${(accountOf(p.account) || {}).color || "#888"}`, "aria-hidden": "true" }), accountName(p.account)) : null) : null,
      mailNote(p) ? el("div", { class: "p-sub p-mail" }, icon("mail"), mailNote(p)) : null,
      el("div", { class: "p-actions" },
        slot ? el("button", { type: "button", class: "btn primary", onclick: () => A.editProposal(p) }, "Pick this time")
          : el("button", { type: "button", class: "btn primary", onclick: () => A.settle(p, "accept") }, "Accept"),
        !slot && p.action !== "delete" && p.action !== "rsvp" ? el("button", { type: "button", class: "btn", onclick: () => A.editProposal(p) }, "Edit") : null,
        el("button", { type: "button", class: "btn", onclick: () => A.settle(p, "discard") }, "Discard")),
      tellBox({ proposal: p.id })));
  box.hidden = false;
  place(box, anchor);
  box.tabIndex = -1;
  box.focus({ preventScroll: true });
}

// -- the quick "Save" bubble

export function closeBubble(cancelled = true) {
  const box = $("bubble");
  if (box.hidden) return false;
  box.hidden = true;
  const was = S.bubble;
  S.bubble = null;
  if (cancelled && was && was.onCancel) was.onCancel();
  if (S.ghost && cancelled) { S.ghost = null; A.renderView(); }
  return true;
}

export function bubble(opts) {
  closePop();
  closeBubble();
  const box = $("bubble");
  S.bubble = opts;
  S.bubbleAnchor = opts.kind === "create" && opts.anchor && opts.anchor.dataset && opts.anchor.dataset.id ? opts.anchor.dataset.id : "";
  let body;
  if (opts.kind === "create") {
    const input = el("input", { type: "text", class: "b-title", placeholder: "Add title", "aria-label": "Title", value: opts.title || "" });
    const when = opts.allDay
      ? (addDays(opts.day, 1) === opts.endDay ? fullDay(opts.day) : `${dayLabel(opts.day, { month: "long", day: "numeric" })} – ${dayLabel(addDays(opts.endDay, -1), { month: "long", day: "numeric" })}`)
      : `${fullDay(opts.day)} · ${spanLabel(opts.start, opts.end)}`;
    const save = () => A.saveNew({ ...opts, title: input.value.trim() });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); save(); }
    });
    body = [
      input,
      el("div", { class: "b-when" }, icon("clock"), el("span", {}, when, opts.rrule ? el("span", { class: "p-sub" }, ` · ${opts.repeatText || "repeats"}`) : null)),
      opts.location ? el("div", { class: "b-when" }, icon("pin"), el("span", {}, opts.location)) : null,
      el("div", { class: "b-actions" },
        el("button", { type: "button", class: "btn", onclick: () => { const o = { ...opts, title: input.value.trim() }; closeBubble(false); if (opts.onCancel) opts.onCancel(); S.ghost = null; A.openEditor({ fresh: o }); } }, "More options"),
        el("button", { type: "button", class: "btn primary", onclick: save }, "Save")),
      tellBox({ slot: opts.allDay ? { start: opts.day, end: opts.endDay || addDays(opts.day, 1), all_day: true, cal: A.defaultCalendar() }
        : { start: at(opts.day, opts.start), end: at(opts.day, opts.end), all_day: false, cal: A.defaultCalendar() } }),
    ];
    setTimeout(() => input.focus(), 0);
  } else {
    const o = opts.o;
    const startMin = minutesOf(opts.start, S.tz), endMin = minutesOf(opts.end, S.tz);
    const d = dayOf(opts.start, S.tz);
    const text = o.all_day
      ? `Move to ${dayLabel(d, { weekday: "short", month: "short", day: "numeric" })}?`
      : opts.kind === "resize" ? `Change to ${spanLabel(startMin, endMin || 1440)}?`
        : `Move to ${dayLabel(d, { weekday: "short", month: "short", day: "numeric" })}, ${spanLabel(startMin, endMin || 1440)}?`;
    body = [
      el("div", { class: "b-title static" }, o.title || "(No title)"),
      el("div", { class: "b-when" }, icon("clock"), el("span", {}, text)),
      o.attendees.some((a) => !a.self) && o.organizer.self ? el("div", { class: "p-sub b-note" }, "Guests will be told of the new time.") : null,
      el("div", { class: "b-actions" },
        el("button", { type: "button", class: "btn", onclick: () => closeBubble() }, "Cancel"),
        el("button", { type: "button", class: "btn primary", onclick: () => A.saveMove(opts) }, "Save")),
    ];
    setTimeout(() => box.querySelector(".btn.primary")?.focus(), 0);
  }
  box.replaceChildren(...body.filter(Boolean));
  box.hidden = false;
  place(box, opts.anchor);
  box.onkeydown = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeBubble(); }
  };
}

// -- "This event / This and following events / All events"

export function askScope(what, options = ["this", "following", "all"], first = options[0]) {
  return new Promise((done) => {
    const box = $("modal");
    const names = { this: "This event", following: "This and following events", all: "All events" };
    let pick = options.includes(first) ? first : options[0];
    const finish = (v) => { box.hidden = true; box.replaceChildren(); done(v); };
    const radios = options.map((v) => el("label", { class: "radio" },
      el("input", { type: "radio", name: "scope", value: v, checked: v === pick, onchange: () => { pick = v; } }), names[v]));
    box.replaceChildren(el("div", { class: "modal-in" },
      el("h2", {}, `${what} recurring event`),
      el("div", { class: "radios" }, ...radios),
      el("div", { class: "b-actions" },
        el("button", { type: "button", class: "btn", onclick: () => finish(null) }, "Cancel"),
        el("button", { type: "button", class: "btn primary", onclick: () => finish(pick) }, "OK"))));
    box.hidden = false;
    box.onkeydown = (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(null); }
      if (e.key === "Enter" && e.target.tagName !== "BUTTON") { e.preventDefault(); finish(pick); }
    };
    (box.querySelector("input:checked") || box.querySelector("input")).focus();
  });
}

// -- writing, optimistically: drawn at once, undone if the backend refuses

export async function saveNew(opts, extra = {}) {
  closeBubble(false);
  if (opts.onCancel) opts.onCancel();
  S.ghost = null;
  const tmp = `tmp-${Math.random().toString(36).slice(2)}`;
  const cal = extra.cal || A.defaultCalendar();
  const c = calendarOf(cal) || {};
  const start = opts.allDay ? at(opts.day, 0) : at(opts.day, opts.start);
  const end = opts.allDay ? at(opts.endDay, 0) : at(opts.day, opts.end);
  const made = { id: tmp, title: opts.title || "", cal, color: c.color || "#1a73e8", start, end, all_day: !!opts.allDay,
    day0: opts.day, day1: opts.allDay ? opts.endDay : dayOf(end, S.tz), attendees: [], rsvp: "", location: opts.location || "",
    organizer: { self: true }, can_edit: false, writable: true, transparency: "opaque" };
  S.pending.set(tmp, { made, saving: true });
  A.renderView();
  const event = { title: opts.title || "", all_day: !!opts.allDay, location: opts.location || undefined,
    start: opts.allDay ? opts.day : start, end: opts.allDay ? opts.endDay : end,
    ...(opts.rrule ? { recurrence: [`RRULE:${opts.rrule}`] } : {}), ...(extra.event || {}) };
  try {
    const r = await post("create", { cal, event, ...(extra.proposal ? { proposal: extra.proposal, changed: !!extra.changed } : {}) });
    S.pending.delete(tmp);
    S.events.push(r.event);
    A.renderView();
    toast("Event saved", "Undo", () => A.removeNow(r.event));
    A.load();
    A.loadState();                                   // (the account last used: where the next event goes)
    return r.event;
  } catch (err) {
    S.pending.delete(tmp);
    A.renderView();
    failed(err, "Couldn't save the event");
    return null;
  }
}

export async function saveMove(opts) {
  const o = opts.o;
  closeBubble(false);
  let scope = "this";
  if (o.series) {
    scope = await askScope("Change", ["this", "following", "all"]);
    if (!scope) { if (opts.onCancel) opts.onCancel(); A.renderView(); return; }
  }
  if (opts.onCancel) opts.onCancel();
  const was = { start: o.start, end: o.end, day0: o.day0, day1: o.day1 };
  const now = o.all_day
    ? { start: opts.start, end: opts.end, day0: dayOf(opts.start, S.tz), day1: dayOf(opts.end, S.tz) }
    : { start: opts.start, end: opts.end, day0: dayOf(opts.start, S.tz), day1: dayOf(opts.end, S.tz) };
  S.pending.set(o.id, { ...now, saving: true });
  A.renderView();
  const event = o.all_day ? { all_day: true, start: now.day0, end: now.day1 } : { all_day: false, start: opts.start, end: opts.end };
  try {
    await post("update", { id: o.id, account: o.account, scope, event });
    toast(opts.kind === "resize" ? "Event changed" : "Event moved", "Undo", async () => {
      const back = o.all_day ? { all_day: true, start: was.day0, end: was.day1 } : { all_day: false, start: was.start, end: was.end };
      const id = scope === "this" ? o.id : o.id;
      try { await post("update", { id, account: o.account, scope, event: back }); } catch (e) { failed(e, "Couldn't undo"); }
      A.load();
    });
    await A.load();
    S.pending.delete(o.id);
    A.renderView();
  } catch (err) {
    S.pending.delete(o.id);
    A.renderView();
    failed(err, "Couldn't move the event");
  }
}

export async function remove(o, ask = true) {
  if (!o || !o.writable) return;
  let scope = "this";
  if (o.series && ask) {
    scope = await askScope("Delete", ["this", "following", "all"]);
    if (!scope) return;
  }
  closePop();
  S.pending.set(o.id, { gone: true });
  if (scope !== "this") for (const x of S.events) if (x.series === o.series && (scope === "all" || x.start >= o.start)) S.pending.set(x.id, { gone: true });
  A.renderView();
  try {
    const r = await post("delete", { id: o.id, account: o.account, scope });
    toast("Event deleted", "Undo", async () => {
      try { await post("undo_delete", { pending: r.pending }); } catch (e) { failed(e, "Couldn't undo"); }
      for (const [k, v] of [...S.pending]) if (v.gone) S.pending.delete(k);
      A.renderView();
    }, 6000);
    setTimeout(() => { A.load().then(() => { for (const [k, v] of [...S.pending]) if (v.gone) S.pending.delete(k); A.renderView(); }); }, 7000);
  } catch (err) {
    for (const [k, v] of [...S.pending]) if (v.gone) S.pending.delete(k);
    A.renderView();
    failed(err, "Couldn't delete the event");
  }
}

export async function removeNow(o) {
  S.pending.set(o.id, { gone: true });
  A.renderView();
  try {
    await post("delete", { id: o.id, account: o.account, scope: "this", now: true });
  } catch (err) {
    failed(err, "Couldn't undo");
  }
  await A.load();
  S.pending.delete(o.id);
  A.renderView();
}

export async function rsvp(o, response, account = "") {
  let scope = "this";
  if (o.series) {
    scope = await askScope("Answer for", ["this", "all"]);
    if (!scope) return;
  }
  try {
    const r = await post("rsvp", { id: o.id, response, scope, ...(account ? { account } : {}) });
    const i = S.events.findIndex((x) => x.id === o.id);
    if (i >= 0) S.events[i] = r.event;
    A.renderView();
    if (S.pop && S.pop.id === o.id) refreshPop();
    toast(`Answered ${said[response]}`);
    A.loadState();
  } catch (err) {
    failed(err, "Couldn't send your answer");
  }
}

Object.assign(A, { reflow, openPop, closePop, refreshPop, openProposal, bubble, closeBubble, askScope, saveNew, saveMove, remove, removeNow, rsvp, changesOf, mailNote });
