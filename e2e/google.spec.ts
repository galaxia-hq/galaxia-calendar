// Calendar on Google, signed in to in the browser: a platform of its own (playwright.config.ts, the port after the
// sample's) with the app on a fake Google (tests/fake_google.py: its consent page sends the browser straight back with
// a code, as the account a test chose) -- never Google's servers. The setup screen; a first account, then a second
// from the settings; an account expired, signed in to again from the banner and from the settings; one offline,
// tried again; a sign-in given up; the accounts removed, back to the setup screen.
import type { FrameLocator, Page } from "@playwright/test";
import { rmSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "./galaxia/test";
import { GATHERER } from "./galaxia/home";
import { alone, kitLoaded, openApp } from "./galaxia/app-panels";

const PORT = Number(process.env.GALAXIA_E2E_PORT || 47932);
const SITE = `http://127.0.0.1:${PORT + 1}`;
const FAKE = `http://127.0.0.1:${PORT + 2}`;
const ME = "dana.reyes@example.com";
const OTHER = "dana@home.example";
const SHARED = join(process.env.CALENDAR_E2E_SETUP as string, "home", "google");   // (the sign-in shared with Mail)

test.use({ baseURL: SITE });

async function opened(page: Page) {
  await alone(page, "calendar");
  await page.goto("/");
  const got = await openApp(page, "Calendar", "calendar");
  await kitLoaded(got.panel);
  await expect(got.panel.locator("#app.ready")).toBeVisible();
  return got;
}

async function api(panel: FrameLocator, instance: string, path: string, body?: object) {
  const q = new URLSearchParams({ gatherer: GATHERER, instance }).toString();
  return panel.locator("body").evaluate(async (_, [path, q, body]) => {
    const r = await fetch(`/api/${path}${path.includes("?") ? "&" : "?"}${q}`, body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    return r.json();
  }, [path, q, body ?? null] as const);
}

const fake = (page: Page, what: string) => page.request.post(`${FAKE}/_fake/${what}`);

/** Text pasted into a box, as a paste fills it (Playwright's fill leaves this textarea empty in Firefox). */
async function pasted(box: import("@playwright/test").Locator, text: string) {
  await box.evaluate((n, v) => {
    (n as HTMLTextAreaElement).value = v;
    n.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertFromPaste" }));
  }, text);
  await expect(box).toHaveValue(text);
}

/** A press that opens Google's consent page in a tab of its own (the fake's: straight back to the app). */
async function consented(page: Page, press: () => Promise<void>) {
  const tab = page.context().waitForEvent("page");
  await press();
  const got = await tab;
  await expect(got.locator("body")).toContainText(/Calendar is connected|Choose an account/);
  const said = (await got.locator("body").textContent()) || "";
  await got.close();
  return said;
}

test.afterEach(async ({ page }) => {
  await fake(page, "offline?on=0");
  await fake(page, "hold?on=0");
  await alone(page, "calendar", false);
});

test("the setup screen, two accounts signed in, one expired and offline, signed in again, both removed", async ({ page }) => {
  const { panel, instance } = await opened(page);
  for (const a of (await api(panel, instance, "state")).accounts) await api(panel, instance, "remove_account", { email: a.email });
  for (const f of ["client.json", "accounts"]) rmSync(join(SHARED, f), { recursive: true, force: true });   // (no client kept)
  await page.reload();
  const again = await openApp(page, "Calendar", "calendar");
  const p = again.panel;
  const setup = p.locator("#setup");
  await expect(setup.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
  // under "Use another client" (google-setup.spec.ts has the rest of the screen): the steps' links, Google Cloud
  // console pages opened in a tab of their own
  await setup.locator("details.gs-other summary").click();
  for (const [name, href] of [["Make a Google Cloud project", "projectcreate"], ["Turn on the Google Calendar API", "calendar-json.googleapis.com"],
    ["Set up the consent screen", "auth/branding"], ["Create an OAuth client", "auth/clients/create"]]) {
    const link = setup.getByRole("link", { name });
    await expect(link).toHaveAttribute("href", new RegExp(`^https://console\\.cloud\\.google\\.com/.*${href.replace(/\./g, "\\.")}`));
    await expect(link).toHaveAttribute("target", "_blank");
  }
  // a client that isn't one: said why
  await pasted(setup.getByLabel("Your OAuth client's JSON"), '{"web": {"client_id": "x"}}');
  await setup.getByRole("button", { name: "Sign in with this client" }).click();
  await expect(setup.locator(".err")).toContainText("Web application client");
  // the consent page waiting: the screen says so, with the link again and Start over
  await fake(page, "hold?on=1");
  const client = await (await page.request.get(`${FAKE}/_fake/client`)).text();
  await pasted(setup.getByLabel("Your OAuth client's JSON"), client);
  expect(await consented(page, () => setup.getByRole("button", { name: "Sign in with this client" }).click())).toContain("Choose an account");
  await expect(setup.getByRole("heading", { name: "Finish signing in in your browser" })).toBeVisible();
  await expect(setup.getByRole("link", { name: "Open Google's sign-in page again" })).toHaveAttribute("href", new RegExp(`^${FAKE}/o/oauth2/auth\\?`));
  await setup.getByRole("button", { name: "Start over" }).click();
  await expect(setup.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
  expect((await api(p, again.instance, "state")).setup.signing).toBe(false);
  // signed in: the client kept, so it needn't be pasted again
  await fake(page, "hold?on=0");
  await fake(page, `as?email=${ME}`);
  await expect(setup).toContainText("Client cid.apps.exa");                 // (kept, shared with Mail)
  await consented(page, () => setup.getByRole("button", { name: "Sign in with Google" }).click());
  await expect(p.locator("#view .ev", { hasText: "Planning" })).toBeVisible();
  await expect(p.locator("#side .acct")).toHaveCount(1);
  // a second account, from the settings
  await fake(page, `as?email=${OTHER}`);
  await p.getByRole("button", { name: "Calendar settings" }).click();
  const set = p.locator("#settings");
  await consented(page, () => set.getByRole("button", { name: "Add account" }).click());
  await expect(set.locator(".acct-row")).toHaveCount(2);
  await expect(set.locator(`.acct-row[data-account='${OTHER}']`)).toContainText("Connected");
  await set.getByRole("button", { name: "Close settings" }).click();
  await expect(p.locator("#view .ev", { hasText: "Piano lesson" })).toBeVisible();
  await expect(p.locator("#side .acct")).toHaveCount(2);
  // one expired: its header and the banner say so; the other still syncs. Signed in again from the banner
  await fake(page, `revoke?email=${OTHER}`);
  await api(p, again.instance, "sync", {});
  const banner = p.locator("#banner");
  await expect(banner).toContainText(`${OTHER}: the Google sign-in expired`);
  await expect(p.locator(`#side .acct[data-account='${OTHER}'] .acct-state`)).toHaveText("Sign in again");
  await expect(p.locator(`#side .acct[data-account='${ME}'] .acct-state`)).toHaveCount(0);
  await consented(page, () => banner.getByRole("button", { name: "Sign in again" }).click());
  await expect(banner).toBeHidden();
  // expired again: signed in again from its row in the settings
  await fake(page, `revoke?email=${OTHER}`);
  await api(p, again.instance, "sync", {});
  await p.getByRole("button", { name: "Calendar settings" }).click();
  const row = set.locator(`.acct-row[data-account='${OTHER}']`);
  await expect(row).toContainText("Sign-in expired");
  await consented(page, () => row.getByRole("button", { name: "Sign in again" }).click());
  await expect(row).toContainText("Connected");
  // a sign-in given up from the settings: Cancel
  await fake(page, "hold?on=1");
  await consented(page, () => set.getByRole("button", { name: "Add account" }).click());
  await expect(set).toContainText("Waiting for Google…");
  await set.getByRole("button", { name: "Cancel" }).click();
  await expect(set).not.toContainText("Waiting for Google…");
  await fake(page, "hold?on=0");
  await set.getByRole("button", { name: "Close settings" }).click();
  // offline: the banner, and Try again once back
  await fake(page, "offline?on=1");
  await api(p, again.instance, "sync", {});
  await expect(banner).toContainText("Offline");
  await fake(page, "offline?on=0");
  await banner.getByRole("button", { name: "Try again" }).click();
  await expect(banner).toBeHidden();
  // both removed (asked first): the setup screen again
  await p.getByRole("button", { name: "Calendar settings" }).click();
  for (const email of [OTHER, ME]) {
    await set.locator(`.acct-row[data-account='${email}']`).getByRole("button", { name: "Remove" }).click();
    await p.locator("#modal").getByRole("button", { name: "Remove" }).click();
    await expect(set.locator(`.acct-row[data-account='${email}']`)).toHaveCount(0);
  }
  await expect(setup.getByRole("heading", { name: "Connect your Google Calendar" })).toBeVisible();
  expect((await api(p, again.instance, "state")).setup.has_client).toBe(false);
});
