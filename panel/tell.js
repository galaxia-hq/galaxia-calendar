// The "Tell agent" box: one line that grows as you type, under an event's details, an agent's suggestion, or an empty
// slot's quick "Save" bubble. Enter sends the user's words, as they are, to Calendar's own agent with what was selected
// (the backend's POST tell); Shift+Enter makes a new line; Esc closes what it sits in. Keys typed in it never reach
// Calendar's own keys (main.js: they act only outside text fields).
import { G, S, el, failed, mark, post } from "./state.js";

const MOST = 2000;          // characters (the backend's TELL_CHARS)
const TALL = 132;           // px it grows to, then scrolls

/** The box for `about` -- {event, account} | {proposal} | {slot: {start, end, all_day, cal}} -- or null when Calendar
 * has no agent to tell. */
export function tellBox(about) {
  if (S.agent && S.agent.none) return null;
  const input = el("textarea", { class: "tell-in", rows: "1", placeholder: "Tell the agent…", "aria-label": "Tell the agent",
    maxlength: String(MOST) });
  const said = el("div", { class: "tell-said", role: "status" });
  const box = el("div", { class: "tell" }, el("label", { class: "tell-row" }, mark(16), input), said);
  const grow = () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, TALL)}px`;
    input.classList.toggle("tall", input.scrollHeight > TALL);
  };
  input.addEventListener("input", () => {
    grow();
    if (said.dataset.sent) { said.replaceChildren(); delete said.dataset.sent; }
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.altKey && !e.isComposing) { e.preventDefault(); send(); }
  });
  let busy = false;
  async function send() {
    const text = input.value.trim();
    if (!text || busy) return;
    busy = true;
    input.setAttribute("aria-busy", "true");
    said.replaceChildren(el("span", { class: "spin", "aria-hidden": "true" }), "Sending…");
    try {
      const r = await post("tell", { text, ...about });
      input.value = "";
      grow();
      said.dataset.sent = "1";
      const ch = (r && r.channel) || "";
      said.replaceChildren(...[el("span", {}, "Sent to the agent"),
        ch ? el("button", { type: "button", class: "link-btn", onclick: () => openAgent(ch) }, "Open the conversation") : null].filter(Boolean));
    } catch (err) {
      said.replaceChildren();
      failed(err, "Couldn't tell the agent");
    } finally {
      busy = false;
      input.removeAttribute("aria-busy");
    }
  }
  return box;
}

/** Its agent's conversation shown, as a click on a link to it in Chat shows it. */
function openAgent(channel) {
  Promise.resolve(G.galaxia.ui.link(`ag://actors/${channel}`)).catch((err) => failed(err, "Couldn't open the conversation"));
}

/** A box drawn again (the popover redrawn under it): the one shown kept, with its words, and the focus and caret in it
 * if it had them -> `restore()`, to call once the new box is in the page. */
export function keepTell(old) {
  const input = old && old.querySelector("textarea");
  if (!input || document.activeElement !== input) return () => false;
  const [a, b] = [input.selectionStart, input.selectionEnd];
  return () => { input.focus({ preventScroll: true }); input.setSelectionRange(a, b); return true; };
}
