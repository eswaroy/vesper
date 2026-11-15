"use strict";
// vesper ui: an answer's three levels and its evidence panel (2026-11-15, the page plan's
// section 8 and its mockups: "Vesper compact" and the workbench's inspector).
//
// Every answer with a trace is a card with three levels as a segmented switch. Outcome is the
// result as it always was. Evidence is what the outcome itself holds (api/present.evidence):
// what was read, what the model was given, what was checked and what was not, the passages the
// answer rests on, the checks the verifier ran, the goal verdict; it is left out when the
// outcome holds none of it, never filled with words of its own. Receipt is
// `vesper trace ID --receipt`, word for word. A citation chip or a passage opens the evidence
// panel beside the answer (full screen on a phone): the passage read again in full
// (GET /api/evidence), its version, what stands either side of it; a file changed after the
// answer is said to have changed, never shown as the old proof. Nothing here asks a model or
// changes anything. Loaded after views.js (receipt) and before menu.js.

const CHECK_WORDS = { passed: "passed", failed: "failed", broken: "could not run", skipped: "not reached" };
const GOAL_WORDS = {
  completed: "Every part of the request is met, on evidence read at the end.",
  partial: "Partly done: some of what was asked is met, the rest is not.",
  unverifiable: "It may be done, but nothing establishes it now.",
  contradicted: "The evidence shows part of the request is not met.",
  handed_over: "Stopped for you to take a step.",
  not_done: "Nothing asked for is evidenced as done.",
};
const INSPECTOR = { trace: null, number: 0, of: 0, opener: null };

// The card's levels, on every answer that has a trace; Evidence only where the outcome holds it.
function turnLevels(turn, view) {
  if (!view.trace || turn.levels) return;
  const rid = turn.node.dataset.rid;
  const card = turn.card;
  // The outcome is everything the answer showed: the streamed text, a sandbox's console, a
  // composite's steps and the result itself, moved as they are into one panel.
  const outcome = el("div", "level-panel outcome");
  card.insertBefore(outcome, turn.cardHead.nextSibling); // under the levels and the state
  for (const part of [turn.answer, turn.console, turn.stepList, turn.result]) if (part) outcome.append(part);
  const levels = [["outcome", "Outcome", outcome]];
  if (hasEvidence(view.evidence)) levels.push(["evidence", "Evidence", evidencePanel(view)]);
  levels.push(["receipt", "Receipt", receiptPanel(view.trace)]);
  const nav = el("div", "levels");
  nav.setAttribute("role", "tablist");
  nav.setAttribute("aria-label", "How much to show");
  const tabs = levels.map(([name, title, panel], i) => {
    panel.id = `${name}-${rid}`;
    panel.setAttribute("role", "tabpanel");
    panel.hidden = i > 0;
    const tab = el("button", "level", title);
    tab.type = "button";
    tab.id = `tab-${name}-${rid}`;
    panel.setAttribute("aria-labelledby", tab.id);
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", panel.id);
    tab.setAttribute("aria-selected", String(i === 0));
    tab.tabIndex = i === 0 ? 0 : -1;
    tab.addEventListener("click", () => pickLevel(tabs, levels, i));
    tab.addEventListener("keydown", (event) => { // the tabs pattern: arrows move between levels
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const next = (i + step + tabs.length) % tabs.length;
      pickLevel(tabs, levels, next);
      tabs[next].focus();
    });
    return tab;
  });
  nav.append(...tabs);
  turn.cardHead.prepend(nav);
  const doc = view.evidence && view.evidence.document;
  if (view.evidence && view.evidence.rows && view.evidence.sources) outcome.append(checkedLine(view.evidence, doc));
  if (doc) outcome.append(answerActions(doc));
  for (const [, , panel] of levels.slice(1)) card.insertBefore(panel, turn.meta);
  turn.levels = { tabs, levels };
}

// The compact board's line under a cited answer: what was checked of it and what was not, in
// words (its Evidence holds the same, row by row).
function checkedLine(ev, doc) {
  const n = ev.sources.length;
  const where = doc ? doc.name : "your files";
  return el("p", "checked-line", `${n === 1 ? "The answer cites one passage" : `The answer cites ${n} passages`} of ${where}. `
    + "Their names and numbers were checked against those passages; whether each passage means exactly what the sentence says was not checked.");
}

