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
- **Tell the agent:** every event's details, an agent's suggestion, and the bubble of an empty slot you click or drag
  have a "Tell the agent…" box. What you type goes, as you wrote it, to Calendar's own agent with what you selected:
  "add Maya to this", "move this to tomorrow same time", "book a room and invite Maya", "block this for focus". The
  agent answers with a suggestion, a note on the event, or a question in the panel. It's your own message, so no AI
  setting turns it off.
- **AI, by the app's own agent** (named "Calendar", made with Calendar as it opens; shown with Galaxia's mark): quick add in plain words ("Lunch with Maya Fri 1pm at
  Nopa" is read at once; what the app can't read goes to the agent), finding a time with AI, and a daily brief each
  morning. Each can be turned off in the settings.
- **Agents working with Calendar** read your calendar and propose: new events, changes, deletions and answers to
  invitations. A change can be any detail the editor has: time, title, place, description (or text added under it),
  guests (added or taken off, everyone else kept with their answers), video, repeat, reminders, colour, busy/free,
  visibility, what guests may do, or another calendar of the same account. Each shows as a ghost event with Accept,
  Edit and Discard, listing each change, and the agent is told what you chose. Nothing is written to Google, and no
  invitation goes out, until you accept; then Google emails the guests, as when you save in the editor.
- **Notifications:** reminders ("Design review in 10 min · Join"), invitations, and the daily brief.

An app of [Galaxia](https://github.com/galaxia-hq/Galaxia) (`app.toml`: what it is, its tools, what it may do). Its
backend is the Python package `galaxia_calendar` (`python -m galaxia_calendar.backend`), its panel `panel/`.

## Connecting to Google

Calendar signs in to Google with an OAuth client of your own, so your calendar goes only between your computer and
Google. Calendar and Mail share the client and the sign-in: you set it up once, and an account you connect in one app
connects in the other. What you do yourself is only what Google needs a person for: log in to Google, tick Google's
"I agree" box, and click Allow.

The setup screen first uses what is there:

- **A client both apps share already:** "Sign in with Google".
- **A Google client file in your downloads** (Google names it `client_secret_….json`; any name works, as long as it
  is a Desktop app client): "Use it" keeps it and opens Google's sign-in. Calendar looks in the Galaxia Browser's
  downloads and in `~/Downloads`, reading only small `.json` files there. It deletes the Browser's copy once it is
  kept, and never changes anything in your own Downloads.
- **Otherwise, "Set it up for me":** Calendar's agent makes the client in the Galaxia Browser of its task. It creates
  a new Google Cloud project, turns on the Gmail and Calendar APIs, sets up the consent screen and publishes it, then
  creates a Desktop app client and downloads it. The screen shows each step, and says when it's your turn: log in to
  Google, then tick "I agree". If Google won't publish the app, the screen asks for your addresses to add as test
  users. Calendar takes the downloaded client by itself. The agent never types a password, never ticks Google's box,
  and never reads the client's secret. Cancel stops it. If the task has no Browser, the screen asks you to add one.
- **"Use another client"** (folded): the console's steps by hand, and a box to paste the client's JSON or drop its
  file.

An account signed in from Mail shows up in Calendar by itself. One Mail signed in before Calendar asked for its
access shows as "Connect <address>": one click, and Google adds Calendar's access. To add another account, open the
settings, then Accounts > Add account; Google asks which account to use. Each account syncs on its own: one that
expires or goes offline shows its state by its name, and "Sign in again" fixes it, while the others carry on.

**How it signs in:** Google's installed-app flow, PKCE and a redirect to a listener on `127.0.0.1` that the backend
runs.

**Where it's kept:** the shared sign-in is in the Galaxia home, in `google/`, a folder readable by you only:

- `client.json`: the client.
- `apps.json`: each app's scopes.
- `accounts/<address>.json`: one per account, with its refresh token, the scopes Google granted, and the apps using
  it.

Each sign-in asks for every app's scopes; Calendar's is `calendar`. Each app refreshes its own access tokens, in
memory.

**Removing an account** deletes its copy of the calendar; nothing changes in Google. Its Google sign-in is turned off
(revoked) only when no other app uses it, and the client is deleted with the last account. Calendar never takes an
account you removed back by itself. A sign-in that lapses is notified once.

**Moving in:** a Calendar that kept its own sign-in (`credentials.json`) moves it into the shared folder on its first
start, and keeps the old file as `credentials.moved.json`.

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
