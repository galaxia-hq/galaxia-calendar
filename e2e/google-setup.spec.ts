// Calendar's setup screen, shared with Mail (panel/google-setup.js), on the platform of Calendar on a fake Google
// (playwright.config.ts; google.spec.ts has the pasted client, the waiting sign-in and the accounts after): a client
// file found in the Browser's downloads used with one click and signed in with, through the fake consent page, to a
// connected calendar; an account Mail signed in without Calendar's access connected with one click; "Set it up for me"
// -- the app's agent (held here: the test reports its steps with calendar_setup, as it would) making the client, the
// user's turns, the client downloaded to the user's Downloads picked up -- and no Browser in the task. Never Google's
// servers.
import type { FrameLocator, Page } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "./galaxia/test";
import { GATHERER } from "./galaxia/home";
import { alone, kitLoaded, openApp } from "./galaxia/app-panels";

const PORT = Number(process.env.GALAXIA_E2E_PORT || 47932);
const SITE = `http://127.0.0.1:${PORT + 1}`;
const FAKE = `http://127.0.0.1:${PORT + 2}`;
const DIR = process.env.CALENDAR_E2E_SETUP as string;
const SHARED = join(DIR, "home", "google");
const BROWSER = join(DIR, "home", "apps", "browser", "data", "downloads");
const DOWNLOADS = join(DIR, "downloads");
const ME = "dana.reyes@example.com";
const ID = "123-abc.apps.googleusercontent.com";
const MAIL = ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/gmail.compose",
  "https://www.googleapis.com/auth/gmail.send"];

test.use({ baseURL: SITE });
test.describe.configure({ timeout: 90_000 });   // (each opens the panel twice and signs in: slow on a loaded machine)

