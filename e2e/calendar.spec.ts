// The Calendar panel, on its own backend and the made-up sample calendar (GALAXIA_CALENDAR_PROVIDER=sample,
// playwright.config.ts): this week's meetings around the test platform's clock (Thursday 1 October 2026). Views by key,
// an event's popover, creating by dragging, quick add, the editor, an agent's proposal accepted, deleting and undoing,
// the command palette, the settings, and a narrow panel's 3 days.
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
  await expect(got.panel.locator("#view .ev").first()).toBeVisible();
  await got.panel.locator("#title").click(); // (the panel's frame focused: its keys are its own)
  return got;
}

/** A title of this test's own: the sample calendar is kept across the tests, and the engines, of one run. */
const own = (title: string) => `${title} · ${test.info().project.name}`;
const ev = (panel: FrameLocator, title: string) => panel.locator("#view [data-id]", { hasText: title }).first();

test.afterEach(async ({ page }) => {
  await alone(page, "calendar", false);
});

test("views by keyboard, and an event's popover", async ({ page }) => {
  const { panel } = await opened(page);
  await expect(panel.locator("#view-name")).toHaveText("Week");
  await expect(panel.locator(".g-head")).toHaveCount(7);
  await expect(ev(panel, "Design review")).toBeVisible();
  await expect(panel.locator("#side")).toContainText("Product team");

  const body = panel.locator("body");
  await body.press("m");
  await expect(panel.locator(".month .mcell").first()).toBeVisible();
  await expect(panel.locator("#view-name")).toHaveText("Month");
  await body.press("d");
  await expect(panel.locator(".g-head")).toHaveCount(1);
  await body.press("a");
  await expect(panel.locator(".schedule")).toContainText("Design review: onboarding flow");
  await body.press("w");
  const title = await panel.locator("#title").textContent();
  await body.press("j");
  await expect(panel.locator("#title")).not.toHaveText(title || "");
  await body.press("t");
  await expect(panel.locator("#title")).toHaveText(title || "");

  // the popover: video, place, guests and their answers; Esc closes it
  await ev(panel, "Design review").click();
  const pop = panel.locator("#pop");
  await expect(pop.getByRole("heading", { name: "Design review: onboarding flow" })).toBeVisible();
  await expect(pop.getByRole("link", { name: "Join with Google Meet" })).toHaveAttribute("href", /^https:\/\/meet\.google\.com\//);
  await expect(pop).toContainText("6 guests");
  await expect(pop).toContainText("3 yes, 1 maybe, 1 no, 1 awaiting");
  await expect(pop.getByRole("link", { name: "https://figma.example.com/onboarding-v3" })).toBeVisible();
  await body.press("Escape");
  await expect(pop).toBeHidden();
});

test("an event made by dragging in the grid, saved and undone", async ({ page }) => {
  const { panel } = await opened(page);
  const col = panel.locator("#view .col").nth(2);
  await col.scrollIntoViewIfNeeded();
  const box = (await col.boundingBox())!;
  const scroll = panel.locator(".grid-scroll");
  await scroll.evaluate((n) => { n.scrollTop = 6 * 48; });          // 6:00 at the top
  const top = (await scroll.boundingBox())!.y;
  await page.mouse.move(box.x + box.width / 2, top + 30);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2, top + 110, { steps: 6 });
  await page.mouse.up();
  const bubble = panel.locator("#bubble");
  await expect(bubble).toBeVisible();
  await bubble.getByLabel("Title").fill(own("Pairing session"));
  await bubble.getByLabel("Title").press("Enter");
  await expect(ev(panel, own("Pairing session"))).toBeVisible();
  await expect(panel.locator("#toasts")).toContainText("Event saved");
  await panel.locator("#toasts").getByRole("button", { name: "Undo" }).click();
  await expect(panel.locator("#view [data-id]", { hasText: own("Pairing session") })).toHaveCount(0);
});