// A file answer's own next steps (the compact mockup): a follow-up is typed in the box, about
// the same file; the file goes into the library only by the request that adds it, asked about as
// any other. A file handed to this page is kept in vesper's own folder, which the library never
// reads, so the page says that instead of offering it.
function answerActions(doc) {
  const row = el("div", "buttons answer-actions");
  const follow = button("Ask a follow-up", "secondary", () => {
    const box = $("words");
    box.placeholder = `Ask more about ${doc.name}…`;
    // file.ask's own form ("what does <file> say about ..."), the file by its full path, so the
    // follow-up reaches the same file whether it was on the disk or handed to this page
    if (!box.value) { box.value = `what does ${doc.path} say about `; autosize(); }
    box.focus();
  });
  row.append(follow);
  if (doc.uploaded) {
    row.append(el("span", "sub", `To keep ${doc.name} in your library, add the copy on your disk: files handed to this page stay in vesper's own folder, which the library never reads.`));
  } else {
    row.append(button(`Add ${doc.name} to Library`, "secondary", () => reuseWords(`include ${doc.path} in my library`),
      "Puts the request in the box: sending it adds the file, asked about first"));
  }
  return row;
}

function pickLevel(tabs, levels, chosen) {
  tabs.forEach((tab, i) => {
    tab.setAttribute("aria-selected", String(i === chosen));
    tab.tabIndex = i === chosen ? 0 : -1;
    levels[i][2].hidden = i !== chosen;
  });
  const opened = levels[chosen][2];
  if (opened.load) { const load = opened.load; opened.load = null; load(); }
}

function hasEvidence(ev) {
  return Boolean(ev && (ev.goal || (ev.rows && ev.rows.length) || (ev.checks && ev.checks.length)
    || (ev.sources && ev.sources.length)));
}

function evidencePanel(view) {
  const ev = view.evidence;
  const panel = el("section", "level-panel evidence");
  if (ev.rows && ev.rows.length) { // read, given to the model, checked, not checked
    const grid = el("dl", "facts");
    for (const [label, text] of ev.rows) add(grid, el("dt", null, label), el("dd", null, text));
    panel.append(grid);
  }
  if (ev.sources && ev.sources.length) {
    const items = el("div", "passage-cards");
    for (const line of ev.sources) {
      // The number the answer cites ("[3] ..."), never the line's place: an excerpt given but
      // not cited is not listed, so the two can differ.
      const cited = /^\[(\d+)\]\s*(.*)$/s.exec(line);
      const card = el(ev.passages && cited ? "button" : "div", "passage-card");
      if (card.tagName === "BUTTON") {
        card.type = "button";
        card.title = "Read the passage in full";
        card.addEventListener("click", () => openInspector(view.trace, Number(cited[1]), card));
      }
      const rest = cited ? cited[2] : line; // "where: the quote", or a citation alone
      const cut = rest.indexOf(": ");
      const where = cited ? (cut >= 0 ? rest.slice(0, cut) : rest) : "";
      const quote = cut >= 0 ? rest.slice(cut + 2) : (cited ? "" : line);
      add(card, el("span", "passage-where", cited ? `${cited[1]}. ${where}` : ""), el("span", "passage-quote", quote));
      items.append(card);
    }
    add(panel, el("h3", null, "What it rests on"), items,
      el("p", "note", "A citation says where a sentence came from; it is not a check that the whole answer is right."));
  }
  if (ev.checks && ev.checks.length) {
    add(panel, el("h3", null, `Checks run (${ev.checks.length})`), list(ev.checks, (c) => [
      el("span", `check check-${c.outcome}`, CHECK_WORDS[c.outcome] || c.outcome),
      el("code", null, c.name),
      c.reason ? el("span", "sub", c.reason) : null,
    ]));
  }
  if (ev.goal) {
    add(panel, el("h3", null, "The request"),
      el("p", `goal goal-${ev.goal.status}`, GOAL_WORDS[ev.goal.status] || ev.goal.status),
      ev.goal.summary ? el("p", "sub", ev.goal.summary) : null);
  }
  return panel;
}

