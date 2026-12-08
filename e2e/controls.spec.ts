// Every control of the Calendar panel, clicked in the browser on the sample calendar (GALAXIA_CALENDAR_PROVIDER=sample,
// two made-up accounts: work and personal), each checked for what it says it does: in the panel, and in the backend's
// state (its routes, read as the panel reads them). CONTROLS.md lists them, each with the test that covers it here or
// in calendar.spec.ts. The sample is kept across the tests, and the engines, of one run: whatever a test changes it
// puts back, and what it makes has a title of its own.
import type { FrameLocator, Page } from "@playwright/test";
import { expect, test } from "./galaxia/test";
import { GATHERER } from "./galaxia/home";
import { alone, kitLoaded, openApp } from "./galaxia/app-panels";

async function opened(page: Page, size?: { width: number; height: number }) {
  if (size) await page.setViewportSize(size);
  await alone(page, "calendar");
  await page.goto("/");
  const got = await openApp(page, "Calendar", "calendar");
  await kitLoaded(got.panel);
  await expect(got.panel.locator("#app.ready")).toBeVisible();
  await reset(got.panel, got.instance);
  await got.panel.locator("#app").page().waitForTimeout(1000);   // (the panel told of the reset, and drawn again)
  await expect(got.panel.locator("#view .ev").first()).toBeVisible();
  await got.panel.locator("#title").click(); // (the panel's frame focused: its keys are its own)
  return got;
}

/** The sample as it starts, whatever an earlier test (or engine) that failed half way left: its two accounts as they
 * were named and coloured, their calendars shown as they come (the running club's not), the settings as they start,
 * and no asks or suggestions waiting. */
async function reset(panel: FrameLocator, instance: string) {
  let st = await api(panel, instance, "state");
  for (const a of st.accounts) if (![WORK, HOME].includes(a.email)) await api(panel, instance, "remove_account", { email: a.email });
  await api(panel, instance, "account", { email: WORK, label: "Work", color: "#1a73e8" });
  await api(panel, instance, "account", { email: HOME, label: "Personal", color: "#0b8043" });
  st = await api(panel, instance, "state");
  const shown = Object.fromEntries(st.calendars.map((c: { id: string; name: string }) => [c.id, c.name !== "Running club"]));
  await api(panel, instance, "settings", { ...DEFAULTS, shown, default_account: "", default_calendar: "" });
  for (const a of st.asks) await api(panel, instance, "drop_ask", { id: a.id });
  for (const p of st.proposals) await api(panel, instance, "proposal", { id: p.id, action: "discard" });
}

/** A route of the backend, as the panel asks it: GET (no body) or POST. */
async function api(panel: FrameLocator, instance: string, path: string, body?: object) {
  const q = new URLSearchParams({ gatherer: GATHERER, instance }).toString();
  return panel.locator("body").evaluate(async (_, [path, q, body]) => {
    const r = await fetch(`/api/${path}${path.includes("?") ? "&" : "?"}${q}`, body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    return r.json();
  }, [path, q, body ?? null] as const);
}

const own = (title: string) => `${title} · ${test.info().project.name}`;

/** Events of a title an earlier run of this test left (it failed half way) deleted first. */
async function gone(panel: FrameLocator, instance: string, title: string) {
  for (const o of (await api(panel, instance, `search?q=${encodeURIComponent(title)}`)).events || [])
    if (o.title === title) await api(panel, instance, "delete", { id: o.id, account: o.account, scope: "all", now: true });
}
const ev = (panel: FrameLocator, title: string) => panel.locator("#view [data-id]", { hasText: title }).first();
const WORK = "alex.rivera@example.com";
/** The settings the sample starts with (put back by a test that changes them). */
const DEFAULTS = { week_start: null, timezone: "", second_tz: "", default_length: 30, default_reminder: 10, tell_agents: "changes",
  work_start: "09:00", work_end: "17:00", brief_time: "07:30", work_days: [1, 2, 3, 4, 5], ai_quick_add: true, ai_find_time: true,
  ai_brief: true, ai_proposals: true, notify_system: true };
const HOME = "alex.rivera@personal.example";

test.afterEach(async ({ page }) => {
  await alone(page, "calendar", false);
});

test("the bar: menu, today, previous and next, the view menu, search, quick add", async ({ page }) => {
  const { panel } = await opened(page);
  const menu = panel.getByRole("button", { name: "Main menu: calendars" });
  await menu.click();
  await expect(panel.locator("#side")).toBeHidden();
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await menu.click();
  await expect(panel.locator("#side")).toBeVisible();
  const title = (await panel.locator("#title").textContent()) || "";
  await panel.getByRole("button", { name: /^Next period/ }).click();
  await expect(panel.locator("#title")).not.toHaveText(title);
  await panel.getByRole("button", { name: /^Previous period/ }).click();
  await panel.getByRole("button", { name: /^Previous period/ }).click();
  await expect(panel.locator("#title")).not.toHaveText(title);
  await panel.getByRole("button", { name: "Today", exact: true }).click();
  await expect(panel.locator("#title")).toHaveText(title);

  // the view menu: by mouse and by arrows; Esc closes it
  await panel.locator("#view-btn").click();
  const vm = panel.locator("#menu");
  await expect(vm.getByRole("menuitemradio", { name: /Week/ })).toBeFocused();
  await vm.press("ArrowDown");
  await expect(vm.getByRole("menuitemradio", { name: /Month/ })).toBeFocused();
  await vm.press("Enter");
  await expect(panel.locator("#view-name")).toHaveText("Month");
  for (const [name, shown] of [["Day", "Day"], ["Schedule", "Schedule"], ["3 days", "3 days"], ["Week", "Week"]]) {
    await panel.locator("#view-btn").click();
    await vm.getByRole("menuitemradio", { name: new RegExp(`^${name}`) }).click();
    await expect(panel.locator("#view-name")).toHaveText(shown);
  }
  await panel.locator("#view-btn").click();
  await vm.press("Escape");
  await expect(vm).toBeHidden();

  // search: the button opens it, a result opens its event, the button (or Esc) closes it
  await panel.getByRole("button", { name: "Search (/)" }).click();
  await panel.locator("#search-input").fill("onboarding");
  await panel.locator("#search-input").press("Enter");
  await expect(panel.locator("#view")).toContainText("1 result for “onboarding”");
  await panel.locator("#view .s-ev", { hasText: "Design review" }).click();
  await expect(panel.locator("#pop").getByRole("heading", { name: "Design review: onboarding flow" })).toBeVisible();
  await panel.locator("body").press("Escape");
  await panel.getByRole("button", { name: "Search (/)" }).click();
  await panel.getByRole("button", { name: "Search (/)" }).click();
  await expect(panel.locator("#search")).toBeHidden();
  await expect(panel.locator("#quick")).toBeVisible();

  // quick add: Esc clears it, then leaves it
  await panel.locator("#quick-input").fill("something");
  await panel.locator("#quick-input").press("Escape");
  await expect(panel.locator("#quick-input")).toHaveValue("");
  await panel.locator("#quick-input").press("Escape");
  await expect(panel.locator("#quick-input")).not.toBeFocused();
});

test("every key: views, moving, create, find, search, quick add, brief, palette, edit", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const body = panel.locator("body");
  for (const [k, shown] of [["d", "Day"], ["x", "3 days"], ["m", "Month"], ["a", "Schedule"], ["w", "Week"]]) {
    await body.press(k);
    await expect(panel.locator("#view-name")).toHaveText(shown);
  }
  const title = (await panel.locator("#title").textContent()) || "";
  for (const [fwd, back] of [["j", "k"], ["n", "p"], ["ArrowRight", "ArrowLeft"]]) {
    await body.press(fwd);
    await expect(panel.locator("#title")).not.toHaveText(title);
    await body.press(back);
    await expect(panel.locator("#title")).toHaveText(title);
  }
  await body.press("j");
  await body.press("t");
  await expect(panel.locator("#title")).toHaveText(title);
  await body.press("c");
  await expect(panel.locator("#editor")).toBeVisible();
  await expect(panel.locator("#e-title")).toBeFocused();
  await panel.locator("#editor").press("Escape");
  await expect(panel.locator("#editor")).toBeHidden();
  await body.press("f");
  await expect(panel.getByRole("tab", { name: "Find a time" })).toHaveAttribute("aria-selected", "true");
  await panel.locator("#editor").press("Escape");
  await body.press("/");
  await expect(panel.locator("#search-input")).toBeFocused();
  await panel.locator("#search-input").press("Escape");
  await expect(panel.locator("#search")).toBeHidden();
  await body.press("q");
  await expect(panel.locator("#quick-input")).toBeFocused();
  await panel.locator("#quick-input").press("Escape");
  await body.press("?");
  await expect(panel.locator("#palette")).toBeVisible();
  await panel.locator("#palette").press("Escape");
  await expect(panel.locator("#palette")).toBeHidden();
  await body.press("ControlOrMeta+k");
  await expect(panel.locator("#palette")).toBeVisible();
  await panel.locator("#palette").press("Escape");
  // e: the event picked edited
  await ev(panel, "Design review").click();
  await body.press("e");
  await expect(panel.locator("#e-title")).toHaveValue("Design review: onboarding flow");
  await panel.locator("#editor").press("Escape");
  // b: today's brief asked of the Calendar agent (held: it waits)
  await body.press("b");
  await expect(panel.locator("#brief")).toContainText("Writing your brief");
  const st = await api(panel, instance, "state");
  const asks = st.asks.filter((a: { kind: string }) => a.kind === "brief");
  expect(asks.length).toBeGreaterThan(0);
  for (const a of asks) await api(panel, instance, "drop_ask", { id: a.id });
});

