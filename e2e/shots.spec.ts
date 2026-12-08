// Screenshots of the panel on the sample calendar, light and dark, wide and narrow (SHOTS=<folder> to take them):
// for looking at, not asserted.
import { expect, test } from "./galaxia/test";
import { alone, kitLoaded, openApp, pickTheme } from "./galaxia/app-panels";
import { GATHERER } from "./galaxia/home";
import type { Page } from "@playwright/test";

const pane = (page: Page) => page.locator("#top-row > .app-pane[data-app=calendar]");

const DIR = process.env.SHOTS || "";
const SETUP = process.env.CALENDAR_E2E_PROVIDER === "google";
test.skip(!DIR, "SHOTS names the folder for the screenshots");

test("calendar setup", async ({ page }) => {
  test.skip(!SETUP, "the setup screen: a platform on Google, not signed in (CALENDAR_E2E_PROVIDER=google)");
  await page.setViewportSize({ width: 1520, height: 860 });
  await alone(page, "calendar");
  await page.goto("/");
  await pickTheme(page, "light");
  const { panel } = await openApp(page, "Calendar", "calendar");
  await expect(panel.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
  await pane(page).screenshot({ path: `${DIR}/calendar-setup-light.png` });
});

for (const theme of ["light", "dark"])
  // the page sized so the panel beside the list is about 1200x800, or 480x800
  for (const [w, h, name] of [[1520, 860, "wide"], [800, 860, "narrow"]] as const)
    test(`calendar ${name} ${theme}`, async ({ page }) => {
      test.skip(SETUP, "the sample calendar's views");
      await page.setViewportSize({ width: w, height: h });
      await alone(page, "calendar");
      await page.goto("/");
      await pickTheme(page, theme);
      const { panel } = await openApp(page, "Calendar", "calendar");
      await kitLoaded(panel);
      await expect(panel.locator("#app.ready")).toBeVisible();
      await expect(panel.locator("#view .ev").first()).toBeVisible();
      await page.waitForTimeout(600);
      await pane(page).screenshot({ path: `${DIR}/calendar-${name}-${theme}.png` });
      if (name === "wide") {
        await panel.locator("#view .ev", { hasText: "Design review" }).first().click();
        await expect(panel.locator("#pop")).toBeVisible();
        await page.waitForTimeout(300);
        await pane(page).screenshot({ path: `${DIR}/calendar-popover-${theme}.png` });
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
        // an agent's suggestion: a ghost in the grid, and the tray over it
        const instance = new URL((await pane(page).locator("iframe").getAttribute("src")) || "").searchParams.get("instance");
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
      }
    });
