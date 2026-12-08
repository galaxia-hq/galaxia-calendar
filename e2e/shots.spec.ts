// Screenshots of the panel on the sample calendar (its two accounts, work and personal), light and dark, wide and
// narrow, and of the setup screen on Google (the fake's platform, playwright.config.ts) -- SHOTS=<folder> to take
// them: for looking at, not asserted.
import { expect, test } from "./galaxia/test";
import { alone, kitLoaded, openApp, pickTheme } from "./galaxia/app-panels";
import { GATHERER } from "./galaxia/home";
import type { Page } from "@playwright/test";

const pane = (page: Page) => page.locator("#top-row > .app-pane[data-app=calendar]");
const PORT = Number(process.env.GALAXIA_E2E_PORT || 47932);

const DIR = process.env.SHOTS || "";
test.skip(!DIR, "SHOTS names the folder for the screenshots");

async function shown(page: Page, theme: string, w: number, h: number) {
  await page.setViewportSize({ width: w, height: h });
  await alone(page, "calendar");
  await page.goto("/");
  await pickTheme(page, theme);
  const got = await openApp(page, "Calendar", "calendar");
  await kitLoaded(got.panel);
  await expect(got.panel.locator("#app.ready")).toBeVisible();
  return got;
}

test.afterEach(async ({ page }) => {
  await alone(page, "calendar", false);
});

test.describe("on Google, before signing in", () => {
  test.use({ baseURL: `http://127.0.0.1:${PORT + 1}` });
  for (const theme of ["light", "dark"])
    test(`calendar setup ${theme}`, async ({ page }) => {
      const { panel } = await shown(page, theme, 1520, 860);
      await expect(panel.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-setup-${theme}.png` });
    });
});

for (const theme of ["light", "dark"])
  // the page sized so the panel beside the list is about 1200x800, or 480x800
  for (const [w, h, name] of [[1520, 860, "wide"], [800, 860, "narrow"]] as const)
    test(`calendar ${name} ${theme}`, async ({ page }) => {
      const { panel, instance } = await shown(page, theme, w, h);
      await expect(panel.locator("#view .ev").first()).toBeVisible();
      await page.waitForTimeout(600);
      await pane(page).screenshot({ path: `${DIR}/calendar-${name}-${theme}.png` });
      if (name === "narrow") {
        await panel.getByRole("button", { name: "Main menu: calendars" }).click();
        await page.waitForTimeout(300);
        await pane(page).screenshot({ path: `${DIR}/calendar-narrow-calendars-${theme}.png` });
        return;
      }
      await panel.locator("#view .ev", { hasText: "Design review" }).first().click();
      await expect(panel.locator("#pop")).toBeVisible();
      await panel.locator("#pop").getByRole("textbox", { name: "Tell the agent" }).fill("move this to tomorrow, same time");
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-popover-${theme}.png` });
      await panel.locator("#pop").getByRole("textbox", { name: "Tell the agent" }).fill("");
      await panel.locator("#pop").getByRole("button", { name: "Close" }).click();
      await panel.locator("#view .ev", { hasText: "Team dinner" }).first().click();       // the event both accounts have
      await expect(panel.locator("#pop")).toBeVisible();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-shared-${theme}.png` });
      await panel.locator("#pop").getByRole("button", { name: "Close" }).click();
      await panel.locator("body").press("m");
      await page.waitForTimeout(500);
      await pane(page).screenshot({ path: `${DIR}/calendar-month-${theme}.png` });
      await panel.locator("body").press("a");
      await page.waitForTimeout(500);
      await pane(page).screenshot({ path: `${DIR}/calendar-schedule-${theme}.png` });
      await panel.locator("body").press("w");
      await panel.locator("body").press("c");
      await expect(panel.locator("#editor")).toBeVisible();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-editor-${theme}.png` });
      await panel.locator("#editor").getByRole("button", { name: "Close without saving" }).click();
      await panel.getByRole("button", { name: "Calendar settings" }).click();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-settings-${theme}.png` });
      await panel.getByRole("button", { name: "Close settings" }).click();
      // an agent's suggestion: a ghost in the grid, and the tray over it
      await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "propose",
        args: { action: "create", title: `1:1 with Priya (${theme})`, start: "2026-10-02T15:30", end: "2026-10-02T16:00",
          why: "Priya asked for 30 minutes before Friday's review" } } });
      await expect(panel.locator("#tray")).toBeVisible();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-suggestion-${theme}.png` });
      await panel.locator("#tray").getByRole("button", { name: "Discard" }).click();
      // an agent's change to an event's guests and details: listed on its card and on the event's banner
      await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "propose",
        args: { action: "change", event: "lunch", add_guests: ["Maya Chen"], remove_guests: ["Leo"], reminders: [30],
          add_to_description: "Agenda: the Q1 plan", why: "You asked to bring Maya instead of Leo" } } });
      await expect(panel.locator("#tray .card-changes")).toBeVisible();
      await panel.locator("#view .ev", { hasText: "Lunch with Leo" }).first().click({ position: { x: 10, y: 6 } });
      await expect(panel.locator("#pop .p-prop")).toBeVisible();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-change-${theme}.png` });
      await panel.locator("#pop .p-prop").getByRole("button", { name: "Discard" }).click();
      await panel.locator("#toasts .toast-x").click();
      await page.waitForTimeout(1000);                                   // (the grid drawn again after the discard)
      // an empty slot's bubble: Save, and "Tell the agent…"
      const col = panel.locator("#view .col").nth(3);
      const cb = (await col.boundingBox())!;
      const scroll = panel.locator(".grid-scroll");
      await scroll.evaluate((n) => { n.scrollTop = 8 * 48; });
      const top = (await scroll.boundingBox())!.y;
      await page.mouse.move(cb.x + cb.width / 2, top + 6 * 48 + 4);
      await page.mouse.down();
      await page.mouse.move(cb.x + cb.width / 2, top + 7 * 48 + 4, { steps: 6 });
      await page.mouse.up();
      await expect(panel.locator("#bubble")).toBeVisible();
      await panel.locator("#bubble").getByRole("textbox", { name: "Tell the agent" }).fill("book a room and invite Maya");
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-slot-${theme}.png` });
      await panel.locator("#bubble").press("Escape");
      await panel.locator("#quick-input").fill("Lunch with Maya Fri 1pm at Nopa");
      await panel.locator("#quick-input").press("Enter");
      await expect(panel.locator("#bubble")).toBeVisible();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-quickadd-${theme}.png` });
      await panel.locator("#bubble").press("Escape");
    });
