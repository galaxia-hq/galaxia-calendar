// Other people's calendars (people.js; the backend's people.py) on the sample calendar, whose work account has
// colleagues sharing more or less: Nina her full calendar, Omar free/busy only, Lucia nothing, and Kai's free/busy
// calendar in the list already. "Search for people" with its suggestions, each sharing level on the grid, Keep and
// Remove from list, and the busy blocks with their popover. SHOTS=<folder>: screenshots too (not asserted).
import type { FrameLocator, Page } from "@playwright/test";
import { expect, test } from "./galaxia/test";
import { alone, kitLoaded, openApp, pickTheme } from "./galaxia/app-panels";

const NINA = "nina.patel@example.com", OMAR = "omar.haddad@example.com", LUCIA = "lucia.ferraro@example.com";

async function opened(page: Page, size?: { width: number; height: number }, theme?: string) {
  if (size) await page.setViewportSize(size);
  await alone(page, "calendar");
  await page.goto("/");
  if (theme) await pickTheme(page, theme);
  const got = await openApp(page, "Calendar", "calendar");
  await kitLoaded(got.panel);
  await expect(got.panel.locator("#app.ready")).toBeVisible();
  await expect(got.panel.locator("#view .ev").first()).toBeVisible();
  await got.panel.locator("#title").click(); // (the panel's frame focused: its keys are its own)
  return got;
}

const person = (panel: FrameLocator, email: string) => panel.locator(`section.people [data-person="${email}"]`);
const busyOf = (panel: FrameLocator, name: string) => panel.locator(`#view .ev.ev-busy[aria-label*="${name}"]`);

/** Someone looked up: typed in "Search for people", picked from the suggestions by keyboard. */
async function lookUp(panel: FrameLocator, typed: string, name: RegExp) {
  const box = panel.getByRole("combobox", { name: "Search for people" });
  await box.fill(typed);
  await expect(panel.locator("#people-sugg").getByRole("option", { name })).toBeVisible();
  await box.press("ArrowDown");
  await box.press("ArrowUp");
  await box.press("Enter");
}

test.afterEach(async ({ page }) => {
  await alone(page, "calendar", false);
});

test("search for people: their events, their busy times, or that they don't share", async ({ page }) => {
  const { panel } = await opened(page);
  const box = panel.getByRole("combobox", { name: "Search for people" });
  const pop = panel.locator("#pop");

  // full details: her events on the grid, read only, in a colour of her own
  await lookUp(panel, "nin", /Nina Patel/);
  await expect(person(panel, NINA)).toContainText("Nina Patel");
  await expect(person(panel, NINA)).toHaveAttribute("title", /nina\.patel@example\.com · read with Work/);
  await expect(person(panel, NINA).getByRole("button", { name: "Keep" })).toBeVisible();
  const sync = panel.locator("#view .ev.ev-other", { hasText: "Partner sync" });
  await expect(sync).toBeVisible();
  await sync.click();
  await expect(pop.getByRole("heading", { name: "Partner sync" })).toBeVisible();
  await expect(pop).toContainText("Nina Patel's calendar · read only");
  await expect(pop.getByRole("button", { name: "Edit event (e)" })).toHaveCount(0);
  await expect(pop.getByRole("button", { name: "Delete event" })).toHaveCount(0);
  await panel.locator("body").press("Escape");
  await expect(pop).toBeHidden();

  // free/busy only: hatched "Busy" blocks, and their popover
  await lookUp(panel, "omar", /Omar Haddad/);
  await expect(person(panel, OMAR)).toContainText("Free/busy only");
  await expect(busyOf(panel, "Omar Haddad").first()).toBeVisible();
  await busyOf(panel, "Omar Haddad").first().click({ position: { x: 6, y: 6 } });   // (her events may sit over it)
  await expect(pop.getByRole("heading", { name: "Busy" })).toBeVisible();
  await expect(pop).toContainText("Omar Haddad · only free/busy is shared");
  await pop.getByRole("button", { name: "Find a time with them" }).click();
  await expect(panel.locator("#editor")).toBeVisible();
  await expect(panel.locator("#editor")).toContainText(OMAR);
  await panel.locator("#editor").getByRole("button", { name: "Close without saving" }).click();

  // nothing shared: said so, nothing to keep; an address typed in full is looked up too
  await box.fill(LUCIA);
  await expect(panel.locator("#people-sugg").getByRole("option").first()).toBeVisible();
  await box.press("Enter");
  await expect(person(panel, LUCIA)).toContainText("Doesn't share their calendar with you");
  await expect(person(panel, LUCIA).getByRole("button", { name: "Keep" })).toHaveCount(0);

  // the grid keeps them as the week changes; × takes one off
  const title = await panel.locator("#title").textContent();
  await panel.locator("#title").click();                              // (out of the box: keys are the panel's)
  await panel.locator("body").press("j");
  await expect(panel.locator("#title")).not.toHaveText(title || "");
  await expect(busyOf(panel, "Omar Haddad").first()).toBeVisible();
  await expect(panel.locator("#view .ev.ev-other").first()).toBeVisible();
  await panel.locator("body").press("t");
  await person(panel, OMAR).getByRole("button", { name: "Take Omar Haddad off the calendar" }).click();
  await expect(person(panel, OMAR)).toHaveCount(0);
  await expect(busyOf(panel, "Omar Haddad")).toHaveCount(0);
  await expect(sync).toBeVisible();
  await box.fill("nina");                                             // shown already: said so, not twice
  await box.press("Enter");
  await expect(panel.locator("#toasts")).toContainText("Nina Patel is shown already");
  await expect(person(panel, NINA)).toHaveCount(1);
});

