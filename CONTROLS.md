# Calendar's controls

Every control of the Calendar panel: where it is, what it does, how it was checked, and the result. Each was
clicked in a real browser on a scratch platform: the sample calendar with its two made-up accounts (work and
personal), and Google through a fake (`tests/fake_google.py`) for signing in. Each was checked for what it says
it does, in the panel and in the backend's state, which is read from its routes as the panel reads them. What an
agent is told is checked in the Python tests (`tests/test_calendar.py`), and once with a real agent (below).

**Checked by:** the browser test in `e2e/controls.spec.ts` (C), `e2e/google.spec.ts` (G), `e2e/google-setup.spec.ts`
(S), `e2e/calendar.spec.ts` (K) or `e2e/people.spec.ts` (P), named by its title. All run in Chromium, Firefox and WebKit.

**Result:** "works", or "fixed" with what was wrong (each fix is in the commit's message too).

## The bar

| Control | Where | What it does | Checked by | Result |
|---|---|---|---|---|
| Main menu ☰ | bar, left | shows or hides the calendars column (narrow: over the grid) | C "the bar…", K "a narrow panel…" | works |
| Today | bar | back to today | C "the bar…" | works |
| Previous / Next | bar | the previous or next day, week or month | C "the bar…" | works |
| Quick add box | bar | plain words → a Save bubble when Calendar can read them, else asked of the Calendar agent; Esc clears it, Esc again leaves it | C "the bar…", K "quick add…", C "asks with no answer yet…" | works |
| Quick add + (narrow) | bar, narrow only | opens the quick add box over the bar | C "a narrow panel…" | works |
| Search 🔍 | bar | opens and closes search; Enter searches, a result opens its event | C "the bar…" | works |
| View menu | bar, right | Day, Week, Month, Schedule, 3 days; arrows move, Enter picks, Esc closes | C "the bar…" | works |
| Settings ⚙ | bar, right (hidden when narrow: in the column) | opens the settings | C "settings…" | works |

## Keys (focus not in a text field)

| Key | What it does | Checked by | Result |
|---|---|---|---|
| d w m a x | Day, Week, Month, Schedule, 3 days | C "every key…" | works |
| j k, n p, → ← | next / previous period | C "every key…" | works |
| t | today | C "every key…" | works |
| c | the editor, new event | C "every key…" | works |
| e | edit the event picked | C "every key…" | works |
| Delete / Backspace | delete the event picked (Undo in the toast) | K "deleted by keyboard…" | works |
| / | search | C "every key…" | works |
| q | quick add | C "every key…" | works |
| f | the editor's Find a time | C "every key…" | works |
| b | today's brief asked of the Calendar agent | C "every key…" | **fixed**: listed in the palette as B, but did nothing |
| ? and ⌘K | the command palette | C "every key…" | works |
| Esc | closes the topmost: palette, menu, bubble, popover, editor, settings, search, the narrow column; else goes on to the page | C, K (each test) | works |
| Enter / Space on an event | opens its popover | C "an event's popover…", C "schedule…" | works |
| ⌘Enter in the editor | saves | C "the editor saved by ⌘Enter…" | works |

## The calendars column

| Control | What it does | Checked by | Result |
|---|---|---|---|
| Create | the editor, new event | C "the side column…" | works |
| Mini month: ‹ › | the previous / next month | C "the side column…" | works |
| Mini month: a day | goes to that day | C "the side column…" | works |
| Invitations: the title | opens the invitation's popover | C "an invitation answered…" | works |
| Invitations: Yes / No / Maybe | answers (through the account invited); leaves the list | C "an invitation answered…" | works |
| Find a time box | an address: the editor's Find a time with them; words: asked of the Calendar agent | C "the side column…" | works |
| An account's header | folds or unfolds that account's calendars (its name, address, state) | C "the side column…" | works (new) |
| A calendar's checkbox | shows or hides that calendar, saved; mouse and Space | C "the side column…" | **fixed**: by keyboard the focus was lost when the column was drawn again |
| Settings (narrow) | the settings | C "a narrow panel…" | works |

## Other people's calendars

Looked up with "Search for people", or shared with the user as free/busy only (`people.js`; the backend's
`people.py`). None of it counts as the user's own time (Python `test_others_never_count_as_the_users_time`).

| Control | Where | What it does | Checked by | Result |
|---|---|---|---|---|
| Search for people | column, under the mini month | people met before suggested as you type; ↓ ↑ move, Enter or a click picks, Esc closes the list, then clears | P "search for people…" | works (new) |
| An address typed in full | Search for people | "Look up <address>": anyone, met before or not | P "search for people…" | works (new) |
| Someone already shown, or in the list | Search for people | said so in a toast; a calendar in the list but hidden is shown | P "search for people…", P "keep someone's calendar…" | works (new) |
| A person's row | column, under People | their colour, name and what they share (Free/busy only, or "Doesn't share their calendar with you"); its tooltip names the account that reads it | P "search for people…" | works (new) |
| Keep | a person's row | their calendar added to that account's calendar list (Google's "Other calendars"), shown, and synced | P "keep someone's calendar…" | works (new) |
| × | a person's row | takes them off the grid (until looked up again) | P "search for people…" | works (new) |
| A person's event | Day, Week, 3 days, Month, Schedule | its popover: read only, "<name>'s calendar"; no edit, delete or answer | P "search for people…" | works (new) |
| A busy block | every view | its popover: "Busy · <name> · only free/busy is shared", Find a time with them | P "search for people…", P "a calendar shared as free/busy only…" | works (new) |
| Find a time with them | a busy block's popover | the editor's Find a time with that person | P "search for people…" | works (new) |
| A free/busy-only calendar's checkbox | column, Other calendars | shows or hides its busy blocks | P "a calendar shared as free/busy only…" | works (new) |
| A shared calendar's ⋮ | column, a calendar not the user's own (on hover or focus) | its menu: Remove from list | P "keep someone's calendar…" | works (new) |
| Remove from list | that menu | asks first (Cancel / Remove); takes it off the account's list in Google, nothing of theirs changed | P "keep someone's calendar…" | works (new) |

## The views

| Control | Where | What it does | Checked by | Result |
|---|---|---|---|---|
| An event | every view | opens its popover | C, K | works |
| Drag in empty grid | Day, Week, 3 days | a new event's Save bubble | K "an event made by dragging…" | works |
| Drag an event | Day, Week | moved: asked first (Save / Cancel / Esc), Undo in the toast | C "the week's grid…" | works |
| An event's bottom edge | Day, Week | resized: asked first, Undo | C "the week's grid…" | works |
| Drag across the all-day row | Day, Week | a new all-day event over those days | C "the all-day row…" | works |
| "N more" in the all-day row | Day, Week | shows every all-day event | C "the editor's video…" | **fixed**: opened a new-event bubble instead |
| All-day fold ⌄ | Day, Week, gutter | shows fewer or all all-day events | C "the editor's video…" | works |
| A day's number | Week, Month | that day in Day view | C "the all-day row…", C "month…" | works |
| A month cell | Month | a new all-day event there | C "month…" | works |
| Drag an event | Month | moved to another day, asked first | C "month…" | works |
| "N more" | Month | that day in Day view | C "month…" (when a day is full) | works |
| A day's date | Schedule | that day in Day view | C "schedule…" | works |
| Show more | Schedule | five more weeks | C "schedule…" | works |
| A ghost event | every view | the agent's suggestion: its popover | C "agents' suggestions…" | works |

## The event's popover

| Control | What it does | Checked by | Result |
|---|---|---|---|
| Edit ✎ | the editor | C "an event's popover…" | works |
| Delete 🗑 | deleted in 6 s, Undo in the toast | C "the week's grid…" | works |
| Email guests ✉ | mailto: the guests, the title as subject | C "an event's popover…" | works |
| Duplicate | the editor with a copy | C "an event's popover…" | works |
| Close × | closes it | C "an event's popover…" | works |
| Join with … | the call's link, in a new tab | C, K | works |
| The place | Google Maps search, in a new tab | C "an event's popover…" | works |
| Links in the description | opened in a new tab | K "views by keyboard…" | works |
| Tell the agent… | the user's words, as they are, to the Calendar agent with this event (this occurrence, for a repeating one); Enter sends, Shift+Enter a new line, Esc closes the popover; Calendar's keys typed in it stay in it; "Sent to the agent" and a link to its conversation | C "Tell agent in an event's popover…" | works (new: Prepare, and its Write again / Ask again, removed) |
| Note | a note an agent kept on the event (calendar_note), shown under its details | C "notes the Calendar agent wrote…" | works |
| Going? Yes / No / Maybe | the answer, through the account invited | C "an event's popover…", C "Going? on the event both accounts have…" | works |
| Going? "as …" | which account answers, when two were invited | Python `test_writes_go_through_the_account…` | works (new; the sample has no invitation to both) |
| A suggestion's banner: Accept / Edit / Discard | on an event an agent suggests changing: each change listed ("+ Maya Chen, − Leo Park", "Notify 30 minutes before"), and what Google emails the guests on Accept | C "agents' suggestions…", C "suggestion popovers…", C "a suggested guest change…" | works |
| Tell the agent… on a suggestion's ghost | the words with the suggestion; the agent's new suggestion takes its place | C "Tell agent on an empty slot…"; Python `test_about_a_suggestion…` | works (new) |

## The bubble and the scope question

| Control | What it does | Checked by | Result |
|---|---|---|---|
| Title, Enter | saves the new event | K, C | works |
| Tell the agent… | an empty slot's (dragged, clicked, or in the all-day row): the words with the slot's start, end and calendar, no event saved | C "Tell agent on an empty slot…" | works (new) |
| More options | the editor with what was given | C "the all-day row…" | works |
| Save / Cancel | the move or resize saved, or put back | C "the week's grid…" | works |
| This event / This and following / All events, OK / Cancel, Enter, Esc | which occurrences of a series change | C "a repeating event…" | works |

## The editor

| Control | What it does | Checked by | Result |
|---|---|---|---|
| Close × / Esc | closes without saving | C "the editor saved by ⌘Enter…" | works |
| Title, Save, ⌘Enter | saved | C "the editor: every field…" | works |
| Dates, times, end date | when | C "the editor: every field…" | works |
| All day | all day on and off | C "the editor: every field…" | works |
| Time zone | the event's zone | C "the editor: every field…" | works |
| Repeat (presets) | none, daily, weekly, monthly, yearly, weekdays | K "quick add…" | works |
| Custom repeat: every N, unit, weekdays, ends never / on / after | a custom rule, said in words | C "the editor: every field…" | **fixed**: back to weekly, no weekday was set |
| Location, Description | saved | C "the editor: every field…" | works |
| Add Google Meet / Don't add / Remove / Join | video on or off | C "the editor: every field…", C "the editor's video…" | works |
| Notifications: number, unit, remove, Add notification | reminders | C "the editor: every field…" | works |
| Calendar | every account's calendars, grouped by account, each said with its account; an event already made, only its own account's | C "the editor: every field…", C "accounts…" | works (new) |
| Event colour, Show as, Visibility | saved | C "the editor: every field…" | works |
| Add guests (autocomplete, arrows, Enter, comma), Remove guest | the guest list; an address checked | C "the editor: every field…" | works |
| Guest permissions | modify, invite, see guests | C "the editor: every field…" | works |
| Tabs: Event details / Find a time | the two tabs | C "the editor: every field…" | works |
| Find a time: ‹ › day, a suggested time, a time clicked | the time set | C "the editor: every field…" | works |
| Find a time with AI, Ask | asked of the Calendar agent; the editor closes, the tray shows it working | C "the editor: every field…" | works |

## The tray, the brief and the toasts

| Control | What it does | Checked by | Result |
|---|---|---|---|
| A suggestion's Accept / Edit / Discard | written as suggested, edited first (the editor holds each change: guests added and taken off, the description added to, reminders, colour, busy/free, visibility, guest permissions, calendar), or let go; the agent told | C "agents' suggestions…", C "a suggested guest change…"; Python (told, and every field accepted) | works |
| A reply to "Tell the agent…" | the agent's question or answer (calendar_note, kind reply) as a card, with Dismiss | Python `test_its_answers…` | works (new) |
| A suggestion's title | shows it in the grid, with its popover | C "agents' suggestions…" | works |
| Found times: a time, Pick, Discard all | one shown, picked in the editor, or all let go | C "agents' suggestions…" | **fixed**: the card lost what had been asked once the agent answered |
| Working: Cancel | the ask let go | C "the side column…" | works |
| No answer yet: Ask again / Dismiss | asked again, or let go | C "asks with no answer yet…" | **fixed**: an unanswered ask stayed "working" until something else reloaded the panel |
| The agent's reply: Dismiss | let go | C "the Calendar agent's answers…" | works |
| The brief: its title, its caret | folds or unfolds it | C "the brief…" | works |
| Brief me / Again | the day's brief asked of the Calendar agent | C "the brief…", C "notes the Calendar agent wrote…" | works |
| Toast: Undo, Dismiss | undoes, or closes the toast | C "the week's grid…" | works |

## The command palette (⌘K)

| Control | What it does | Checked by | Result |
|---|---|---|---|
| The box, arrows, Enter, a click, a click outside, Esc | filters, picks, closes | C "the command palette…" | works |
| Each of its 19 commands: Today, Next/Previous period, the five views, Create event, Quick add, Edit, Delete, Search, Find a time, Brief me on today, Show or hide the calendars, Sync now, Add an account, Settings | what each says | C "the command palette…" | **fixed**: Brief me might click nothing; Sync now gave no feedback (it says "Synced", or which account couldn't) |

## Settings

| Control | What it does | Checked by | Result |
|---|---|---|---|
| Close × / Esc | closes | C "settings…" | works |
| Accounts: an account's name | saved; shown in the column | C "accounts…" | works (new) |
| Accounts: an account's colour | saved | C "accounts…" | works (new) |
| Accounts: Sign in again | Google's consent page for that account (its address offered first) | G | works (new) |
| Accounts: Remove (asked: Cancel / Remove) | its calendars and cache deleted; its sign-in turned off only when Mail doesn't use it (the confirm says which) | C "accounts…", G, S | works (new) |
| Accounts: Connect <address> (an account Mail signed in without Calendar's access) | Google's consent page for it, its address offered first | S, Python (test_shared_signin) | new |
| Add account | Google's consent page with the client kept (sample: its next made-up account) | C "accounts…", G | works (new) |
| Cancel (waiting for Google) | the sign-in given up | G | works (new) |
| New events go to (account), Default calendar | where new events go | C "accounts…" | **fixed**: the editor took the change only after a reload |
| Calendars shown, by account | shows or hides a calendar | C "accounts…" | works |
| Week starts on, Time zone, Second time zone, Default length, Default notification, Tell agents about | saved, drawn | C "settings…", K "the command palette and the settings" | **fixed**: a choice made by keyboard lost the focus; two quick changes could leave the older one shown (a change's telling came after the next change's answer); another time zone hid the day's brief until a reload |
| Working hours, Brief time | saved | C "settings…" | works |
| Working days | saved | C "settings…" | works |
| AI switches (quick add, find a time, brief, agents' suggestions), Notifications on the computer | saved; what they turn off goes, and comes back | C "settings…" | **fixed**: the daily brief switched off and on again stayed hidden until a reload |

## Connecting to Google (G, S)

The setup screen is shared with Mail (`panel/google-setup.js`); what it shows depends on what is there.

| Control | What it does | Result |
|---|---|---|
| Set it up for me (no client found) | Calendar's agent asked to make the client in the Browser; its steps shown (S) | new |
| The steps (Browser ready … Save the client) | each marked done, going, your turn or failed, as the agent reports them (calendar_setup) (S) | new |
| "Your turn in the Browser: log in to Google." and the other turns; "Using <account> in the Browser." | said while the agent waits for the user (S) | new |
| Your Google addresses, Send (publishing refused) | sent to the agent as test users (Python; Mail's setup.spec.ts has the same screen in a browser) | new |
| Client ready (the downloaded client picked up, from the Browser's downloads or ~/Downloads) | then Sign in with Google; the user's Downloads file left as it was (S) | new |
| Cancel, Try again, Do it yourself, No Browser in this task | the agent stopped; started again; the progress put away (S; Cancel and Try again in Mail's setup.spec.ts) | new |
| Use it (a client found in the downloads) | kept as the shared client, Google's sign-in opened with it, the calendar connected; the Browser's copy deleted (S) | new |
| Connect <address> (an account Mail signed in without Calendar's access) | Google's consent page for it, asking for both apps' scopes; connected (S) | new |
| Use another client (folded): the setup steps' links | the Google Cloud console's pages, in a new tab (G) | works (moved under the fold) |
| The client's JSON (paste or drop a file), Sign in with this client | checked: a Web client is refused, said why; kept as the shared client (G) | works |
| Sign in with Google (the client kept) | Google's consent page; the panel connects by itself (G) | works |
| Open Google's sign-in page again, Start over | while waiting (G) | works |
| The banner: Sign in again (an account expired), Try again (offline, can't sync), Cancel (signing in) | each account's state, named when there are two (G) | works (new) |
| A notification "Calendar: sign in again" (a sign-in lapsed) | opens the settings; the banner has Sign in again | Python (the notification); its opening: not in a browser test |

## Minimized

| Control | What it does | Checked by | Result |
|---|---|---|---|
| Join | the next event's call, from 15 minutes before | not clicked: the platform gives no Minimize to a panel alone in its tab (and refuses `setMode("compact")` there), and the test home has no way to put Calendar above another pane. Its link is the same `video.url` the popover's Join uses | not checked in a browser |

## The AI buttons with a real agent

The AI buttons were tried once each on a scratch platform of my own (`galaxia start` on a fresh home, its context
model `claude-code/sonnet`). The app's own "Calendar" agent ran for real (not held), on the sample's two accounts.

| Button | What came back | Time |
|---|---|---|
| Quick add ("dinner with the Okafor family some evening next week, at our place") | a proposal in the tray: "Dinner with the Okafor family", Fri 6:30 – 9pm, with its reason. Accepted: the event was made, and the agent was told "accepted … created" | 23 s |
| Find a time with AI ("45 min with Maya Chen next week, a morning") | two slots under "Times for …", with why. One discarded from its popover (the agent was told "declined"), one picked, retitled in the editor and saved (told "changed … and saved it") | 77 s |
| Brief me | the brief at the top of the day, naming the clash across accounts ("the senior designer interview (Work) vs School pickup with Jo") | about 20 s |
| Prepare (since removed) | the prep note on Design review: purpose, who's coming, open questions | 20 s |

"Tell the agent…" was tried the same way (a fresh scratch home, the sample, a real Calendar agent), each answer
accepted in the panel and read back from the backend:

| Told | About | What came back | Time |
|---|---|---|---|
| "move this to tomorrow same time" | Design review (popover) | a change to the same hour the next day, with why: who is free then | 37 s (the agent started) |
| "add Maya to this" | Lunch with Leo | `add_guests`: "+ Maya Chen" on the card, and what Google emails; accepted: Maya added, Leo's "yes" kept | 13 s |
| "add the agenda: 1. … 2. … 3. …" | Budget check-in | `add_to_description`, the three items as a list; accepted: the description became the agenda | 7 s |
| "make this a 30 minute reminder" | Customer call: Northwind | `reminders: [30]`, in place of the calendar's 10-minute default; accepted | 11 s |
| "block this for focus, and make it private" | an empty slot (dragged) | a new private "Focus" event on that slot, noting the standup inside it | 17 s |

The agent also said what it proposed in its conversation each time. Nothing was left waiting afterwards.

Afterwards no ask was left waiting, nothing showed as working, and no proposal was left. The daily brief was also
asked on its own when the backend started, after the brief time, and was answered.

## Removed or not working

Nothing was removed: every control has a backend behind it. The one control not clicked in a browser is the
minimized form's Join (above).