test("the side column: create, the mini month, finding a time, the accounts' calendars", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const side = panel.locator("#side");
  await api(panel, instance, "settings", { shown: { [`${WORK}|team.product@group.example.com`]: true } });
  await side.getByRole("button", { name: "Create" }).click();
  await expect(panel.locator("#editor")).toBeVisible();
  await panel.getByRole("button", { name: "Close without saving" }).click();
  await expect(panel.locator("#editor")).toBeHidden();

  const month = (await side.locator(".mm-t").textContent()) || "";
  await side.getByRole("button", { name: "Next month" }).click();
  await expect(side.locator(".mm-t")).not.toHaveText(month);
  await side.getByRole("button", { name: "Previous month" }).click();
  await expect(side.locator(".mm-t")).toHaveText(month);
  await side.getByRole("button", { name: /October 20, 2026/ }).click();
  await expect(panel.locator("#title")).toHaveText("October 2026");
  await expect(panel.locator(".g-head.today")).toHaveCount(0);
  await panel.locator("body").press("t");

  // find a time: an address opens the editor's Find a time with them; words go to the Calendar agent
  await side.getByLabel(/Meet with/).fill("maya.chen@example.com");
  await side.getByLabel(/Meet with/).press("Enter");
  await expect(panel.getByRole("tab", { name: "Find a time" })).toHaveAttribute("aria-selected", "true");
  await expect(panel.locator(".fb-name")).toHaveCount(2);
  await panel.getByRole("button", { name: "Close without saving" }).click();
  await side.getByLabel(/Meet with/).fill("30 min with Maya next week");
  await side.getByLabel(/Meet with/).press("Enter");
  const tray = panel.locator("#tray");
  await expect(tray).toContainText("Finding a time: “30 min with Maya next week”");
  expect((await api(panel, instance, "state")).asks.map((a: { kind: string }) => a.kind)).toContain("find_time");
  await tray.getByRole("button", { name: "Cancel" }).click();
  await expect(tray).toBeHidden();
  expect((await api(panel, instance, "state")).asks.filter((a: { kind: string }) => a.kind === "find_time")).toEqual([]);

  // the calendars, grouped by account: a header folds its account's calendars; a checkbox hides a calendar
  const work = side.locator(".acct[data-account='alex.rivera@example.com']");
  await expect(work.locator(".acct-head")).toContainText("Work");
  await expect(work.locator(".acct-head")).toContainText(WORK);
  await expect(side.locator(".acct[data-account='alex.rivera@personal.example']")).toContainText("Family");
  await work.locator(".acct-head").click();
  await expect(work.locator(".acct-head")).toHaveAttribute("aria-expanded", "false");
  await expect(work.locator(".acct-cals")).toBeHidden();
  await work.locator(".acct-head").click();
  await expect(work.locator(".acct-cals")).toBeVisible();
  await expect(ev(panel, "Weekly planning")).toBeVisible();
  await work.getByText("Product team").click();
  await expect(panel.locator("#view [data-id]", { hasText: "Weekly planning" })).toHaveCount(0);
  await expect.poll(async () => (await api(panel, instance, "state")).calendars.find((c: { name: string }) => c.name === "Product team").shown).toBe(false);
  await work.getByText("Product team").click();
  await expect(ev(panel, "Weekly planning")).toBeVisible();
  await expect.poll(async () => (await api(panel, instance, "state")).calendars.find((c: { name: string }) => c.name === "Product team").shown).toBe(true);
  // the same by keyboard: a checkbox is focusable, Space toggles it
  await work.getByRole("checkbox").nth(1).focus();
  await work.getByRole("checkbox").nth(1).press("Space");
  await expect(panel.locator("#view [data-id]", { hasText: "Weekly planning" })).toHaveCount(0);
  await work.getByRole("checkbox").nth(1).press("Space");
  await expect(ev(panel, "Weekly planning")).toBeVisible();
});

test("an invitation answered from the side column", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const invite = panel.locator("#side .invite", { hasText: "Quarterly planning with Contoso" });
  test.skip(!(await invite.count()), "answered already, by an earlier engine of this run");
  await invite.locator(".invite-t").click();
  await expect(panel.locator("#pop").getByRole("heading", { name: "Quarterly planning with Contoso" })).toBeVisible();
  await panel.locator("body").press("Escape");
  await invite.getByRole("button", { name: "Yes" }).click();
  await expect(panel.locator("#toasts")).toContainText("Answered Yes");
  await expect(invite).toHaveCount(0);
  const st = await api(panel, instance, "state");
  expect(st.invitations.map((o: { title: string }) => o.title)).not.toContain("Quarterly planning with Contoso");
});

test("an event's popover: join, place, guests, mail, duplicate, edit, answer, close; no Prepare", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const pop = panel.locator("#pop");
  await ev(panel, "Design review").focus();
  await ev(panel, "Design review").press("Enter");                    // by keyboard
  await expect(pop.getByRole("heading", { name: "Design review: onboarding flow" })).toBeVisible();
  await expect(pop.getByRole("link", { name: "Join with Google Meet" })).toHaveAttribute("href", /^https:\/\/meet\.google\.com\//);
  await expect(pop.getByRole("link", { name: "Room 4B, 3rd floor" })).toHaveAttribute("href", /^https:\/\/www\.google\.com\/maps\/search\/\?api=1&query=Room%204B/);
  await expect(pop.getByRole("link", { name: "Email guests" })).toHaveAttribute("href", /^mailto:maya\.chen@example\.com,.*\?subject=Design%20review/);
  await pop.getByRole("button", { name: "Duplicate" }).click();
  await expect(panel.locator("#e-title")).toHaveValue("Design review: onboarding flow");
  await expect(panel.locator("#editor .e-guests")).toContainText("Maya Chen");
  await panel.getByRole("button", { name: "Close without saving" }).click();
  await ev(panel, "Design review").click();
  await pop.getByRole("button", { name: /^Edit event/ }).click();
  await expect(panel.locator("#e-title")).toHaveValue("Design review: onboarding flow");
  await panel.getByRole("button", { name: "Close without saving" }).click();

  // no Prepare any more: the "Tell the agent…" box in its place (its own test, below)
  await ev(panel, "Customer call: Northwind").focus();                 // (by keyboard: others may be drawn over it)
  await ev(panel, "Customer call: Northwind").press("Enter");
  await expect(pop.getByRole("textbox", { name: "Tell the agent" })).toBeVisible();
  await expect(pop.getByRole("button", { name: /Prepare|Write again|Ask again/ })).toHaveCount(0);
  await pop.getByRole("button", { name: "Close" }).click();
  await expect(pop).toBeHidden();

  // Going? on an event the user is a guest of: Maybe, then Yes again
  await ev(panel, "Roadmap sync").focus();                              // (Budget check-in is drawn over its middle)
  await ev(panel, "Roadmap sync").press("Enter");
  const going = pop.getByRole("group", { name: "Your answer" });
  await going.getByRole("button", { name: "Maybe" }).click();
  await expect(panel.locator("#toasts")).toContainText("Answered Maybe");
  await expect(going.getByRole("button", { name: "Maybe" })).toHaveAttribute("aria-pressed", "true");
  const occ = (await api(panel, instance, "event?id=roadmap")).event;
  expect(occ.rsvp).toBe("tentative");
  await going.getByRole("button", { name: "Yes" }).click();
  await expect(going.getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true");
  expect((await api(panel, instance, "event?id=roadmap")).event.rsvp).toBe("accepted");
  await panel.locator("body").press("Escape");
  await expect(pop).toBeHidden();
});

test("the event both accounts have: drawn once, marked with both", async ({ page }) => {
  const { panel, instance } = await opened(page);
  await expect(panel.locator("#view [data-id]", { hasText: "Team dinner" })).toHaveCount(1);
  const dinner = ev(panel, "Team dinner");
  await expect(dinner.locator(".ev-accts .acct-dot")).toHaveCount(2);
  await expect(dinner).toHaveAttribute("aria-label", /in Work and Personal/);
  await dinner.click();
  await expect(panel.locator("#pop")).toContainText("Also in Personal");
  await expect(panel.locator("#pop .p-guests")).toContainText("(you · Personal)");      // the personal account, a guest
  const occ = (await api(panel, instance, "event?id=teamdinner")).event;
  expect([occ.account, occ.accounts]).toEqual([WORK, [WORK, HOME]]);
  await panel.locator("body").press("Escape");
});

/** Where a node is on the page, once it is drawn and still (the grid is drawn again as its data comes). */
async function boxOf(node: import("@playwright/test").Locator) {
  await expect(node).toBeVisible();
  for (let i = 0; i < 40; i++) {
    try {
      await node.scrollIntoViewIfNeeded({ timeout: 1000 });
      const a = await node.boundingBox();
      await new Promise((r) => setTimeout(r, 80));
      const b = await node.boundingBox();
      if (a && b && a.x === b.x && a.y === b.y && a.height === b.height) return b;     // (still: not drawn again since)
    } catch { /* drawn again as it was measured: measured again */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("never still");
}

/** A drag with the mouse, from one point to another, in steps. */
async function drag(page: Page, from: { x: number; y: number }, to: { x: number; y: number }) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 8 });
  await page.mouse.up();
}