test("keep someone's calendar, then remove it from the list", async ({ page }) => {
  const { panel } = await opened(page);
  await lookUp(panel, "nina", /Nina Patel/);
  await person(panel, NINA).getByRole("button", { name: "Keep" }).click();
  await expect(panel.locator("#toasts")).toContainText("Nina Patel's calendar is kept in Work");
  await expect(person(panel, NINA)).toHaveCount(0);
  const row = panel.locator(".acct[data-account='alex.rivera@example.com'] .calrow", { hasText: "Nina Patel" });
  await expect(row).toBeVisible();
  await expect(panel.locator(".acct[data-account='alex.rivera@example.com'] .cal-sub")).toHaveText("Other calendars");
  await expect(panel.locator("#view .ev:not(.ev-other)", { hasText: "Partner sync" })).toBeVisible();   // synced now
  await expect(panel.getByRole("button", { name: "Options for Alex Rivera" })).toHaveCount(0);       // the user's own

  // looked up again: it's in the list already
  await panel.getByRole("combobox", { name: "Search for people" }).fill(NINA);
  await panel.getByRole("combobox", { name: "Search for people" }).press("Enter");
  await expect(panel.locator("#toasts")).toContainText("Nina Patel is in your calendars");

  await row.hover();
  await panel.getByRole("button", { name: "Options for Nina Patel" }).click();
  await panel.locator("#menu").getByRole("menuitem", { name: "Remove from list" }).click();
  const ask = panel.getByRole("alertdialog", { name: "Remove Nina Patel from your list?" });
  await expect(ask).toBeVisible();
  await ask.getByRole("button", { name: "Cancel" }).click();
  await expect(row).toBeVisible();
  await row.hover();
  await panel.getByRole("button", { name: "Options for Nina Patel" }).click();
  await panel.locator("#menu").getByRole("menuitem", { name: "Remove from list" }).click();
  await panel.getByRole("alertdialog").getByRole("button", { name: "Remove" }).click();
  await expect(panel.locator("#toasts")).toContainText("Removed Nina Patel from your list");
  await expect(row).toHaveCount(0);
  await expect(panel.locator("#view .ev", { hasText: "Partner sync" })).toHaveCount(0);
});

test("a calendar shared as free/busy only: busy blocks, shown or hidden", async ({ page }) => {
  const { panel } = await opened(page);
  const kai = panel.locator(".calrow", { hasText: "Kai Tanaka" });
  await expect(kai.getByLabel("Free/busy only")).toBeVisible();
  const blocks = busyOf(panel, "Kai Tanaka");
  await expect(blocks.first()).toBeVisible();
  expect(await blocks.count()).toBeGreaterThan(3);
  await blocks.first().click({ position: { x: 6, y: 6 } });
  const pop = panel.locator("#pop");
  await expect(pop.getByRole("heading", { name: "Busy" })).toBeVisible();
  await expect(pop).toContainText("Kai Tanaka · only free/busy is shared");
  await panel.locator("body").press("Escape");
  await kai.click();                                                   // hidden: its blocks go
  await expect(blocks).toHaveCount(0);
  await kai.click();
  await expect(blocks.first()).toBeVisible();
  await panel.locator("#title").click();
  await panel.locator("body").press("a");                              // the schedule: its busy times listed
  await expect(panel.locator(".s-ev.ev-busy", { hasText: "Busy" }).first()).toBeVisible();
  await panel.locator("body").press("w");
});

// -- screenshots (SHOTS=<folder>)

const DIR = process.env.SHOTS || "";
const pane = (page: Page) => page.locator("#top-row > .app-pane[data-app=calendar]");

for (const theme of ["light", "dark"])
  for (const [w, h, name] of [[1520, 860, "wide"], [800, 860, "narrow"]] as const)
    test(`people shots ${name} ${theme}`, async ({ page }) => {
      test.skip(!DIR || test.info().project.name !== "chromium", "SHOTS names the folder for the screenshots (Chromium)");
      const { panel } = await opened(page, { width: w, height: h }, theme);
      if (name === "narrow") await panel.getByRole("button", { name: "Main menu: calendars" }).click();
      await lookUp(panel, "nina", /Nina Patel/);
      await lookUp(panel, "omar", /Omar Haddad/);
      await expect(busyOf(panel, "Omar Haddad").first()).toBeVisible();
      await page.waitForTimeout(500);
      if (name === "narrow") {
        await pane(page).screenshot({ path: `${DIR}/calendar-people-narrow-side-${theme}.png` });
        await panel.getByRole("button", { name: "Main menu: calendars" }).click();
      }
      await page.waitForTimeout(400);
      await pane(page).screenshot({ path: `${DIR}/calendar-people-${name}-${theme}.png` });
      if (name === "wide") {
        await busyOf(panel, "Kai Tanaka").first().click();
        await expect(panel.locator("#pop")).toBeVisible();
        await page.waitForTimeout(300);
        await pane(page).screenshot({ path: `${DIR}/calendar-people-busy-${theme}.png` });
        await panel.locator("body").press("Escape");
        await panel.getByRole("combobox", { name: "Search for people" }).fill("a");
        await expect(panel.locator("#people-sugg").getByRole("option").first()).toBeVisible();
        await page.waitForTimeout(300);
        await pane(page).screenshot({ path: `${DIR}/calendar-people-search-${theme}.png` });
      }
    });