async function api(panel: FrameLocator, instance: string, path: string, body?: object) {
  const q = new URLSearchParams({ gatherer: GATHERER, instance }).toString();
  return panel.locator("body").evaluate(async (_, [path, q, body]) => {
    const r = await fetch(`/api/${path}${path.includes("?") ? "&" : "?"}${q}`, body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    return r.json();
  }, [path, q, body ?? null] as const);
}

function emptied(folder: string) {
  mkdirSync(folder, { recursive: true });
  for (const f of readdirSync(folder)) rmSync(join(folder, f), { recursive: true, force: true });
}

/** The fake Google's client, as Google names one (its id ...apps.googleusercontent.com). */
async function googleClient(page: Page) {
  const c = await (await page.request.get(`${FAKE}/_fake/client`)).json();
  c.installed.client_id = ID;
  return c;
}

/** Calendar on its setup screen, from nothing: no account, no client kept, nothing downloaded, no setup running. */
async function opened(page: Page, before?: () => void) {
  await page.request.post(`${FAKE}/_fake/as?email=${ME}`);       // (Google's page answers as the first account)
  await alone(page, "calendar");
  await page.goto("/");
  let got = await openApp(page, "Calendar", "calendar");
  await kitLoaded(got.panel);
  for (const a of (await api(got.panel, got.instance, "state")).accounts) await api(got.panel, got.instance, "remove_account", { email: a.email });
  await api(got.panel, got.instance, "google/auto/cancel", {});
  await api(got.panel, got.instance, "google/auto/dismiss", {});
  for (const f of ["client.json", "accounts", "clients"]) rmSync(join(SHARED, f), { recursive: true, force: true });
  emptied(BROWSER);
  emptied(DOWNLOADS);
  if (before) before();
  await page.reload();
  got = await openApp(page, "Calendar", "calendar");
  await kitLoaded(got.panel);
  const setup = got.panel.locator("#setup");
  await expect(setup.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
  return { ...got, setup };
}

async function report(page: Page, instance: string, args: object) {
  const got = await (await page.request.post("/api/apps/call", { data: { app: "calendar", gatherer: GATHERER, instance, tool: "setup", args } })).json();
  expect(!!got.isError, JSON.stringify(got)).toBe(false);
  return got.content.map((c: { text?: string }) => c.text || "").join("\n");
}

/** A press that opens Google's consent page in a tab of its own (the fake's: straight back to the app). */
async function consented(page: Page, press: () => Promise<void>) {
  const tab = page.context().waitForEvent("page");
  await press();
  const got = await tab;
  await expect(got.locator("body")).toContainText("Calendar is connected");
  const url = new URL(got.url());
  await got.close();
  return url;
}

test.afterEach(async ({ page }) => {
  await page.request.post(`${FAKE}/_fake/as?email=${ME}`);
  await alone(page, "calendar", false);
});

test("a client in the Browser's downloads: Use it, signed in through Google's page, the calendar connected", async ({ page }) => {
  const c = await googleClient(page);
  const { panel, instance, setup } = await opened(page, () => writeFileSync(join(BROWSER, `client_secret_${ID}.json`), JSON.stringify(c)));
  const found = setup.locator(".gs-found");
  await expect(found).toContainText(`Use the Google client in Browser/client_secret_${ID}.json?`);
  await consented(page, () => found.getByRole("button", { name: "Use it" }).click());
  await expect(panel.locator("#view .ev", { hasText: "Planning" })).toBeVisible();
  expect(existsSync(join(BROWSER, `client_secret_${ID}.json`))).toBe(false);     // (the Browser's copy deleted)
  const acct = JSON.parse(readFileSync(join(SHARED, "accounts", `${ME}.json`), "utf8"));
  expect([acct.apps, acct.client_id]).toEqual([["calendar"], ID]);
  expect((await api(panel, instance, "state")).setup.client).toBe("123-abc.apps…");
});

test("an account Mail signed in without Calendar's access: one click connects it", async ({ page }) => {
  const c = await googleClient(page);
  const { panel, instance, setup } = await opened(page, () => {
    mkdirSync(join(SHARED, "accounts"), { recursive: true });
    writeFileSync(join(SHARED, "client.json"), JSON.stringify(c), { mode: 0o600 });
    writeFileSync(join(SHARED, "accounts", `${ME}.json`), JSON.stringify({ address: ME, refresh_token: "rt-good",
      client_id: ID, scopes: MAIL, apps: ["mail"], left: [], updated: 1 }), { mode: 0o600 });
  });
  await expect(setup.locator(".gs-offers")).toContainText("Signed in for another app");
  const url = await consented(page, () => setup.getByRole("button", { name: `Connect ${ME}` }).click());
  expect(url.origin).toBe(SITE.replace(String(PORT + 1), url.port));       // (the app's own listener answered)
  await expect(panel.locator("#view .ev", { hasText: "Planning" })).toBeVisible();
  const acct = JSON.parse(readFileSync(join(SHARED, "accounts", `${ME}.json`), "utf8"));
  expect(acct.apps).toEqual(["mail", "calendar"]);
  expect(acct.scopes).toContain("https://www.googleapis.com/auth/calendar");
  expect(acct.scopes).toContain(MAIL[0]);
  // removed from Calendar: Mail still uses it, so it stays (and isn't taken up again here)
  await panel.getByRole("button", { name: "Calendar settings" }).click();
  await panel.locator(`#settings .acct-row[data-account='${ME}']`).getByRole("button", { name: "Remove" }).click();
  await expect(panel.locator("#modal")).toContainText("Mail still uses its Google sign-in.");
  await panel.locator("#modal").getByRole("button", { name: "Remove" }).click();
  await expect(setup.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
  expect(JSON.parse(readFileSync(join(SHARED, "accounts", `${ME}.json`), "utf8")).left).toEqual(["calendar"]);
  await expect(setup.locator(".gs-offers")).toHaveCount(0);
  expect((await api(panel, instance, "state")).accounts).toEqual([]);
});

test("Set it up for me: steps, the user's turn, the client downloaded to Downloads picked up; no Browser in the task", async ({ page }) => {
  const c = await googleClient(page);
  const { panel, instance, setup } = await opened(page);
  await setup.getByRole("button", { name: "Set it up for me" }).click();
  await expect(setup.locator(".gs-steps .gs-step")).toHaveCount(8);
  let request = (await api(panel, instance, "state")).setup.google.auto.request;
  await report(page, instance, { request, step: "login", state: "your_turn" });
  await expect(setup.locator(".gs-turn")).toHaveText("Your turn in the Browser: log in to Google.");
  await report(page, instance, { request, step: "login", state: "done", account: ME });
  await expect(setup).toContainText(`Using ${ME} in the Browser.`);
  await report(page, instance, { request, step: "client", state: "done" });
  writeFileSync(join(DOWNLOADS, "client_secret_new.json"), JSON.stringify(c));   // (the user's own Chrome: Downloads)
  await expect(setup.locator(".gs-ready")).toHaveText("✓ Client ready. Sign in with Google to finish.");
  expect(existsSync(join(DOWNLOADS, "client_secret_new.json"))).toBe(true);     // (the user's Downloads: only read)
  await expect(setup.getByRole("button", { name: "Sign in with Google" })).toBeVisible();
  // again, with no Browser in the task: said so, with Try again and Do it yourself
  await api(panel, instance, "google/auto", {});
  request = (await api(panel, instance, "state")).setup.google.auto.request;
  await report(page, instance, { request, step: "browser", state: "failed", note: "no_browser" });
  await expect(setup.locator(".gs-turn.bad")).toContainText("No Browser in this task.");
  await setup.getByRole("button", { name: "Do it yourself" }).click();
  await expect(setup.locator(".gs-steps")).toHaveCount(0);
  await expect(setup.getByRole("button", { name: "Sign in with Google" })).toBeVisible();
});