test("the week's grid: an event moved and resized by dragging, each saved or cancelled, and undone", async ({ page }) => {
  const { panel, instance } = await opened(page);
  // an event of this test's own, made by the API (a panel's create), to drag about
  const title = own("Drag me");
  await gone(panel, instance, title);
  await panel.locator("#quick-input").fill(`${title} Sat 1pm`);
  await panel.locator("#quick-input").press("Enter");
  await panel.locator("#bubble").getByRole("button", { name: "Save", exact: true }).click();
  await expect(panel.locator("#toasts")).toContainText("Event saved");
  const node = ev(panel, title);
  await expect(node).toBeVisible();
  await panel.locator(".grid-scroll").evaluate((n) => { n.scrollTop = 11 * 48; });
  let b = await boxOf(node);
  // moved an hour later: asked first; Cancel puts it back
  await drag(page, { x: b.x + b.width / 2, y: b.y + 10 }, { x: b.x + b.width / 2, y: b.y + 10 + 48 });
  const bubble = panel.locator("#bubble");
  await expect(bubble).toContainText("Move to");
  await bubble.getByRole("button", { name: "Cancel" }).click();
  await expect(bubble).toBeHidden();
  b = await boxOf(node);
  await drag(page, { x: b.x + b.width / 2, y: b.y + 10 }, { x: b.x + b.width / 2, y: b.y + 10 + 48 });
  await expect(bubble).toContainText("2 – 2:30pm");
  await bubble.getByRole("button", { name: "Save" }).click();
  await expect(panel.locator("#toasts")).toContainText("Event moved");
  const id = (await node.getAttribute("data-id")) || "";
  await expect.poll(async () => (await api(panel, instance, `event?id=${id}`)).event.start - (await api(panel, instance, `event?id=${id}`)).event.end)
    .toBe(-30 * 60000);
  // resized by its bottom edge: 30 more minutes
  b = await boxOf(node);
  await drag(page, { x: b.x + b.width / 2, y: b.y + b.height - 2 }, { x: b.x + b.width / 2, y: b.y + b.height - 2 + 24 });
  await expect(bubble).toContainText("Change to");
  await bubble.press("Escape");                                          // Esc: cancelled
  await expect(bubble).toBeHidden();
  b = await boxOf(node);
  await drag(page, { x: b.x + b.width / 2, y: b.y + b.height - 2 }, { x: b.x + b.width / 2, y: b.y + b.height - 2 + 24 });
  await expect(bubble).toContainText("Change to 2 – 3pm");
  await bubble.getByRole("button", { name: "Save" }).click();
  await expect(panel.locator("#toasts")).toContainText("Event changed");
  await expect.poll(async () => { const o = (await api(panel, instance, `event?id=${id}`)).event; return (o.end - o.start) / 60000; }).toBe(60);
  await panel.locator("#toasts").getByRole("button", { name: "Undo" }).click();      // the toast's Undo
  await expect.poll(async () => { const o = (await api(panel, instance, `event?id=${id}`)).event; return (o.end - o.start) / 60000; }).toBe(30);
  // deleted, from its popover's button
  await node.click();
  await panel.locator("#pop").getByRole("button", { name: "Delete event" }).click();
  await expect(panel.locator("#view [data-id]", { hasText: title })).toHaveCount(0);
  await panel.locator("#toasts").getByRole("button", { name: "Dismiss" }).click();  // the toast's Dismiss
  await expect(panel.locator("#toasts .toast")).toHaveCount(0);
});

test("the all-day row: made by dragging across days, More options, the day's number", async ({ page }) => {
  const { panel } = await opened(page);
  const cells = panel.locator(".ad-cell");
  const a = await boxOf(cells.nth(1)), c = await boxOf(cells.nth(2));
  await drag(page, { x: a.x + a.width / 2, y: a.y + 10 }, { x: c.x + c.width / 2, y: c.y + 10 });
  const bubble = panel.locator("#bubble");
  await expect(bubble).toBeVisible();
  await expect(bubble.locator(".b-when")).toContainText("–");                     // two days
  await bubble.getByLabel("Title").fill(own("Conference"));
  await bubble.getByRole("button", { name: "More options" }).click();              // the full editor, with it
  await expect(panel.locator("#e-title")).toHaveValue(own("Conference"));
  await expect(panel.getByRole("checkbox", { name: "All day" })).toBeChecked();
  await panel.getByRole("button", { name: "Close without saving" }).click();
  await expect(panel.locator("#view [data-id]", { hasText: own("Conference") })).toHaveCount(0);
  // the day's number opens it in Day view
  await panel.locator(".g-num").nth(3).click();
  await expect(panel.locator("#view-name")).toHaveText("Day");
  await expect(panel.locator(".g-head")).toHaveCount(1);
  await panel.locator("body").press("w");
});

test("month: a day's number, a cell clicked to add an all-day event, an event dragged to another day", async ({ page }) => {
  const { panel, instance } = await opened(page);
  await gone(panel, instance, own("Month day"));
  await panel.locator("body").press("m");
  await expect(panel.locator(".mcell").first()).toBeVisible();
  await panel.locator(".mcell:not(.other) .m-num").nth(14).click();
  await expect(panel.locator("#view-name")).toHaveText("Day");
  await expect(panel.locator("#title")).toContainText("15");
  await panel.locator("body").press("m");
  const cell = panel.locator(".mcell:not(.other)").nth(20);
  await expect(cell).toBeVisible();
  const box = await boxOf(cell);
  await page.mouse.click(box.x + box.width / 2, box.y + box.height - 8);
  const bubble = panel.locator("#bubble");
  await expect(bubble).toBeVisible();
  await bubble.getByLabel("Title").fill(own("Month day"));
  await bubble.getByLabel("Title").press("Enter");
  const made = panel.locator(".mev", { hasText: own("Month day") });
  await expect(made).toBeVisible();
  // dragged a day on: asked, saved
  const mb = await boxOf(made);
  const next = await boxOf(panel.locator(".mcell:not(.other)").nth(21));
  await drag(page, { x: mb.x + 20, y: mb.y + mb.height / 2 }, { x: next.x + next.width / 2, y: next.y + next.height - 10 });
  await expect(bubble).toContainText("Move to");
  await bubble.getByRole("button", { name: "Save" }).click();
  await expect(panel.locator("#toasts")).toContainText("Event moved");
  await made.click();
  await panel.locator("#pop").getByRole("button", { name: "Delete event" }).click();
  await expect(made).toHaveCount(0);
  // "N more": a crowded day opens in Day view
  const more = panel.locator(".m-more").first();
  if (await more.count()) {
    await more.click();
    await expect(panel.locator("#view-name")).toHaveText("Day");
  }
  await panel.locator("body").press("w");
});

test("schedule: a day's date, an event's row, Show more", async ({ page }) => {
  const { panel } = await opened(page);
  await panel.locator("body").press("a");
  const days = panel.locator(".s-day");
  await expect(days.first()).toBeVisible();
  const n = await days.count();
  await panel.getByRole("button", { name: "Show more" }).click();
  await expect.poll(() => days.count()).toBeGreaterThan(n);
  const row = panel.locator(".s-ev", { hasText: "Design review" }).first();
  await row.click();
  await expect(panel.locator("#pop").getByRole("heading", { name: "Design review: onboarding flow" })).toBeVisible();
  await panel.locator("body").press("Escape");
  await row.focus();
  await row.press("Enter");
  await expect(panel.locator("#pop")).toBeVisible();
  await panel.locator("body").press("Escape");
  await panel.locator(".s-day.today .s-date").click();
  await expect(panel.locator("#view-name")).toHaveText("Day");
  await panel.locator("body").press("w");
});

