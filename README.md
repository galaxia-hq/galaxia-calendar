# Calendar

Your Google Calendar beside your agents, looking and working like Google Calendar, with AI that proposes and never
writes on its own.

- **Several Google accounts in one grid** (work and personal, say), as Notion Calendar and Fantastical show them.
  The calendars are grouped by account in the side column, each account a foldable header with its name, address,
  colour and state. An event two accounts have (one invited the other, or both were invited) is drawn once, marked
  with both. New events go to the default calendar of the default account, or the account last used. Changes and
  answers go through the account an event belongs to. Find a time, free/busy, the daily brief and its conflicts
  count your busy times in every account.
- **Other people's calendars:** "Search for people" in the side column, as in Google Calendar. Pick someone you've
  met (or type any address) and their calendar is on the grid for the session, in a colour of its own: their events
  if they share them with you, their busy times if they share only free/busy, or a line saying they don't share it.
  Keep adds their calendar to your list in Google ("Other calendars"); a calendar shared with you has Remove from
  list. A calendar shared as free/busy only shows its busy times as hatched "Busy" blocks. None of it counts as your
  time: Find a time, the brief's conflicts and reminders count only your own calendars and the events you're invited
  to. Agents can read a person's calendar too (`calendar_list` with their address or name).
- **Views:** Day, Week, Month, Schedule, and 3 days for a narrow panel. A mini month, your calendars with their
  colors, a current-time line, an all-day row, overlapping events side by side, and working hours shaded.
- **Events:** drag in the grid to create, drag an event to move it, drag its bottom edge to resize. Each asks for a
  quick Save first. Click an event to join its call, see its place, guests and their answers, answer an invitation,
  edit, delete, duplicate or email the guests. The full editor has repeats (presets and custom), guests with
  autocomplete, video, reminders, color, busy/free and visibility, plus a Find a time tab with everyone's free/busy.
- **Keys:** `d` `w` `m` `a` `x` switch views, `t` today, `j`/`k` or the arrows next/previous, `c` create, `e` edit,
  Delete to delete, `/` search, `q` quick add, ⌘K for every command.
- **AI, by the app's own agent** (shown with Galaxia's mark): quick add in plain words ("Lunch with Maya Fri 1pm at
  Nopa" is read at once; what the app can't read goes to the agent), finding a time with AI, a daily brief each
  morning, and meeting prep notes. Each can be turned off in the settings.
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

To add another account, open the settings, then Accounts > Add account. Calendar uses the same client, and Google
asks which account to use. Each account keeps its own sign-in and syncs on its own: one that expires or goes
offline shows its state by its name, and "Sign in again" fixes it, while the others carry on. Removing an account
deletes its sign-in and its copy of the calendar. Nothing changes in Google.

Sign-in is Google's installed-app flow: PKCE and a redirect to a listener on `127.0.0.1` that the backend runs. The
client (once) and each account's refresh token are kept in the app's data folder (`credentials.json`, readable by you
only). Removing an account deletes its token; removing the last deletes the client too. Calendar asks only for the
`calendar` scope.

The app keeps a local cache (`calendar.db`) and syncs about every 30 seconds while Galaxia runs, by Google's sync
tokens. Google is behind one provider interface (`galaxia_calendar/providers.py`), so another service can be added.

## Trying it without Google

`GALAXIA_CALENDAR_PROVIDER=sample` makes Calendar use made-up calendars placed around today, rich enough to show
every feature. There are two made-up accounts, work and personal, with a clash between them and a dinner both have.
Add account adds a third. The work account's colleagues share more or less with it: Nina Patel her full calendar,
Omar Haddad free/busy only, Lucia Ferraro nothing, and Kai Tanaka's free/busy calendar is in the list already. `GALAXIA_CALENDAR_AGENTS=held` keeps the AI's asks without starting an agent. Both are for
trying the app and for its tests; the panel never offers them. On a scratch home:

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
endpoint and Calendar API served on `127.0.0.1`. The fake serves several accounts. They never reach Google.

The browser tests run three servers from `playwright.config.ts`:
- a platform on the sample calendar (`GALAXIA_E2E_PORT`);
- the fake Google, run on its own (the port after next), which plays Google's consent page;
- a second platform with Calendar on that fake Google (the port after).

`e2e/controls.spec.ts` clicks every control of the panel, `e2e/google.spec.ts` signs in, adds an account, and
handles an expired or offline account, and `e2e/people.spec.ts` looks people up, keeps and removes their calendars
and checks the busy blocks. `CONTROLS.md` lists every control and the test that covers it.
`SHOTS=<folder> corepack pnpm e2e e2e/shots.spec.ts e2e/people.spec.ts` takes screenshots of the panel, light and dark,
wide and narrow.

## CI

`.github/workflows/tests.yml` runs all of these on each pull request and push to `main`, against Galaxia checked out
with a read-only deploy key (the repository secret `GALAXIA_DEPLOY_KEY`, as Galaxia's other app repositories have it).
