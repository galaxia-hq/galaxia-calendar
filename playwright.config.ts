// Calendar's browser tests, as an app's own repository runs them (galaxia/testing/README.md): a platform of an
// installed Galaxia, on its test home, with this folder installed as an app and no other (`serve --app .`), and
// Galaxia's Playwright helpers linked in at e2e/galaxia (`e2e_path --link`). GALAXIA_PYTHON: the Python Galaxia is
// installed in (default python3); GALAXIA_E2E_PORT: the platform's port. The calendar is the made-up sample one
// (GALAXIA_CALENDAR_PROVIDER=sample), and asks of the app's own agent are kept, never sent (GALAXIA_CALENDAR_AGENTS=held):
// the test home has no agent to answer them, and none is started.
//
// A second platform, at the port after, runs Calendar on Google -- a fake Google (tests/fake_google.py, at the port
// after that), never Google's servers -- for the tests of signing in (e2e/google.spec.ts, e2e/google-setup.spec.ts):
// the setup screen, accounts added and signed in to again, the banners of an account expired or offline. Its home and
// the folder it reads as the user's Downloads are made here, once, and named to the tests in CALENDAR_E2E_SETUP
// (<it>/home, <it>/downloads): the tests put client files and the shared sign-in's files there.
import { defineConfig, devices } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PYTHON = process.env.GALAXIA_PYTHON || "python3";
// Its default ports (PORT to PORT + 2) are below the ports a system hands out itself (Linux's 32768-60999, macOS's
// and Windows' 49152-65535), where one the platform takes for an app's panel could be one first, and no other app's
// tests use them (galaxia/testing/README.md, "Browser tests").
const PORT = Number(process.env.GALAXIA_E2E_PORT || 27950);
const GOOGLE_PORT = PORT + 1; // Calendar on the fake Google (e2e/google.spec.ts reads the same)
const FAKE_PORT = PORT + 2; // the fake Google
process.env.GALAXIA_CALENDAR_PROVIDER = process.env.CALENDAR_E2E_PROVIDER || "sample"; // ("google": its setup screen)
process.env.GALAXIA_CALENDAR_AGENTS = "held";
process.env.GALAXIA_CALENDAR_ASK_STALE = "20"; // an ask unanswered shows "No answer yet" after 20 s, not 5 minutes
delete process.env.GALAXIA_CALENDAR_GOOGLE; // never a fake's left over
if (!process.env.CALENDAR_E2E_SETUP) {        // (the runner's: its workers are given the same, in their environment)
  process.env.CALENDAR_E2E_SETUP = mkdtempSync(join(tmpdir(), "calendar-e2e-"));
  mkdirSync(join(process.env.CALENDAR_E2E_SETUP, "downloads"));
}
process.env.GALAXIA_GOOGLE_DOWNLOADS = join(process.env.CALENDAR_E2E_SETUP, "downloads");   // (never the user's own)
execFileSync(PYTHON, ["-m", "galaxia.testing.e2e_path", "--link", "e2e/galaxia"]);

const USE = {
  baseURL: `http://127.0.0.1:${PORT}`,
  viewport: { width: 1300, height: 900 },
  locale: "en-US",
  timezoneId: "UTC",
  trace: "retain-on-failure" as const,
};

export default defineConfig({
  testDir: "e2e",
  workers: 1, // one platform, one home
  expect: { timeout: 10_000 }, // (a loaded machine: a panel's backend answers in its own time)
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], ...USE, channel: process.env.PW_CHANNEL || undefined },
    },
    { name: "firefox", use: { ...devices["Desktop Firefox"], ...USE } },
    { name: "webkit", use: { ...devices["Desktop Safari"], ...USE } },
  ],
  webServer: [
    {
      command: `${PYTHON} -m galaxia.testing.serve --app . --port ${PORT}`,
      url: `http://127.0.0.1:${PORT}/api/home`,
      reuseExistingServer: !!process.env.GALAXIA_E2E_REUSE, // (a platform already serving there: screenshots while developing)
      timeout: 120_000,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      command: `${PYTHON} tests/fake_google.py --port ${FAKE_PORT}`,
      url: `http://127.0.0.1:${FAKE_PORT}/_fake/client`,
      reuseExistingServer: !!process.env.GALAXIA_E2E_REUSE,
      timeout: 30_000,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      command: `${PYTHON} -m galaxia.testing.serve --app . --port ${GOOGLE_PORT} --home ${join(process.env.CALENDAR_E2E_SETUP, "home")}`,
      url: `http://127.0.0.1:${GOOGLE_PORT}/api/home`,
      reuseExistingServer: !!process.env.GALAXIA_E2E_REUSE,
      timeout: 120_000,
      stdout: "ignore",
      stderr: "pipe",
      env: { GALAXIA_CALENDAR_PROVIDER: "google", GALAXIA_CALENDAR_GOOGLE: `http://127.0.0.1:${FAKE_PORT}`,
        OAUTHLIB_INSECURE_TRANSPORT: "1" },
    },
  ],
});