test("a repeating event: the scope asked, Cancel and OK, by mouse and keyboard", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const standup = ev(panel, "Weekly planning");                 // (a series the user organizes)
  await standup.click();
  await panel.locator("#pop").getByRole("button", { name: /^Edit event/ }).click();
  await panel.locator("#editor").getByLabel("Location").fill("Room 9");
  await panel.locator("#editor").getByRole("button", { name: "Save", exact: true }).click();
  const modal = panel.locator("#modal");
  await expect(modal.getByRole("heading", { name: "Edit recurring event" })).toBeVisible();
  await modal.getByRole("button", { name: "Cancel" }).click();
  await expect(modal).toBeHidden();
  await expect(panel.locator("#editor")).toBeVisible();                            // still editing
  await panel.locator("#editor").getByRole("button", { name: "Save", exact: true }).click();
  await modal.getByRole("radio", { name: "This event" }).check();
  await modal.getByRole("button", { name: "OK" }).click();
  await expect(panel.locator("#toasts")).toContainText("Event saved");
  const id = (await standup.getAttribute("data-id")) || "";
  expect((await api(panel, instance, `event?id=${id}`)).event.location).toBe("Room 9");
  // put back, by keyboard: Enter takes the radio picked
  await standup.click();
  await panel.locator("#pop").getByRole("button", { name: /^Edit event/ }).click();
  await panel.locator("#editor").getByLabel("Location").fill("Room 2A");
  await panel.locator("#editor").getByLabel("Location").press("ControlOrMeta+Enter");
  await expect(modal).toBeVisible();
  await modal.getByRole("radio", { name: "This event" }).press("Enter");
  await expect(panel.locator("#toasts")).toContainText("Event saved");
  expect((await api(panel, instance, `event?id=${id}`)).event.location).toBe("Room 2A");
});

test("the editor: every field, the calendar picker by account, Find a time, saved and read back", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const title = own("Editor check");
  await gone(panel, instance, title);
  await panel.locator("body").press("c");
  const ed = panel.locator("#editor");
  await ed.getByLabel("Title").fill(title);
  // when: dates, times, all day on and off, the time zone, repeat presets and a custom rule
  await ed.getByLabel("Start date").fill("2026-10-06");
  await ed.getByLabel("Start date").dispatchEvent("change");
  await ed.getByLabel("Start time").fill("13:00");
  await ed.getByLabel("Start time").dispatchEvent("change");
  await ed.getByLabel("End time").fill("14:30");
  await ed.getByLabel("End time").dispatchEvent("change");
  await ed.getByRole("checkbox", { name: "All day" }).check();
  await expect(ed.getByLabel("End date")).toBeVisible();
  await expect(ed.getByLabel("Start time")).toHaveCount(0);
  await ed.getByRole("checkbox", { name: "All day" }).uncheck();
  await expect(ed.getByLabel("Start time")).toHaveValue("13:00");
  await ed.getByLabel("Time zone").selectOption("Europe/Lisbon");
  await ed.getByLabel("Repeat").selectOption("custom");
  const custom = ed.getByRole("group", { name: "Custom repeat" });
  await custom.getByLabel("Unit").selectOption("MONTHLY");
  await expect(custom.getByRole("button", { name: "Thursday" })).toHaveCount(0);
  await custom.getByLabel("Unit").selectOption("WEEKLY");
  await expect(custom.getByRole("button", { name: "Tuesday" })).toHaveAttribute("aria-pressed", "true");   // the event's day
  await custom.getByLabel("Interval").fill("2");
  await custom.getByLabel("Interval").dispatchEvent("change");
  await custom.getByRole("button", { name: "Thursday" }).click();
  await expect(custom.getByRole("button", { name: "Thursday" })).toHaveAttribute("aria-pressed", "true");
  await custom.getByLabel("Ends", { exact: true }).selectOption("on");
  await expect(custom.getByLabel("Ends on")).toBeVisible();
  await custom.getByLabel("Ends", { exact: true }).selectOption("after");
  await custom.getByLabel("Occurrences").fill("4");
  await custom.getByLabel("Occurrences").dispatchEvent("change");
  await expect(custom).toContainText("Every 2 weeks on Tuesday, Thursday, 4 times");
  // details: place, video on and off, notifications, the calendar (by account), colour, busy, visibility, description
  await ed.getByLabel("Location").fill("Room 7");
  await ed.getByRole("button", { name: "Add Google Meet video conferencing" }).click();
  await ed.getByRole("button", { name: "Don't add video conferencing" }).click();
  await ed.getByRole("button", { name: "Add Google Meet video conferencing" }).click();
  await ed.getByRole("button", { name: "Add notification" }).click();
  await expect(ed.getByLabel("Notify before")).toHaveCount(2);
  await ed.getByLabel("Notify before").nth(1).fill("2");
  await ed.getByLabel("Notify before").nth(1).dispatchEvent("change");
  await ed.locator(".rem").nth(1).getByLabel("Unit").selectOption("60");
  await ed.getByRole("button", { name: "Remove notification" }).first().click();
  await expect(ed.getByLabel("Notify before")).toHaveCount(1);
  const picker = ed.getByLabel("Calendar", { exact: true });
  await expect(picker.locator("optgroup")).toHaveCount(2);
  await expect(picker.locator("optgroup").first()).toHaveAttribute("label", `Work · ${WORK}`);
  await expect(picker.locator("optgroup").nth(1)).toHaveAttribute("label", `Personal · ${HOME}`);
  await picker.selectOption(`${HOME}|family.rivera@group.example.com`);
  await ed.getByLabel("Event color").selectOption("10");
  await ed.getByLabel("Show as").selectOption("transparent");
  await ed.getByLabel("Visibility").selectOption("private");
  await ed.getByLabel("Description").fill("Bring the plans");
  // guests: from people met, by arrows and Enter, and typed; one removed; permissions
  await ed.getByLabel("Add guests").fill("leo");
  await expect(ed.getByRole("option", { name: /Leo Park/ })).toBeVisible();
  await ed.getByLabel("Add guests").press("ArrowDown");
  await ed.getByLabel("Add guests").press("ArrowUp");
  await ed.getByLabel("Add guests").press("Enter");
  await expect(ed.locator(".e-guests")).toContainText("Leo Park");
  await ed.getByLabel("Add guests").fill("nadia@example.org");
  await ed.getByLabel("Add guests").press(",");
  await expect(ed.locator(".e-guests")).toContainText("nadia@example.org");
  await ed.getByLabel("Add guests").fill("not an address");
  await ed.getByLabel("Add guests").press("Enter");
  await expect(panel.locator("#toasts")).toContainText("isn't an email address");
  await ed.getByRole("button", { name: "Remove nadia@example.org" }).click();
  await expect(ed.locator(".e-guests")).not.toContainText("nadia@example.org");
  await ed.getByRole("checkbox", { name: "Modify event" }).check();
  await ed.getByRole("checkbox", { name: "See guest list" }).uncheck();
  // Find a time: the next day, a suggested time, a time clicked in the grid, back to the details
  await ed.getByRole("tab", { name: "Find a time" }).click();
  await expect(ed.locator(".fb-name")).toHaveCount(2);
  await ed.getByRole("button", { name: "Next day" }).click();
  await ed.getByRole("button", { name: "Previous day" }).click();
  await expect(ed.locator(".fb-slots .chip").first()).toBeVisible();
  await ed.locator(".fb-slots .chip").first().click();
  const fb = ed.locator(".fb");
  const box = await boxOf(fb);
  await page.mouse.click(box.x + box.width * 0.6, box.y + 30 + (13 - 7) * 36 + 2);   // 13:00
  await expect(ed.getByLabel("Start time")).toHaveValue("13:00");
  await ed.getByRole("tab", { name: "Event details" }).click();
  await ed.getByRole("button", { name: "Save", exact: true }).click();
  await expect(ed).toBeHidden();
  await expect(panel.locator("#toasts")).toContainText("Event saved");
  // read back from the backend: written to the personal account's Family calendar, as picked
  const found = (await api(panel, instance, `search?q=${encodeURIComponent(title)}`)).events;
  expect(found.length).toBe(1);
  const o = found[0];
  expect([o.account, o.cal, o.location, o.colorId, o.transparency, o.visibility, o.description, o.guestsCanModify, o.guestsCanSeeOtherGuests])
    .toEqual([HOME, `${HOME}|family.rivera@group.example.com`, "Room 7", "10", "transparent", "private", "Bring the plans", true, false]);
  expect(o.recurrence[0]).toMatch(/^RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=(TU,TH|TH,TU);COUNT=4$/);
  expect(o.attendees.map((a: { email: string }) => a.email)).toContain("leo.park@example.com");
  expect(o.video && o.video.kind).toBe("meet");
  expect(o.reminders).toEqual({ useDefault: false, overrides: [{ method: "popup", minutes: 120 }] });
  expect(o.tzid).toBe("Europe/Lisbon");
  // an existing event's picker: only its own account's calendars
  await api(panel, instance, "delete", { id: o.id, account: o.account, scope: "all", now: true });
  await ev(panel, "Lunch with Leo").click();
  await panel.locator("#pop").getByRole("button", { name: /^Edit event/ }).click();
  await expect(ed.getByLabel("Calendar", { exact: true }).locator("option")).toHaveText(["Alex Rivera · Work", "Product team · Work"]);
  // the editor's AI line: Find a time with AI asks the agent, and closes the editor
  await ed.getByRole("tab", { name: "Find a time" }).click();
  await ed.getByLabel("Find a time with AI").fill("an hour with Leo next week");
  await ed.getByRole("button", { name: "Ask" }).click();
  await expect(ed).toBeHidden();
  await expect(panel.locator("#tray")).toContainText("Finding a time: “an hour with Leo next week”");
  await panel.locator("#tray").getByRole("button", { name: "Cancel" }).click();
});

