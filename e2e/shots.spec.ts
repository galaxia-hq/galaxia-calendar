// Screenshots of the panel on the sample calendar (its two accounts, work and personal), light and dark, wide and
// narrow, and of the setup screen on Google (the fake's platform, playwright.config.ts) -- SHOTS=<folder> to take
// them: for looking at, not asserted.
import { expect, test } from "./galaxia/test";
import { alone, kitLoaded, openApp, pickTheme } from "./galaxia/app-panels";
import { GATHERER } from "./galaxia/home";
import type { Page } from "@playwright/test";
import { mkdirSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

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

// the setup screen's states (shared with Mail: panel/google-setup.js), wide light and narrow dark
const SETUP_DIR = process.env.CALENDAR_E2E_SETUP as string;
const SHARED = join(SETUP_DIR, "home", "google");
const DOWNLOADS = join(SETUP_DIR, "downloads");
const ID = "123-abc.apps.googleusercontent.com";
const CLIENT = { installed: { client_id: ID, client_secret: "shot-secret", auth_uri: "https://accounts.google.com/o/oauth2/auth",
  token_uri: "http://127.0.0.1:9/token", redirect_uris: ["http://localhost"] } };
const STATES: [string, () => void, boolean][] = [
  ["found", () => writeFileSync(join(DOWNLOADS, "galaxia-google-client.json"), JSON.stringify(CLIENT)), false],
  ["kept", () => {
    mkdirSync(join(SHARED, "accounts"), { recursive: true });
    writeFileSync(join(SHARED, "client.json"), JSON.stringify(CLIENT), { mode: 0o600 });
    writeFileSync(join(SHARED, "accounts", "dana@example.com.json"), JSON.stringify({ address: "dana@example.com", refresh_token: "rt",
      client_id: ID, scopes: ["https://www.googleapis.com/auth/gmail.modify"], apps: ["mail"], left: [], updated: 1 }), { mode: 0o600 });
  }, false],
  ["auto", () => {}, true],
];
test.describe("on Google, the setup screen's states", () => {
  test.use({ baseURL: `http://127.0.0.1:${PORT + 1}` });
  for (const [name, before, auto] of STATES)
    for (const [theme, w, h] of [["light", 1200, 800], ["dark", 800, 800]] as const)
      test(`calendar google setup ${name} ${theme}`, async ({ page }) => {
        let { panel, instance } = await shown(page, theme, w, h);
        const q = new URLSearchParams({ gatherer: GATHERER, instance }).toString();
        const post = (path: string, body: object = {}) => panel.locator("body").evaluate(async (_, [p, qs, b]) =>
          (await fetch(`/api/${p}?${qs}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) })).json(), [path, q, body] as const);
        const st = await panel.locator("body").evaluate(async (_, qs) => (await fetch(`/api/state?${qs}`)).json(), q);
        for (const a of st.accounts) await post("remove_account", { email: a.email });
        await post("google/auto/cancel");
        await post("google/auto/dismiss");
        for (const f of ["client.json", "accounts"]) rmSync(join(SHARED, f), { recursive: true, force: true });
        mkdirSync(DOWNLOADS, { recursive: true });
        for (const f of readdirSync(DOWNLOADS)) rmSync(join(DOWNLOADS, f), { force: true });
        before();
        await page.reload();
        ({ panel, instance } = await openApp(page, "Calendar", "calendar"));
        await kitLoaded(panel);
        await expect(panel.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
        if (auto) {
          await panel.getByRole("button", { name: "Set it up for me" }).click();
          const request = await panel.locator("body").evaluate(async (_, qs) => (await (await fetch(`/api/state?${qs}`)).json()).setup.google.auto.request, q);
          for (const args of [{ step: "browser", state: "done" }, { step: "login", state: "your_turn" }])
            await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "setup", args: { request, ...args } } });
          await expect(panel.locator(".gs-turn")).toBeVisible();
        }
        await page.waitForTimeout(400);
        await pane(page).screenshot({ path: `${DIR}/calendar-gsetup-${name}-${theme}${w < 1000 ? "-narrow" : ""}.png` });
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