test("quick add in plain words, then the full editor", async ({ page }) => {
  const { panel } = await opened(page);
  await panel.locator("#quick-input").fill("Team lunch Fri 1pm at Cafe Lumen");
  await panel.locator("#quick-input").press("Enter");
  const bubble = panel.locator("#bubble");
  await expect(bubble.getByLabel("Title")).toHaveValue("Team lunch");
  await expect(bubble).toContainText("Cafe Lumen");
  await bubble.getByRole("button", { name: "Save", exact: true }).click();
  await expect(ev(panel, "Team lunch")).toBeVisible();

  await panel.locator("body").press("c");
  const editor = panel.locator("#editor");
  await expect(editor).toBeVisible();
  await editor.getByLabel("Title").fill(own("Quarterly retro"));
  await editor.getByLabel("Location").fill("Room 2A");
  await editor.getByRole("button", { name: "Add Google Meet video conferencing" }).click();
  await editor.getByLabel("Add guests").fill("maya");
  await editor.getByRole("option", { name: /Maya Chen/ }).click();
  await expect(editor.locator(".e-guests")).toContainText("Maya Chen");
  await editor.getByLabel("Repeat").selectOption("weekly");
  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor).toBeHidden();
  await expect(ev(panel, own("Quarterly retro"))).toBeVisible();
  await ev(panel, own("Quarterly retro")).click();
  await expect(panel.locator("#pop")).toContainText(/Weekly on/);
  await expect(panel.locator("#pop").getByRole("link", { name: /Join with Google Meet/ })).toBeVisible();
  // (what it made deleted: the sample is kept across the tests and engines of a run)
  await panel.locator("#pop").getByRole("button", { name: "Delete event" }).click();
  await panel.locator("#modal").getByRole("radio", { name: "All events" }).check();
  await panel.locator("#modal").getByRole("button", { name: "OK" }).click();
  await expect(panel.locator("#view [data-id]", { hasText: own("Quarterly retro") })).toHaveCount(0);
  await ev(panel, "Team lunch").click();
  await panel.locator("#pop").getByRole("button", { name: "Delete event" }).click();
});

test("an agent's proposal shows as a ghost, and the user accepts it", async ({ page }) => {
  const { panel, instance } = await opened(page);
  const title = own("Budget review with Ana");
  const got = await (await page.request.post("/api/apps/call", {
    data: { app: "calendar", gatherer: GATHERER, instance, tool: "propose",
      args: { action: "create", title, start: "2026-10-02T15:00", end: "2026-10-02T15:30", why: "Ana asked for 30 minutes" } },
  })).json();
  expect(got.isError).toBeFalsy();
  const tray = panel.locator("#tray");
  await expect(tray).toContainText(title);
  await expect(tray).toContainText("Ana asked for 30 minutes");
  await expect(panel.locator("#view .ev.ghost", { hasText: title })).toBeVisible();
  await tray.locator(".card", { hasText: title }).getByRole("button", { name: "Accept" }).click();
  await expect(tray).not.toContainText(title);
  await expect(panel.locator("#view .ev:not(.ghost)", { hasText: title })).toBeVisible();
});

test("deleted by keyboard, and undone", async ({ page }) => {
  const { panel } = await opened(page);
  await ev(panel, "Hiring sync").click();
  await expect(panel.locator("#pop")).toBeVisible();
  await panel.locator("body").press("Delete");
  await expect(panel.locator("#view [data-id]", { hasText: "Hiring sync" })).toHaveCount(0);
  await panel.locator("#toasts").getByRole("button", { name: "Undo" }).click();
  await expect(ev(panel, "Hiring sync")).toBeVisible();
});

test("the command palette and the settings", async ({ page }) => {
  const { panel } = await opened(page);
  await panel.locator("body").press("ControlOrMeta+k");
  const pal = panel.locator("#palette");
  await expect(pal.getByRole("option", { name: /Month view/ })).toContainText("M");
  await pal.getByLabel("Command").fill("schedule");
  await pal.getByLabel("Command").press("Enter");
  await expect(panel.locator("#view-name")).toHaveText("Schedule");
  await panel.locator("body").press("w");

  await panel.getByRole("button", { name: "Calendar settings" }).click();
  const set = panel.locator("#settings");
  await set.getByLabel("Week starts on").selectOption("1");
  await set.getByRole("button", { name: "Close settings" }).click();
  await expect(panel.locator(".g-dow").first()).toHaveText("MON");
  await panel.getByRole("button", { name: "Calendar settings" }).click();
  await set.getByLabel("Week starts on").selectOption("0");
  await set.getByRole("button", { name: "Close settings" }).click();
  await expect(panel.locator(".g-dow").first()).toHaveText("SUN");
});

test("a narrow panel shows 3 days and the calendars over the grid", async ({ page }) => {
  const { panel } = await opened(page, { width: 620, height: 800 });
  await expect(panel.locator(".g-head")).toHaveCount(3);
  await expect(panel.locator("#side")).toBeHidden();
  await panel.getByRole("button", { name: "Main menu: calendars" }).click();
  await expect(panel.locator("#side")).toBeVisible();
  await panel.locator("body").press("Escape");
  await expect(panel.locator("#side")).toBeHidden();
});