function receiptPanel(trace) {
  const panel = el("section", "level-panel receipt");
  panel.append(el("p", "sub", "Reading the receipt…"));
  panel.load = async () => { // read once, when first opened
    const reply = await get(`/api/receipt?trace=${encodeURIComponent(trace)}`);
    panel.replaceChildren(reply.ok ? el("pre", "text", reply.body.text) : el("p", "detail", reply.body.error || "not available"));
  };
  return panel;
}

// ------------------------------------------------------------------ the evidence panel
// Beside the answer on a wide screen, the whole screen on a phone; Escape or × returns to the
// answer and the focus goes back to what opened it.
async function openInspector(trace, number, opener) {
  const box = $("inspector");
  INSPECTOR.trace = trace;
  INSPECTOR.number = number;
  INSPECTOR.opener = opener || null;
  const body = box.querySelector(".inspector-body");
  box.querySelector("h2").textContent = `Source ${number}`;
  body.replaceChildren(el("p", "sub", "Reading the passage again…"));
  box.hidden = false;
  document.body.classList.add("inspecting");
  box.querySelector(".close").focus();
  const reply = await get(`/api/evidence?trace=${encodeURIComponent(trace)}&n=${number}`);
  if (INSPECTOR.trace !== trace || INSPECTOR.number !== number) return; // another was opened since
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "It could not be read again."));
  const found = reply.body;
  if (found.of) box.querySelector("h2").textContent = `Source ${number} of ${found.of}`;
  if (found.changed) return body.replaceChildren(el("p", "detail", found.said));
  // The boards' passage: the file and its page as the title, the section under it, the quote,
  // then which sentence it supports, what was checked, its version and what stands around it.
  const parts = String(found.where || "").split(" > ");
  const head = parts[0] && /^page \d+/.test(parts[0]) ? `${found.document}, ${parts.shift()}` : found.document;
  const facts = el("dl", "facts");
  const supports = supportedSentence(trace, number);
  if (supports) add(facts, el("dt", null, "Supports"), el("dd", null, `“${supports}”`));
  add(facts, el("dt", null, "Checked"), el("dd", null, "Cited, and its names and numbers are in the passage; meaning not checked"));
  if (found.version) add(facts, el("dt", null, "Version"), el("dd", null, found.version));
  if (found.around) add(facts, el("dt", null, "Around it"), el("dd", null, found.around));
  body.replaceChildren(...[
    el("p", "source-count", `Source ${number}${found.of ? ` of ${found.of}` : ""}`),
    el("h3", "source-title", head),
    parts.length ? el("p", "sub", parts.join(", ")) : null,
    el("blockquote", "passage-text", found.text),
    facts,
    found.of > 1 ? inspectorSteps(trace, number, found.of) : null,
  ].filter(Boolean)); // replaceChildren would print a null as the word "null"
}

// The answer's sentence that cites passage ``number`` (the text the page was sent, its marks
// removed); "" when no sentence names it.
function supportedSentence(trace, number) {
  const said = state.answerText && state.answerText[trace];
  if (!said) return "";
  const mark = `[${number}]`;
  const found = said.split(/(?<=[.!?])\s+/).find((s) => s.includes(mark));
  return found ? found.replace(/\s*\[\d{1,3}\]/g, "").trim() : "";
}

function inspectorSteps(trace, number, of) {
  const row = el("div", "inspector-steps");
  const back = button("Previous source", "secondary", () => openInspector(trace, number - 1, INSPECTOR.opener));
  const next = button("Next source", "secondary", () => openInspector(trace, number + 1, INSPECTOR.opener));
  back.disabled = number <= 1;
  next.disabled = number >= of;
  add(row, back, next);
  return row;
}

function closeInspector() {
  const box = $("inspector");
  if (box.hidden) return false;
  box.hidden = true;
  document.body.classList.remove("inspecting");
  INSPECTOR.trace = null;
  if (INSPECTOR.opener && INSPECTOR.opener.isConnected) INSPECTOR.opener.focus();
  return true;
}

function wireInspector() {
  $("inspector").querySelector(".close").addEventListener("click", closeInspector);
  $("inspector").querySelector(".back-to-answer").addEventListener("click", closeInspector);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !state.showing && closeInspector()) event.preventDefault();
  });
}
