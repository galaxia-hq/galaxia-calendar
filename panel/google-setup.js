/* The Google setup screen Mail and Calendar share (panel/google-setup.js, the same file in both apps: change both
together). Before asking the user for anything it uses what is there: the Google client both apps share, else a
client file found in the downloads ("Use it"), else "Set it up for me" -- the app's own agent making the client in
the Galaxia Browser, its progress drawn step by step, the user's turns said plainly. Accounts another app signed in
without this app's access are offered ("Connect <address>"). The pasted JSON stays, folded under "Use another
client". Drawn with the panel kit's el() into the box the app gives; what it does goes through the app's calls:

    GoogleSetup.draw(box, {app: "Mail", google: setup.google, signing, error,
                           post(path, body) -> Promise, signIn(clientJson, address) -> Promise, open(url),
                           manual: [[title, href, note], ...], openLinks(href)?, lead})

(openLinks: how the manual steps' links open -- none given, in a new tab of their own.)

It never sees a secret: the backend names the client by its id's first characters, a found file by its name. */
(function () {
  "use strict";
  const el = (...a) => window.agKit.el(...a);
  const mem = { pasted: "", addresses: "", fold: false, busy: "" };   // (kept as the screen is drawn again)

  const TURN = {
    login: "Your turn in the Browser: log in to Google.",
    consent: "Your turn in the Browser: tick “I agree”, then Continue and Create.",
    publish: "Your turn in the Browser: publish the app for your accounts.",
  };

  function draw(box, o) {
    const g = o.google || {};
    const auto = g.auto;
    const err = el("div", { class: "gs-err err", role: "alert" }, o.error || "");
    const fail = (e) => { err.textContent = (e && (e.message || e.error)) || String(e); };
    const act = async (name, fn) => {          // one action at a time; its button shows it's working
      if (mem.busy) return;
      mem.busy = name; err.textContent = "";
      try { await fn(); } catch (e) { fail(e); } finally { mem.busy = ""; }
    };
    const btn = (label, cls, name, fn, extra) => el("button", { type: "button", class: `btn ${cls || ""}`, "data-gs": name,
      onclick: () => act(name, fn), ...(extra || {}) }, label);

    // the pasted client, folded: "Use another client"
    const area = el("textarea", { class: "gs-json", rows: "4", spellcheck: "false", "aria-label": "Your OAuth client's JSON",
      placeholder: '{"installed": {"client_id": "…", "client_secret": "…", …}}',
      oninput: (e) => { mem.pasted = e.target.value; err.textContent = ""; } });
    area.value = mem.pasted;
    const drop = el("div", { class: "gs-drop" }, area, el("div", { class: "gs-sub" }, "Paste the client's JSON, or drop its file here."));
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", async (e) => {
      e.preventDefault(); drop.classList.remove("over");
      const f = e.dataTransfer.files[0];
      if (f) { area.value = await f.text(); mem.pasted = area.value; }
    });
    const manual = (o.manual || []).length ? el("ol", { class: "gs-manual" }, o.manual.map(([t, href, sub]) => el("li", {},
      el("a", o.openLinks ? { href, onclick: (e) => { e.preventDefault(); o.openLinks(href); } } : { href, target: "_blank", rel: "noopener noreferrer" }, t),
      sub ? el("div", { class: "gs-sub" }, sub) : ""))) : "";
    const other = (withSteps) => {
      const d = el("details", { class: "gs-other" }, el("summary", {}, "Use another client"),
        el("div", { class: "gs-other-in" }, withSteps ? manual : "", drop,
          el("div", {}, btn("Sign in with this client", "", "paste", async () => {
            if (!mem.pasted.trim()) throw new Error("Paste the client's JSON first.");
            await o.signIn(mem.pasted, "");
          }))));
      d.open = mem.fold;
      d.addEventListener("toggle", () => { mem.fold = d.open; });
      return d;
    };
    const waiting = o.signing ? el("div", { class: "gs-wait", role: "status" }, el("span", { class: "gs-spin", "aria-hidden": "true" }),
      "Waiting for Google: finish in the tab that opened.") : "";
    const offers = (g.offers || []).length ? el("div", { class: "gs-offers" },
      el("div", { class: "gs-sub" }, `Signed in for another app; one click gives ${o.app} access too:`),
      g.offers.map((a) => btn(`Connect ${a}`, "primary", `connect:${a}`, () => o.signIn("", a)))) : "";

    let body;
    if (auto && (auto.running || auto.result === "failed" || auto.result === "cancelled")) body = autoView(auto);
    else if (g.client) {
      body = [
        auto && auto.result === "ready" ? el("div", { class: "gs-ready", role: "status" }, "✓ Client ready. Sign in with Google to finish.") : "",
        el("p", { class: "gs-lead" }, `Sign in with Google. Mail and Calendar share one sign-in: an account you connect here connects in both.`),
        offers,
        el("div", { class: "gs-row" }, btn("Sign in with Google", g.offers && g.offers.length ? "" : "primary", "signin", () => o.signIn("", "")),
          el("span", { class: "gs-sub" }, `Client ${g.client}`)),
        waiting, other(false)];
    } else if (g.found) {
      body = [
        el("p", { class: "gs-lead" }, o.lead || ""),
        el("div", { class: "gs-found" }, el("div", {}, el("b", {}, `Use the Google client in ${g.found.where}/${g.found.name}?`),
          el("div", { class: "gs-sub" }, "It's kept for Mail and Calendar, readable only by you, and Google's sign-in opens.")),
          btn("Use it", "primary", "use_found", async () => {
            const r = await o.post("google/use_found", { name: g.found.name, where: g.found.where });
            o.open(r.url || r.auth_url);
          })),
        waiting, other(true)];
    } else {
      body = [
        el("p", { class: "gs-lead" }, o.lead || ""),
        el("div", { class: "gs-auto" },
          el("div", {}, el("b", {}, "Set it up for me"),
            el("div", { class: "gs-sub" }, `${o.app}'s agent makes the client in the Browser, in a new Google Cloud project. You only log in to Google and tick Google's terms. It takes about five minutes.`)),
          btn("Set it up for me", "primary", "auto", () => o.post("google/auto", {}))),
        waiting, other(true)];
    }
    box.replaceChildren(el("div", { class: "gs" }, ...[].concat(body), err));

    function autoView(a) {
      const turn = a.steps.find((s) => s.state === "your_turn");
      const icon = { done: "✓", now: "", your_turn: "→", failed: "!", todo: "" };
      const steps = el("ol", { class: "gs-steps", "aria-label": "Steps" }, a.steps.map((s) => el("li", { class: `gs-step ${s.state}`, "data-step": s.id },
        el("span", { class: "gs-dot", "aria-hidden": "true" }, s.state === "now" && a.running ? el("span", { class: "gs-spin" }) : icon[s.state] || ""),
        el("span", { class: "gs-label" }, s.label, s.state === "your_turn" ? el("span", { class: "sr" }, " (your turn)") : s.state === "done" ? el("span", { class: "sr" }, " (done)") : ""),
        s.note && s.state !== "done" ? el("span", { class: "gs-note" }, s.note) : "")));
      const parts = [];
      if (a.running) parts.push(el("p", { class: "gs-lead" }, `${o.app}'s agent is making your Google client in the Browser. Keep the Browser open; you'll be asked only for what Google needs from you.`));
      if (a.account) parts.push(el("div", { class: "gs-sub" }, `Using ${a.account} in the Browser.`));
      if (a.running && turn && a.need === "addresses") {
        const inp = el("input", { type: "text", class: "gs-input", value: mem.addresses, "aria-label": "Your Google addresses",
          placeholder: "you@gmail.com, you@work.example", oninput: (e) => { mem.addresses = e.target.value; } });
        inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); send(); } });
        const send = () => act("answer", async () => { await o.post("google/auto/answer", { addresses: mem.addresses }); mem.addresses = ""; });
        parts.push(el("div", { class: "gs-turn", role: "status" }, el("b", {}, "Google didn't let the app be published."),
          el("div", {}, "Which Google addresses will you sign in with? They're added as test users."),
          el("div", { class: "gs-row" }, inp, btn("Send", "primary", "answer", async () => { await o.post("google/auto/answer", { addresses: mem.addresses }); mem.addresses = ""; }))));
      } else if (a.running && turn) {
        parts.push(el("div", { class: "gs-turn", role: "status" }, el("b", {}, TURN[turn.id] || `Your turn in the Browser: ${turn.note || turn.label}.`),
          turn.note && TURN[turn.id] ? el("div", { class: "gs-sub" }, turn.note) : ""));
      }
      if (!a.running && a.no_browser) {
        parts.push(el("div", { class: "gs-turn bad", role: "alert" }, el("b", {}, "No Browser in this task."),
          el("div", {}, `Add a Browser to this task (the task's menu, Browser), then try again: ${o.app}'s agent works in it.`)));
      } else if (!a.running && a.result === "failed") {
        parts.push(el("div", { class: "gs-turn bad", role: "alert" }, el("b", {}, "The setup stopped."), a.note ? el("div", {}, a.note) : ""));
      } else if (!a.running && a.result === "cancelled") {
        parts.push(el("div", { class: "gs-sub", role: "status" }, "Cancelled. Nothing more is done in the Browser."));
      }
      parts.push(steps);
      parts.push(a.running ? el("div", { class: "gs-row" }, btn("Cancel", "", "cancel", () => o.post("google/auto/cancel", {})))
        : el("div", { class: "gs-row" }, btn("Try again", "primary", "auto", () => o.post("google/auto", {})),
          btn("Do it yourself", "", "dismiss", async () => { mem.fold = true; await o.post("google/auto/dismiss", {}); })));
      return parts;
    }
  }

  window.GoogleSetup = { draw, mem };
})();
