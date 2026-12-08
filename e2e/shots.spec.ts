// Screenshots of the panel on the sample calendar, light and dark, wide and narrow (SHOTS=<folder> to take them):
// for looking at, not asserted.
import { expect, test } from "./galaxia/test";
import { alone, kitLoaded, openApp, pickTheme } from "./galaxia/app-panels";

const DIR = process.env.SHOTS || "";
test.skip(!DIR, "SHOTS names the folder for the screenshots");

for (const theme of ["light", "dark"])
  for (const [w, h, name] of [[1200, 800, "wide"], [480, 800, "narrow"]] as const)
    test(`calendar ${name} ${theme}`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: h });
      await alone(page, "calendar");
      await page.goto("/");
      await pickTheme(page, theme);
      const { panel } = await openApp(page, "Calendar", "calendar");
      await kitLoaded(panel);
      await expect(panel.locator("#app.ready")).toBeVisible();
      await expect(panel.locator("#view .ev").first()).toBeVisible();
      await page.waitForTimeout(600);
      await page.screenshot({ path: `${DIR}/calendar-${name}-${theme}.png` });
      if (name === "wide") {
        await panel.locator("#view .ev", { hasText: "Design review" }).first().click();
        await expect(panel.locator("#pop")).toBeVisible();
        await page.waitForTimeout(300);
        await page.screenshot({ path: `${DIR}/calendar-popover-${theme}.png` });
        await panel.locator("#pop").getByRole("button", { name: "Close" }).click();
        await panel.locator("body").press("m");
        await page.waitForTimeout(500);
        await page.screenshot({ path: `${DIR}/calendar-month-${theme}.png` });
        await panel.locator("body").press("a");
        await page.waitForTimeout(500);
        await page.screenshot({ path: `${DIR}/calendar-schedule-${theme}.png` });
        await panel.locator("body").press("w");
        await panel.locator("body").press("c");
        await expect(panel.locator("#editor")).toBeVisible();
        await page.waitForTimeout(300);
        await page.screenshot({ path: `${DIR}/calendar-editor-${theme}.png` });
        await panel.locator("#editor").getByRole("button", { name: "Close without saving" }).click();
      }
    });