test("the editor saved by ⌘Enter, closed without saving by its button and Esc", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const title = own("Saved by keys");
  await gone(panel, instance, title);
  await panel.locator("body").press("c");
  const ed = panel.locator("#editor");
  await ed.getByLabel("Title").fill("not saved");
  await ed.getByRole("button", { name: "Close without saving" }).click();
  await expect(ed).toBeHidden();
  await panel.locator("body").press("c");
  await ed.getByLabel("Title").fill("not saved either");
  await ed.getByLabel("Title").press("Escape");
  await expect(ed).toBeHidden();
  await panel.locator("body").press("c");
  await ed.getByLabel("Title").fill(title);
  await ed.getByLabel("Title").press("ControlOrMeta+Enter");
  await expect(ed).toBeHidden();
  const found = (await api(panel, instance, `search?q=${encodeURIComponent(title)}`)).events;
  expect(found.map((o: { title: string }) => o.title)).toEqual([title]);
  expect((await api(panel, instance, `search?q=${encodeURIComponent("not saved")}`)).events).toEqual([]);
  await api(panel, instance, "delete", { id: found[0].id, account: found[0].account, now: true });
});

test("settings: every switch and choice saved to the backend, and put back", async ({ page }) => {
  const { panel, instance } = await opened(page);
  await panel.getByRole("button", { name: "Calendar settings" }).click();
  const set = panel.locator("#settings");
  await expect(set).toBeVisible();
  const saved = async (k: string) => (await api(panel, instance, "state")).settings[k];
  const choices: [string, string, string, unknown][] = [
    ["Week starts on", "week_start", "6", 6], ["Time zone", "timezone", "Asia/Tokyo", "Asia/Tokyo"],
    ["Second time zone", "second_tz", "Europe/Lisbon", "Europe/Lisbon"], ["Default length", "default_length", "45", 45],
    ["Default notification", "default_reminder", "30", 30], ["Tell agents about", "tell_agents", "none", "none"],
  ];
  for (const [label, k, v, want] of choices) {
    await set.getByLabel(label, { exact: true }).focus();
    await set.getByLabel(label, { exact: true }).selectOption(v);
    await expect.poll(() => saved(k)).toEqual(want);
    await expect(set.getByLabel(label, { exact: true })).toBeFocused();            // (drawn again, the focus kept)
  }
  await expect(panel.locator(".g-tz2")).toBeVisible();                              // the second zone in the grid
  for (const [label, k, v] of [["Working hours start", "work_start", "08:00"], ["Working hours end", "work_end", "18:30"], ["Daily brief time", "brief_time", "06:45"]] as const) {
    await set.getByLabel(label).fill(v);
    await set.getByLabel(label).dispatchEvent("change");
    await expect.poll(() => saved(k)).toBe(v);
  }
  await set.getByRole("button", { name: "Sat" }).click();
  await expect.poll(() => saved("work_days")).toEqual([1, 2, 3, 4, 5, 6]);
  await expect(set.getByRole("button", { name: "Sat" })).toHaveAttribute("aria-pressed", "true");
  await expect(set.getByRole("switch", { name: /Meeting prep/ })).toHaveCount(0);           // (gone: "Tell agent" instead)
  for (const [name, k] of [["Quick add with AI", "ai_quick_add"], ["Find a time with AI", "ai_find_time"], ["Daily brief", "ai_brief"],
    ["Agents' suggestions", "ai_proposals"], ["Notifications on the computer", "notify_system"]]) {
    const sw = set.getByRole("switch", { name: new RegExp(`^${name.replace(/[']/g, ".")}`) });
    await sw.press("Space");                                                       // by keyboard
    await expect.poll(() => saved(k)).toBe(false);
    await expect(sw).toBeFocused();
  }
  // off: the brief's button and the find-a-time placeholder follow
  await set.getByRole("button", { name: "Close settings" }).click();
  await expect(panel.locator("#brief .btn.ai")).toHaveCount(0);
  await expect(panel.locator("#meet-input")).toHaveAttribute("placeholder", "Meet with… (email)");
  // put back, as the sample starts
  await api(panel, instance, "settings", DEFAULTS);
  await expect(panel.locator("#brief")).toContainText(/Brief me|Again|Writing your brief/);
  // the settings close by Esc too
  await panel.getByRole("button", { name: "Calendar settings" }).click();
  await set.press("Escape");
  await expect(set).toBeHidden();
});

test("accounts: added, named, coloured, made the default, a calendar hidden there, removed", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const accounts = async () => (await api(panel, instance, "state")).accounts as { email: string; label: string; color: string; status: string }[];
  // (an earlier run that failed half way left the third sample account: removed first)
  if ((await accounts()).some((a) => a.email === "alex@studio.example")) await api(panel, instance, "remove_account", { email: "alex@studio.example" });
  await panel.getByRole("button", { name: "Calendar settings" }).click();
  const set = panel.locator("#settings");
  await set.getByRole("button", { name: "Add account" }).click();
  await expect(panel.locator("#toasts")).toContainText("Added alex@studio.example");
  await expect.poll(async () => (await accounts()).map((a) => `${a.email} ${a.status}`)).toEqual(
    [`${WORK} connected`, `${HOME} connected`, "alex@studio.example connected"]);
  const row = set.locator(".acct-row[data-account='alex@studio.example']");
  await expect(row).toContainText("Connected");
  await expect(panel.locator("#side .acct[data-account='alex@studio.example']")).toContainText("Studio");
  await expect(ev(panel, "Studio sync")).toBeVisible();
  // its name and colour
  await row.getByLabel("Name of alex@studio.example").fill("Side project");
  await row.getByLabel("Name of alex@studio.example").press("Enter");
  await expect.poll(async () => (await accounts()).find((a) => a.email === "alex@studio.example")!.label).toBe("Side project");
  await expect(panel.locator("#side .acct[data-account='alex@studio.example'] .acct-label")).toHaveText("Side project");
  await row.getByLabel(/Colour of/).selectOption("#d81b60");
  await expect.poll(async () => (await accounts()).find((a) => a.email === "alex@studio.example")!.color).toBe("#d81b60");
  // new events go to it: its primary, or one of its calendars
  await set.getByLabel("Default account").selectOption("alex@studio.example");
  await expect.poll(async () => (await api(panel, instance, "state")).default_cal).toBe("alex@studio.example|alex@studio.example");
  await expect(set.getByLabel("Default calendar").locator("option")).toHaveText(["Its primary calendar", "Alex Rivera"]);
  await set.getByLabel("Default calendar").selectOption("alex@studio.example|alex@studio.example");
  await expect.poll(async () => (await api(panel, instance, "state")).settings.default_calendar).toBe("alex@studio.example|alex@studio.example");
  await set.getByRole("button", { name: "Close settings" }).click();
  await panel.locator("body").press("c");
  await expect(panel.locator("#editor").getByLabel("Calendar", { exact: true })).toHaveValue("alex@studio.example|alex@studio.example");
  await panel.locator("#editor").press("Escape");
  // a calendar of it hidden, from the settings' list
  await panel.getByRole("button", { name: "Calendar settings" }).click();
  await set.locator(".set-acct", { hasText: "Side project" }).getByText("Alex Rivera").click();
  await expect(panel.locator("#view [data-id]", { hasText: "Studio sync" })).toHaveCount(0);
  // removed: asked first (Cancel keeps it), then gone with its calendars
  await row.getByRole("button", { name: "Remove" }).click();
  const modal = panel.locator("#modal");
  await expect(modal.getByRole("heading", { name: "Remove Side project?" })).toBeVisible();
  await modal.getByRole("button", { name: "Cancel" }).click();
  await expect((await accounts()).length).toBe(3);
  await row.getByRole("button", { name: "Remove" }).click();
  await modal.getByRole("button", { name: "Remove" }).click();
  await expect(panel.locator("#toasts")).toContainText("Removed Side project");
  await expect.poll(async () => (await accounts()).map((a) => a.email)).toEqual([WORK, HOME]);
  await expect(panel.locator("#side .acct[data-account='alex@studio.example']")).toHaveCount(0);
  const st = await api(panel, instance, "state");
  expect([st.settings.default_account, st.settings.default_calendar]).toEqual(["", ""]);
  expect(st.calendars.some((c: { account: string }) => c.account === "alex@studio.example")).toBe(false);
  // the work account renamed and put back
  await set.getByLabel(`Name of ${WORK}`).fill("Office");
  await set.getByLabel(`Name of ${WORK}`).dispatchEvent("change");
  await expect(panel.locator("#side .acct[data-account='alex.rivera@example.com'] .acct-label")).toHaveText("Office");
  await api(panel, instance, "account", { email: WORK, label: "Work" });
});

