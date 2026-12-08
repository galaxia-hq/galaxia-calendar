# Calendar

Your Google Calendar beside your agents, looking and working like Google Calendar, with AI that proposes and never
writes on its own.

- **Views:** Day, Week, Month, Schedule, and 3 days for a narrow panel. A mini month, your calendars with their
  colors, a current-time line, an all-day row, overlapping events side by side, and working hours shaded.
- **Events:** drag in the grid to create, drag an event to move it, drag its bottom edge to resize. Each asks for a
  quick Save first. Click an event to join its call, see its place, guests and their answers, answer an invitation,
  edit, delete, duplicate or email the guests. The full editor has repeats (presets and custom), guests with
  autocomplete, video, reminders, color, busy/free and visibility, plus a Find a time tab with everyone's free/busy.
- **Keys:** `d` `w` `m` `a` `x` switch views, `t` today, `j`/`k` or the arrows next/previous, `c` create, `e` edit,
  Delete to delete, `/` search, `q` quick add, ⌘K for every command.
- **AI, by the app's own agent:** quick add in plain words ("Lunch with Maya Fri 1pm at Nopa" is read at once; what
  the app can't read goes to the agent), finding a time with AI, a daily brief each morning, and meeting prep notes.
  Each can be turned off in the settings.
- **Agents working with Calendar** read your calendar and propose: new events, changes, deletions and answers to
  invitations. Each shows as a ghost event with Accept, Edit and Discard, and the agent is told what you chose.
  Nothing is written to Google, and no invitation goes out, until you accept.
- **Notifications:** reminders ("Design review in 10 min · Join"), invitations, and the daily brief.

An app of [Galaxia](https://github.com/galaxia-hq/Galaxia) (`app.toml`: what it is, its tools, what it may do). Its
backend is the Python package `galaxia_calendar` (`python -m galaxia_calendar.backend`), its panel `panel/`.

## Connecting to Google

Calendar talks to Google with an OAuth client of your own, so your calendar goes only between your computer and
Google. The panel walks you through it:

1. Make a project in the [Google Cloud console](https://console.cloud.google.com/projectcreate).
2. Turn on the [Google Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com).
3. Set up the [consent screen](https://console.cloud.google.com/auth/branding): External. Add yourself as a test user,
   or publish it for your own use.
4. [Create an OAuth client](https://console.cloud.google.com/auth/clients/create) of type "Desktop app" and download its
   JSON.
5. Paste the JSON into the panel (or drop the file) and click "Sign in with Google".

Sign-in is Google's installed-app flow: PKCE and a redirect to a listener on `127.0.0.1` that the backend runs. The
client and the refresh token are kept in the app's data folder (`credentials.json`, readable by you only).
Disconnect in the settings deletes them. Calendar asks only for the `calendar` scope.

The app keeps a local cache (`calendar.db`) and syncs about every 30 seconds while Galaxia runs, by Google's sync
tokens. Google is behind one provider interface (`galaxia_calendar/providers.py`), so another service can be added.

## Trying it without Google

`GALAXIA_CALENDAR_PROVIDER=sample` makes Calendar use a made-up calendar placed around today, rich enough to show every
feature. `GALAXIA_CALENDAR_AGENTS=held` keeps the AI's asks without starting an agent. Both are for trying the app and
for its tests; the panel never offers them. On a scratch home:

```sh
GALAXIA_CALENDAR_PROVIDER=sample GALAXIA_CALENDAR_AGENTS=held \
  python -m galaxia.testing.serve --app . --port 4742 --home /tmp/cal-home
```

## Install

From Galaxia's Apps page, or:

```sh
galaxia apps install https://github.com/galaxia-hq/galaxia-calendar
```

## Develop

A venv with Galaxia and this app installed (Python 3.11 or newer), and the browser tests' Node packages (Node 22,
pnpm through corepack):

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install "galaxia @ git+https://github.com/galaxia-hq/Galaxia"   # or: pip install -e ../Galaxia
pip install -e .
corepack pnpm install --frozen-lockfile
corepack pnpm exec playwright install chromium firefox webkit
```

## Test

With the venv active:

```sh
python -m unittest discover -s tests                                              # Python tests, on a fake Google
python -m galaxia_app.conformance --app . -- python -m galaxia_calendar.backend   # the backend against the protocol
python -m galaxia.testing.lint_panels                                             # the panel, linted
corepack pnpm test                                                                # the panel's own unit tests
corepack pnpm e2e                                                                 # browser tests: Chromium, Firefox, WebKit
```

The Python tests run the real Google provider and sign-in against `tests/fake_google.py`, a fake of Google's token
endpoint and Calendar API served on `127.0.0.1`. They never reach Google. `SHOTS=<folder> corepack pnpm e2e
e2e/shots.spec.ts` takes screenshots of the panel, light and dark, wide and narrow.

## CI

`.github/workflows/tests.yml` runs all of these on each pull request and push to `main`, against Galaxia checked out
with a read-only deploy key (the repository secret `GALAXIA_DEPLOY_KEY`, as Galaxia's other app repositories have it).
