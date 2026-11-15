"use strict";
// vesper ui: History (2026-11-15, documents/ui-next-level-plan.md section 9, slice UI3).
//
// The owner's past requests, a page at a time, newest first, searched by their words
// (GET /api/history, api/history.py: read-only, live requests only). Viewing one runs nothing:
// it shows when and where it was asked, how it ended, what ran, and opens its receipt or its
// explanation in place. The only way on is to put its words back in the box, where sending them
// is a new request through the gate like any other; no old approval is replayed. A request
// forgotten or purged since is simply gone, and opening one that went meanwhile says so.
// Loaded after views.js (VIEWS names showHistory) and before menu.js.

const HISTORY = { words: "", next: "", day: "", seq: 0 };
const ENDED = { // how a request ended, in the page's words (the trace's outcome column)
  executed: "done", answered: "answered", failed: "failed", blocked: "blocked: not sent",
  declined: "you said no", needs_input: "asked you something", ambiguous: "asked you to pick",
  no_capability: "on the wish list", unavailable: "not available then", dry_run: "dry run",
  cancelled: "stopped", undone: "undone", partly_undone: "partly undone", nothing_to_do: "nothing to do",
  queued: "queued",
};

async function showHistory() {
  const body = drawer("History");
  const form = el("form", "history-search");
  form.setAttribute("role", "search");
  const box = el("input");
  box.type = "search";
  box.maxLength = 100;
  box.placeholder = "Search your requests by their words";
  box.setAttribute("aria-label", "Search your requests by their words");
  box.value = HISTORY.words;
  const go = button("Search", "secondary", null);
  go.type = "submit";
  add(form, box, go);
  form.addEventListener("submit", (event) => { event.preventDefault(); loadHistory(body, box.value, true); });
  add(body, form, el("p", "note", "Read-only: opening a request runs nothing. Its words can go back in the box, where sending them is a new request, asked about as any other."));
  body.append(el("div", "history-list"));
  await loadHistory(body, HISTORY.words, true);
}

async function loadHistory(body, words, fresh) {
  const shelf = body.querySelector(".history-list");
  if (fresh) { HISTORY.words = words.trim(); HISTORY.next = ""; HISTORY.day = ""; shelf.replaceChildren(); }
  const seq = ++HISTORY.seq; // a later search wins over an earlier one still on its way
  body.querySelector(".history-more")?.remove();
  const query = new URLSearchParams();
  if (HISTORY.words) query.set("q", HISTORY.words);
  if (HISTORY.next) query.set("before", HISTORY.next);
  const reply = await get(`/api/history?${query}`);
  if (seq !== HISTORY.seq || !body.isConnected) return;
  if (!reply.ok) return shelf.append(el("p", "detail", reply.body.error || "History could not be read."));
  const { items, next } = reply.body;
  if (!items.length && !shelf.childElementCount) {
    shelf.append(el("p", "sub", HISTORY.words ? `Nothing you asked holds “${HISTORY.words}”.` : "Nothing asked yet."));
  }
  for (const item of items) {
    const day = dayOf(item.at);
    if (day !== HISTORY.day) { HISTORY.day = day; shelf.append(el("h3", "history-day", day)); }
    shelf.append(historyRow(item));
  }
  HISTORY.next = next;
  if (next) {
    const more = button("Older requests", "secondary history-more", () => loadHistory(body, HISTORY.words, false));
    body.append(more);
  }
}

function historyRow(item) {
  const row = el("details", `history-row outcome-${item.outcome || "none"}`);
  const head = el("summary");
  add(head, el("span", "history-when", clockOf(item.at)),
    el("span", item.private ? "history-words private" : "history-words", item.words || "(no words)"),
    el("span", "history-ended", ENDED[item.outcome] || item.outcome || "not finished"));
  row.append(head);
  row.addEventListener("toggle", () => { if (row.open && !row.dataset.filled) { row.dataset.filled = "1"; fillRow(row, item); } }, { once: false });
  return row;
}

function fillRow(row, item) {
  const facts = el("dl", "plain");
  const ran = item.ran || item.matched || (item.route === "model" ? "a model's answer" : "");
  add(facts, el("dt", null, "asked"), el("dd", null, `${new Date(item.at * 1000).toLocaleString()} · ${item.where}`));
  if (ran) add(facts, el("dt", null, "ran"), el("dd", null, ran));
  add(facts, el("dt", null, "trace"), el("dd", null, item.short));
  const shown = el("div", "history-shown");
  const actions = el("div", "history-actions");
  add(actions,
    button("Receipt", "link", () => readInto(shown, `/api/receipt?trace=${item.trace}`)),
    button("Why", "link", () => readInto(shown, `/api/why?trace=${item.trace}`)),
    item.private ? null : button("Put these words in the box", "link", () => reuseWords(item.words)));
  add(row, facts, actions, shown); // the words are the summary's, wrapped whole once opened
}

async function readInto(shown, path) {
  shown.replaceChildren(el("p", "sub", "Reading…"));
  const reply = await get(path);
  if (!reply.ok) return shown.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  // Read from the store as it is now: a request forgotten or purged since is no longer there.
  shown.replaceChildren(reply.body.found === false
    ? el("p", "detail", "This request is no longer in the store: it was forgotten or purged.")
    : el("pre", "text", reply.body.text));
}

function reuseWords(words) {
  closeDrawer();
  $("words").value = words;
  autosize();
  $("words").focus();
  toast("Words put back", "nothing is sent until you send them");
}

function dayOf(seconds) {
  const when = new Date(seconds * 1000);
  const today = new Date();
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  if (when.toDateString() === today.toDateString()) return "Today";
  if (when.toDateString() === yesterday.toDateString()) return "Yesterday";
  return when.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long", year: "numeric" });
}

function clockOf(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