test("the command palette: filtered, by arrows, and every command run", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const pal = panel.locator("#palette");
  const run = async (name: string) => {
    await panel.locator("body").press("ControlOrMeta+k");
    await pal.getByLabel("Command").fill(name);
    await expect(pal.getByRole("option").first()).toContainText(name);
    await pal.getByLabel("Command").press("Enter");
    await expect(pal).toBeHidden();
  };
  // arrows and a click
  await panel.locator("body").press("ControlOrMeta+k");
  await expect(pal.getByRole("option")).toHaveCount(19);
  await pal.getByLabel("Command").press("ArrowDown");
  await expect(pal.getByRole("option").nth(1)).toHaveAttribute("aria-selected", "true");
  await pal.getByLabel("Command").press("ArrowUp");
  await expect(pal.getByRole("option").nth(0)).toHaveAttribute("aria-selected", "true");
  await pal.getByRole("option", { name: /Month view/ }).click();
  await expect(panel.locator("#view-name")).toHaveText("Month");
  await panel.locator("body").press("ControlOrMeta+k");
  await pal.click({ position: { x: 5, y: 5 } });                                   // outside: closed
  await expect(pal).toBeHidden();
  for (const [cmd, shown] of [["Day view", "Day"], ["Week view", "Week"], ["Schedule view", "Schedule"], ["3-day view", "3 days"], ["Week view", "Week"]]) {
    await run(cmd);
    await expect(panel.locator("#view-name")).toHaveText(shown);
  }
  const title = (await panel.locator("#title").textContent()) || "";
  await run("Next period");
  await expect(panel.locator("#title")).not.toHaveText(title);
  await run("Previous period");
  await run("Previous period");
  await run("Today");
  await expect(panel.locator("#title")).toHaveText(title);
  await run("Create event");
  await expect(panel.locator("#editor")).toBeVisible();
  await panel.locator("#editor").press("Escape");
  await run("Find a time");
  await expect(panel.getByRole("tab", { name: "Find a time" })).toHaveAttribute("aria-selected", "true");
  await panel.locator("#editor").press("Escape");
  await run("Quick add in plain words");
  await expect(panel.locator("#quick-input")).toBeFocused();
  await panel.locator("#quick-input").press("Escape");
  await run("Search events");
  await expect(panel.locator("#search-input")).toBeFocused();
  await panel.locator("#search-input").press("Escape");
  await ev(panel, "Design review").click();
  await run("Edit the selected event");
  await expect(panel.locator("#e-title")).toHaveValue("Design review: onboarding flow");
  await panel.locator("#editor").press("Escape");
  const title2 = own("Palette delete");
  await gone(panel, instance, title2);
  await api(panel, instance, "create", { cal: "", event: { title: title2, start: "2026-10-01T15:00", end: "2026-10-01T15:30" } });
  await panel.locator("body").press("t");
  await ev(panel, title2).click();
  await run("Delete the selected event");
  await expect(panel.locator("#view [data-id]", { hasText: title2 })).toHaveCount(0);
  await run("Show or hide the calendars");
  await expect(panel.locator("#side")).toBeHidden();
  await run("Show or hide the calendars");
  await expect(panel.locator("#side")).toBeVisible();
  const before = (await api(panel, instance, "state")).setup.last_sync;
  await run("Sync now");
  await expect(panel.locator("#toasts")).toContainText("Synced");
  await expect.poll(async () => (await api(panel, instance, "state")).setup.last_sync).toBeGreaterThan(before);
  await run("Settings");
  await expect(panel.locator("#settings")).toBeVisible();
  await panel.locator("#settings").press("Escape");
  await run("Brief me on today");
  await expect(panel.locator("#brief")).toContainText("Writing your brief");
  await run("Add an account");
  await expect(panel.locator("#toasts")).toContainText("Added alex@studio.example");
  await api(panel, instance, "remove_account", { email: "alex@studio.example" });
});

test("agents' suggestions: accepted, edited and discarded, from the tray and the popover", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const propose = async (args: object) => {
    const got = await (await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "propose", args } })).json();
    expect(got.isError).toBeFalsy();
    return got.content[0].text as string;
  };
  for (const p of (await api(panel, instance, "state")).proposals) await api(panel, instance, "proposal", { id: p.id, action: "discard" });
  const tray = panel.locator("#tray");
  // a new event, to the personal account named: the card says where; edited in the editor, then saved
  const title = own("Haircut");
  await gone(panel, instance, title);
  const said = await propose({ action: "create", title, start: "2026-10-02T12:00", end: "2026-10-02T12:30", account: HOME, why: "you asked" });
  expect(said).toContain(`in the calendar "Alex Rivera" of ${HOME}`);
  await expect(tray).toContainText(title);
  await expect(tray).toContainText(`To Alex Rivera · Personal`);
  await tray.getByRole("button", { name: "Edit" }).click();
  const ed = panel.locator("#editor");
  await expect(ed.getByLabel("Title")).toHaveValue(title);
  await expect(ed.getByLabel("Calendar", { exact: true })).toHaveValue(`${HOME}|${HOME}`);
  await ed.getByLabel("Location").fill("Main St");
  await ed.getByRole("button", { name: "Save", exact: true }).click();
  await expect(tray).toBeHidden();
  const made = (await api(panel, instance, `search?q=${encodeURIComponent(title)}`)).events[0];
  expect([made.account, made.location]).toEqual([HOME, "Main St"]);
  // a move: the event marked moving; its popover's banner discards it
  await propose({ action: "change", event: made.id, start: "2026-10-02T13:00", end: "2026-10-02T13:30", why: "a clash" });
  await expect(tray).toContainText(`Move “${title}”`);
  await tray.locator(".card-t").click();                                           // the card's title: shown in the grid
  await expect(panel.locator("#pop")).toContainText("Suggested by");
  await panel.locator("#pop").getByRole("button", { name: "Discard" }).click();
  await expect(tray).toBeHidden();
  expect((await api(panel, instance, `event?id=${made.id}`)).event.start).toBe(made.start);
  // a deletion, accepted from the event's own popover
  await propose({ action: "delete", event: made.id, why: "cancelled" });
  await ev(panel, title).click();
  await expect(panel.locator("#pop .p-prop")).toContainText("suggests deleting this event");
  await panel.locator("#pop .p-prop").getByRole("button", { name: "Accept" }).click();
  await expect(panel.locator("#view [data-id]", { hasText: title })).toHaveCount(0);
  // find a time: the Calendar agent's slots for one ask, together; a chip shows one, Pick opens the editor, Discard all
  // lets them go
  const t2 = own("Slot");
  const ask = (await api(panel, instance, "ask", { kind: "find_time", text: "30 min with Maya on Monday" })).ask;
  await propose({ action: "create", title: t2, start: "2026-10-05T10:00", end: "2026-10-05T10:30", request: ask.id });
  await propose({ action: "create", title: t2, start: "2026-10-05T14:00", end: "2026-10-05T14:30", request: ask.id });
  await expect(tray).toContainText("Times for “30 min with Maya on Monday”");
  await expect(tray.locator(".slot")).toHaveCount(2);
  await tray.locator(".slot .chip").first().click();
  await expect(panel.locator("#pop")).toContainText("Suggested by");
  await panel.locator("#pop").getByRole("button", { name: "Close" }).click();
  await tray.getByRole("button", { name: "Pick" }).first().click();
  await expect(ed.getByLabel("Title")).toHaveValue(t2);
  await ed.press("Escape");
  await tray.getByRole("button", { name: "Discard all" }).click();
  await expect(tray).toBeHidden();
  expect((await api(panel, instance, "state")).proposals).toEqual([]);
  // the ghost's own popover: Accept
  const t3 = own("Ghost accepted");
  await gone(panel, instance, t3);
  await propose({ action: "create", title: t3, start: "2026-10-01T18:00", end: "2026-10-01T18:30" });
  await panel.locator("body").press("t");
  await panel.locator("#view .ev.ghost", { hasText: t3 }).click();
  await panel.locator("#pop").getByRole("button", { name: "Accept" }).click();
  await expect(panel.locator("#view .ev:not(.ghost)", { hasText: t3 })).toBeVisible();
  const acc = (await api(panel, instance, `search?q=${encodeURIComponent(t3)}`)).events[0];
  await api(panel, instance, "delete", { id: acc.id, account: acc.account, now: true });
});

test("the Calendar agent's answers in the tray: a reply dismissed", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const ask = (await api(panel, instance, "ask", { kind: "quick_add", text: "something it can't read" })).ask;
  const tray = panel.locator("#tray");
  await expect(tray).toContainText("Reading “something it can't read”");
  const got = await (await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "note",
    args: { kind: "reply", text: "That isn't an event: no time or day.", request: ask.id } } })).json();
  expect(got.isError).toBeFalsy();
  await expect(tray).toContainText("That isn't an event");
  await tray.getByRole("button", { name: "Dismiss" }).click();
  await expect(tray).toBeHidden();
});

