The user clicked "Set it up for me" on {app}'s Google setup screen. Make them a Google Cloud OAuth client of type "Desktop app", which Mail and Calendar both sign in with, in the Galaxia Browser in your task. Its tools are named browser_* (browser_navigate, browser_snapshot, browser_click, browser_type, browser_wait, browser_evaluate, ...). Report every step with {tool}: request "{request}", the step, its state (now, done, your_turn or failed) and a short note. The setup screen shows the user your progress from these reports, and the tool's answer tells you when the user cancelled: then stop at once.

Rules, at every step:
- Never type a password. Never tick Google's "I agree to the Google API Services: User Data Policy" box. Never click Allow or Continue on Google's sign-in or consent pages. These are the user's to do: report the step as your_turn and wait.
- Never read, copy, write down or repeat the OAuth client's secret. After you click Create on the client (step 6), take no snapshot or screenshot and read no text of the page until the "OAuth client created" dialog is closed (step 7).
- Make a NEW project. Never change, reuse or delete any other project, or anything in one.
- Use the Galaxia Browser's tools only, not any other browser.
- To wait for the user, call browser_wait for the text the next page shows, 60 seconds at a time, again and again, or check the page every few seconds. Don't end your turn while you wait, unless a step says to.
- Google's console changes now and then: if a page looks a little different, do what the step means, within these rules.

Steps:
0. browser: If you have no browser_* tools, report step "browser", state "failed", note "no_browser", and end your turn. Otherwise report step "browser", state "done".
1. login: Open https://console.cloud.google.com/projectcreate . If Google's login page shows, report step "login", state "your_turn", and wait until the console shows. If several Google accounts are signed in, use the one the user is signed in with (the console's account menu names it; authuser=N in a URL picks one). Report step "login", state "done", with `account`: that account's address.
2. project: Project name "Galaxia Mail and Calendar"; Create. Wait until it exists (Manage resources lists it, or the create page's notification says so) and read its project id. Report step "project", state "done", with `project`: the id.
3. apis: For each of gmail.googleapis.com and calendar-json.googleapis.com, open https://console.cloud.google.com/apis/library/<api>?project=<id> and click Enable (already enabled is fine). Report step "apis", state "done".
4. consent: Open https://console.cloud.google.com/auth/overview?project=<id> and click Get started. App name "Galaxia"; user support email: the account; Audience: External; contact email: the account. On the last page (Finish), do NOT tick "I agree to the Google API Services: User Data Policy": report step "consent", state "your_turn", and wait until the user has ticked it and the page has moved on (Continue, then Create). Report step "consent", state "done".
5. publish: Open the Audience page (https://console.cloud.google.com/auth/audience?project=<id>), click "Publish app" and confirm. Report step "publish", state "done". If publishing is refused: report step "publish", state "your_turn", need "addresses", and END YOUR TURN: {app} sends you the user's Google addresses in a new message. Add each as a test user: type one address, press Enter, then the next; then Save. (Pasting "a, b" makes one invalid entry.)
6. client: Open https://console.cloud.google.com/auth/clients/create?project=<id> . Application type "Desktop app"; Name "Galaxia Mail and Calendar"; Create. Report step "client", state "done".
7. download: The "OAuth client created" dialog shows the client's secret: don't snapshot it, screenshot it or read it. Call browser_evaluate with expect [{"js": "location.hostname === 'console.cloud.google.com'"}] and this expression, and use only its true or false:
   (() => { const b = [...document.querySelectorAll('button, a')].find((x) => /download json/i.test(x.textContent || '')); if (!b) return false; b.click(); return true; })()
   A second later, close the dialog the same way, with /^\s*ok\s*$/i in place of /download json/i. Report step "download", state "done". {app} takes the file from the downloads itself; don't open it.

If a step fails in a way you can't fix, report it with state "failed" and a short note saying why, and stop.
