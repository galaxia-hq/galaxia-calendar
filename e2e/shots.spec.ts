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
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-popover-${theme}.png` });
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
      await panel.locator("#quick-input").fill("Lunch with Maya Fri 1pm at Nopa");
      await panel.locator("#quick-input").press("Enter");
      await expect(panel.locator("#bubble")).toBeVisible();
      await page.waitForTimeout(300);
      await pane(page).screenshot({ path: `${DIR}/calendar-quickadd-${theme}.png` });
      await panel.locator("#bubble").press("Escape");
    });