test("the brief: folded and unfolded by its title and its caret, Brief me", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const brief = panel.locator("#brief");
  await expect(brief).toContainText("Your day");
  await expect(brief).toContainText("conflicts");
  const tog = brief.locator(".brief-tog");
  const open = (await tog.getAttribute("aria-expanded")) === "true";
  await tog.click();
  await expect(tog).toHaveAttribute("aria-expanded", String(!open));
  await brief.locator(".brief-caret").click();
  await expect(tog).toHaveAttribute("aria-expanded", String(open));
  if (!open) await tog.click();
  await expect(brief.locator(".facts")).toContainText("Conflict across accounts");                 // work and personal
  await brief.getByRole("button", { name: /Brief me|Again/ }).click();
  await expect(brief).toContainText("Writing your brief");
  expect((await api(panel, instance, "state")).asks.some((a: { kind: string }) => a.kind === "brief")).toBe(true);
});

test("Going? on the event both accounts have: answered as the account invited", async ({ page }) => {
  const { panel, instance } = await opened(page);
  await ev(panel, "Team dinner").click();
  const going = panel.locator("#pop").getByRole("group", { name: "Your answer" });
  await going.getByRole("button", { name: "Maybe" }).click();
  await expect(panel.locator("#toasts")).toContainText("Answered Maybe");
  expect((await api(panel, instance, `event?id=teamdinner&account=${HOME}`)).event.rsvp).toBe("tentative");
  await going.getByRole("button", { name: "Yes" }).click();
  await expect.poll(async () => (await api(panel, instance, `event?id=teamdinner&account=${HOME}`)).event.rsvp).toBe("accepted");
});

test("a narrow panel: quick add's button, the side column's Settings, Esc", async ({ page }) => {
  const { panel } = await opened(page, { width: 620, height: 800 });
  await expect(panel.locator("#settings-btn")).toBeHidden();
  await panel.getByRole("button", { name: "Quick add" }).click();
  await expect(panel.locator("#quick-input")).toBeFocused();
  await panel.locator("#quick-input").press("Escape");
  await panel.getByRole("button", { name: "Main menu: calendars" }).click();
  await panel.locator("#side").getByRole("button", { name: "Settings" }).click();
  await expect(panel.locator("#settings")).toBeVisible();
  await expect(panel.locator("#side")).toBeHidden();
  await panel.locator("#settings").press("Escape");
  await expect(panel.locator("#settings")).toBeHidden();
});

test("notes the Calendar agent wrote: a note on an event and the day's brief (Again)", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const note = async (args: object) => {
    const got = await (await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "note", args } })).json();
    expect(got.isError).toBeFalsy();
  };
  const title = own("Noted");
  await gone(panel, instance, title);
  const made = (await api(panel, instance, "create", { cal: "", event: { title, start: "2026-10-01T12:00", end: "2026-10-01T12:30" } })).event;
  await note({ kind: "prep", event: made.id, text: "- Maya wants the empty states\n- Bring the v3 screens" });
  await panel.locator("body").press("t");
  await ev(panel, title).click();
  const pop = panel.locator("#pop");
  await expect(pop.locator(".p-note")).toContainText("Maya wants the empty states");
  await expect(pop.locator("#pop-note .p-prep-head")).toHaveText("Note");
  await expect(pop.getByRole("button", { name: /Write again|Prepare/ })).toHaveCount(0);
  await pop.getByRole("button", { name: "Close" }).click();
  await api(panel, instance, "delete", { id: made.id, account: made.account, now: true });
  // the brief of tomorrow (today's is the next test's, with no note), in Day view
  const today = (await api(panel, instance, "event?id=review")).event.day0 as string;
  const day = new Date(Date.parse(`${today}T12:00:00Z`) + 86400000).toISOString().slice(0, 10);
  await note({ kind: "brief", day, text: "- Two clashes today\n- Interview at 4" });
  await panel.locator("body").press("d");
  await panel.locator("body").press("j");
  const brief = panel.locator("#brief");
  await expect(brief).toContainText("Two clashes today");
  const tog = brief.locator(".brief-tog");
  if ((await tog.getAttribute("aria-expanded")) !== "true") await tog.click();
  await expect(brief.locator(".brief-text")).toContainText("Interview at 4");
  await brief.getByRole("button", { name: "Again" }).click();
  await expect(brief).toContainText("Writing your brief");
  await panel.locator("body").press("w");
});

test("suggestion popovers: Edit on a ghost and on a moving event's banner", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const propose = async (args: object) => (await (await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "propose", args } })).json());
  const title = own("Ghost edited");
  await propose({ action: "create", title, start: "2026-10-01T19:00", end: "2026-10-01T19:30" });
  await panel.locator("#view .ev.ghost", { hasText: title }).click();
  await panel.locator("#pop").getByRole("button", { name: "Edit" }).click();
  await expect(panel.locator("#e-title")).toHaveValue(title);
  await expect(panel.locator("#editor .e-why")).toContainText("Suggested by");
  await panel.locator("#editor").press("Escape");
  await propose({ action: "change", event: "lunch", start: "2026-10-01T12:30", end: "2026-10-01T13:30", why: "later" });
  await ev(panel, "Lunch with Leo").click({ position: { x: 10, y: 6 } });
  await expect(panel.locator("#pop .p-prop")).toContainText("suggests a change");
  await expect(panel.locator("#pop .p-prop .p-changes")).toContainText("Moves to");
  await panel.locator("#pop .p-prop").getByRole("button", { name: "Edit" }).click();
  await expect(panel.locator("#e-title")).toHaveValue("Lunch with Leo");
  await expect(panel.locator("#editor").getByLabel("Start time")).toHaveValue("12:30");
  await panel.locator("#editor").press("Escape");
  for (const p of (await api(panel, instance, "state")).proposals) await api(panel, instance, "proposal", { id: p.id, action: "discard" });
});

test("the editor's video: an event's call joined or removed; the all-day row's fold and 'more'", async ({ page }) => {
  const { panel, instance } = await opened(page);
  await ev(panel, "Design review").click();
  await panel.locator("#pop").getByRole("button", { name: /^Edit event/ }).click();
  const ed = panel.locator("#editor");
  await expect(ed.getByRole("link", { name: "Join with Google Meet" })).toHaveAttribute("href", /^https:\/\/meet\.google\.com\//);
  await ed.getByRole("button", { name: "Remove video conferencing" }).click();
  await expect(ed.getByRole("button", { name: "Add Google Meet video conferencing" })).toBeVisible();
  await ed.getByRole("button", { name: "Close without saving" }).click();
  // four all-day events in a day: two lanes shown, the rest folded behind "N more" and the fold button
  const titles = [1, 2, 3, 4].map((i) => own(`All day ${i}`));
  for (const t of titles) await gone(panel, instance, t);
  for (const t of titles) await api(panel, instance, "create", { cal: "", event: { title: t, all_day: true, start: "2026-09-30", end: "2026-10-01" } });
  await panel.locator("body").press("j");                                         // (the week read again)
  await panel.locator("body").press("t");
  await expect(panel.locator(".ad-more").first()).toContainText(/[3-9] more/);
  await expect(panel.locator(".ad-more").first()).toBeVisible();
  await panel.locator(".ad-more").first().click();
  for (const t of titles) await expect(panel.locator(".ad-ev", { hasText: t })).toHaveCount(1);
  const fold = panel.getByRole("button", { name: "Show fewer all-day events" });
  await fold.click();
  await expect(panel.getByRole("button", { name: "Show all all-day events" })).toHaveAttribute("aria-expanded", "false");
  await panel.getByRole("button", { name: "Show all all-day events" }).click();
  await expect(panel.getByRole("button", { name: "Show fewer all-day events" })).toBeVisible();
  for (const t of titles) {
    const o = (await api(panel, instance, `search?q=${encodeURIComponent(t)}`)).events[0];
    await api(panel, instance, "delete", { id: o.id, account: o.account, now: true });
  }
});

test("asks with no answer yet: Ask again and Dismiss in the tray", async ({ page }) => {
  test.setTimeout(90_000);
  const { panel, instance } = await opened(page);
  const tray = panel.locator("#tray");
  await api(panel, instance, "ask", { kind: "quick_add", text: "the thing with Sam" });
  await api(panel, instance, "ask", { kind: "find_time", text: "an hour with Ana" });
  await expect(tray.locator(".card.working")).toHaveCount(2);
  // (GALAXIA_CALENDAR_ASK_STALE: 20 s, playwright.config.ts) -- then "No answer yet", nothing else telling the panel
  await expect(tray.getByText("No answer yet.")).toHaveCount(2, { timeout: 40_000 });
  const quick = tray.locator(".card", { hasText: "the thing with Sam" });
  await quick.getByRole("button", { name: "Ask again" }).click();
  await expect(tray.locator(".card.working", { hasText: "the thing with Sam" })).toBeVisible();
  await tray.locator(".card", { hasText: "an hour with Ana" }).getByRole("button", { name: "Dismiss" }).click();
  await expect(tray.locator(".card", { hasText: "an hour with Ana" })).toHaveCount(0);
  const asks = (await api(panel, instance, "state")).asks;
  expect(asks.map((a: { kind: string; text?: string }) => `${a.kind} ${a.text || ""}`.trim()).sort()).toEqual(["quick_add the thing with Sam"]);
  for (const a of asks) await api(panel, instance, "drop_ask", { id: a.id });
});

// -- "Tell the agent…": the user's words, as they are, to Calendar's own agent (held here: kept, never sent), with what
// was selected -- read from the panel's own POST tell, its body and the backend's answer (the message it sent)

async function told(page: Page, act: () => Promise<unknown>) {
  const resp = page.waitForResponse((r) => r.url().includes("/api/tell") && r.request().method() === "POST");
  await act();
  const r = await resp;
  expect(r.ok()).toBe(true);
  return { asked: r.request().postDataJSON(), got: await r.json() };
}

test("Tell agent in an event's popover: keys stay in the box, Shift+Enter a new line, Enter sends it with the event", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const pop = panel.locator("#pop");
  await ev(panel, "Customer call: Northwind").focus();
  await ev(panel, "Customer call: Northwind").press("Enter");
  const box = pop.getByRole("textbox", { name: "Tell the agent" });
  await expect(box).toHaveAttribute("placeholder", "Tell the agent…");
  const one = (await boxOf(box)).height;
  await box.click();
  await box.pressSequentially("move this to tomorrow d w m x t c e j k / q b ?");     // Calendar's own keys, typed
  await box.press("Backspace");                                                        // (not "delete the event")
  await expect(panel.locator("#view-name")).toHaveText("Week");
  await expect(panel.locator("#editor")).toBeHidden();
  await expect(panel.locator("#palette")).toBeHidden();
  await expect(panel.locator("#search")).toBeHidden();
  await expect(pop).toBeVisible();
  await box.press("Shift+Enter");
  await box.pressSequentially("same time");
  await expect.poll(async () => (await boxOf(box)).height).toBeGreaterThan(one + 10);   // grown to two lines
  const { asked, got } = await told(page, () => box.press("Enter"));
  expect(asked).toEqual({ text: "move this to tomorrow d w m x t c e j k / q b \nsame time", event: "northwind", account: WORK });
  expect(got.held).toBe(true);
  expect(got.ask.kind).toBe("tell");
  expect(got.ask.message).toMatch(/^\(Calendar · tell agent: move this to tomorrow/);
  expect(got.ask.message).toContain("\n  move this to tomorrow d w m x t c e j k / q b\n  same time\n");
  expect(got.ask.message).toContain("[event northwind]");
  expect(got.ask.message).toContain("jordan.lee@northwind.example");
  expect(got.ask.message).toContain("<events>\nTitle: Customer call: Northwind");
  await expect(pop.locator(".tell-said")).toHaveText("Sent to the agent");
  await expect(box).toHaveValue("");
  expect((await api(panel, instance, "event?id=northwind")).event.title).toBe("Customer call: Northwind");
  await box.press("Escape");                                                           // Esc closes the popover
  await expect(pop).toBeHidden();
  await expect(panel.locator("#view-name")).toHaveText("Week");
});

test("Tell agent on an empty slot (timed and all-day), a repeating occurrence and a suggestion's ghost", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const bubble = panel.locator("#bubble");
  // an empty slot, dragged in the grid: its start and end, no event saved
  const col = panel.locator("#view .col").nth(2);
  await col.scrollIntoViewIfNeeded();
  const cb = await boxOf(col);
  const scroll = panel.locator(".grid-scroll");
  await scroll.evaluate((n) => { n.scrollTop = 6 * 48; });
  const top = (await boxOf(scroll)).y;
  await drag(page, { x: cb.x + cb.width / 2, y: top + 30 }, { x: cb.x + cb.width / 2, y: top + 110 });
  await expect(bubble).toBeVisible();
  const slotBox = bubble.getByRole("textbox", { name: "Tell the agent" });
  await slotBox.click();
  await slotBox.fill("book a room and invite Maya");
  const slot = await told(page, () => slotBox.press("Enter"));
  expect(slot.asked.slot.all_day).toBe(false);
  expect(slot.asked.slot.end - slot.asked.slot.start).toBeGreaterThanOrEqual(30 * 60000);
  expect(slot.asked.slot.cal).toBe((await api(panel, instance, "state")).default_cal);   // (where a new event would go)
  expect(slot.got.ask.message).toContain("an empty slot, ");
  expect(slot.got.ask.message).toMatch(/start "2026-\d\d-\d\dT\d\d:\d\d[+-]\d\d:\d\d", end "/);
  await expect(bubble.locator(".tell-said")).toHaveText("Sent to the agent");
  await bubble.press("Escape");
  await expect(bubble).toBeHidden();
  expect((await api(panel, instance, "search?q=room")).events.filter((o: { title: string }) => o.title === "").length).toBe(0);
  // an all-day slot, a day of the all-day row (where the all-day row test drags)
  const cell = await boxOf(panel.locator(".ad-cell").nth(1));
  await drag(page, { x: cell.x + cell.width / 2, y: cell.y + 10 }, { x: cell.x + cell.width / 2 + 3, y: cell.y + 10 });
  await expect(bubble).toBeVisible();
  const allDay = await told(page, async () => {
    await bubble.getByRole("textbox", { name: "Tell the agent" }).fill("block this whole day for focus");
    await bubble.getByRole("textbox", { name: "Tell the agent" }).press("Enter");
  });
  expect(allDay.asked.slot).toMatchObject({ all_day: true });
  expect(allDay.asked.slot.start).toMatch(/^\d{4}-\d\d-\d\d$/);
  expect(allDay.got.ask.message).toContain("(all day; the end is the day after");
  await bubble.press("Escape");
  // one occurrence of a repeating event: said which
  await ev(panel, "Team standup").first().focus();
  await ev(panel, "Team standup").first().press("Enter");
  const pop = panel.locator("#pop");
  const occ = await told(page, async () => {
    await pop.getByRole("textbox", { name: "Tell the agent" }).fill("skip this one");
    await pop.getByRole("textbox", { name: "Tell the agent" }).press("Enter");
  });
  expect(occ.asked.event).toMatch(/^standup_\d{8}T\d{6}Z$/);
  expect(occ.got.ask.message).toContain("one occurrence of a repeating event");
  expect(occ.got.ask.message).toContain('scope "this" changes this one occurrence');
  await pop.getByRole("button", { name: "Close" }).click();
  // a suggestion's ghost: said as the agent's suggestion
  const title = own("Ghost told");
  await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "propose",
    args: { action: "create", title, start: "2026-10-01T19:00", end: "2026-10-01T19:30" } } });
  await panel.locator("#view .ev.ghost", { hasText: title }).click();
  const ghost = await told(page, async () => {
    await pop.getByRole("textbox", { name: "Tell the agent" }).fill("make it an hour");
    await pop.getByRole("textbox", { name: "Tell the agent" }).press("Enter");
  });
  const p = (await api(panel, instance, "state")).proposals.find((x: { fields: { title: string } }) => x.fields.title === title);
  expect(ghost.asked).toEqual({ text: "make it an hour", proposal: p.id });
  expect(ghost.got.ask.message).toContain(`suggestion ${p.id} (create)`);
  await pop.getByRole("button", { name: "Discard" }).click();
});

test("a suggested guest change: + and − on its card and banner, what Google emails, Edit prefilled", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const call = async (args: object) => (await (await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "propose", args } })).json());
  const got = await call({ action: "change", event: "lunch", add_guests: ["Maya Chen", "ana.souza@example.com"], remove_guests: ["Leo"],
    reminders: [30], add_to_description: "Agenda: the Q1 plan", why: "you asked to bring Maya and Ana" });
  expect(got.isError).toBeFalsy();
  const tray = panel.locator("#tray");
  const card = tray.locator(".card", { hasText: "Lunch with Leo" });
  await expect(card.locator(".card-changes")).toContainText("+ Maya Chen, Ana Souza, − Leo Park");
  await expect(card.locator(".card-changes")).toContainText("Notify 30 minutes before");
  await expect(card.locator(".card-changes")).toContainText("Adds to the description: “Agenda: the Q1 plan”");
  await expect(card.locator(".p-mail")).toHaveText("On Accept, Google emails the guests the change, as saving in the editor does.");
  await ev(panel, "Lunch with Leo").click({ position: { x: 10, y: 6 } });
  const banner = panel.locator("#pop .p-prop");
  await expect(banner.locator(".p-changes")).toContainText("+ Maya Chen, Ana Souza, − Leo Park");
  await banner.getByRole("button", { name: "Edit" }).click();
  const ed = panel.locator("#editor");
  await expect(ed.locator(".e-guests")).toContainText("Maya Chen");
  await expect(ed.locator(".e-guests")).toContainText("Ana Souza");
  await expect(ed.locator(".e-guests")).not.toContainText("Leo Park");
  await expect(ed.getByLabel("Description")).toHaveValue(/Agenda: the Q1 plan$/);
  await expect(ed.getByLabel("Notify before")).toHaveValue("30");
  await ed.getByRole("button", { name: "Close without saving" }).click();
  for (const p of (await api(panel, instance, "state")).proposals) await api(panel, instance, "proposal", { id: p.id, action: "discard" });
});
