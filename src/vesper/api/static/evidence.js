"use strict";
// vesper ui: an answer's three levels (2026-11-15, documents/ui-next-level-plan.md section 8).
//
// Outcome is the result as it always was. Evidence is what the outcome itself holds (api/present
// evidence): the checks the verifier ran and how each ended, the request's goal verdict, and the
// passages an answer rests on, each readable again in full (GET /api/evidence, which says when a
// file changed after the answer instead of showing its new text as the old proof). Receipt is
// `vesper trace ID --receipt`, word for word. Nothing here asks a model or changes anything.
// Loaded after views.js (receipt) and before menu.js.

const CHECK_WORDS = { passed: "passed", failed: "failed", broken: "could not run", skipped: "not reached" };
const GOAL_WORDS = {
  completed: "Every part of the request is met, on evidence read at the end.",
  partial: "Partly done: some of what was asked is met, the rest is not.",
  unverifiable: "It may be done, but nothing establishes it now.",
  contradicted: "The evidence shows part of the request is not met.",
  handed_over: "Stopped for you to take a step.",
  not_done: "Nothing asked for is evidenced as done.",
};

// Only a turn that holds evidence gets the three levels; every other turn keeps its one view and
// the receipt link beside it (views.js turnActions), so a short reply is not dressed in tabs.
function turnLevels(turn, view) {
  if (!view.trace || !hasEvidence(view.evidence) || turn.levels) return;
  const rid = turn.node.dataset.rid;
  // The outcome is everything the turn showed under its words: the streamed answer, a sandbox's
  // console, a composite's steps and the result itself, moved as they are into one panel.
  const outcome = el("div", "level-panel outcome");
  turn.node.insertBefore(outcome, turn.answer);
  for (const part of [turn.answer, turn.console, turn.stepList, turn.result]) if (part) outcome.append(part);
  const levels = [["outcome", "Outcome", outcome],
    ["evidence", "Evidence", evidencePanel(view)],
    ["receipt", "Receipt", receiptPanel(view.trace)]];
  const nav = el("div", "levels");
  nav.setAttribute("role", "tablist");
  nav.setAttribute("aria-label", "How much to show");
  const tabs = levels.map(([name, title, panel], i) => {
    panel.id = `${name}-${rid}`;
    panel.setAttribute("role", "tabpanel");
    panel.hidden = i > 0;
    const tab = el("button", "level", title);
    tab.type = "button";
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
  turn.node.insertBefore(nav, outcome);
  for (const [, , panel] of levels.slice(1)) turn.node.insertBefore(panel, turn.meta);
  turn.levels = { tabs, levels };
}

function hasEvidence(ev) {
  return Boolean(ev && (ev.goal || (ev.checks && ev.checks.length) || (ev.sources && ev.sources.length)));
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

function evidencePanel(view) {
  const ev = view.evidence;
  const panel = el("section", "level-panel evidence");
  if (ev.goal) {
    add(panel, el("h3", null, "The request"),
      el("p", `goal goal-${ev.goal.status}`, GOAL_WORDS[ev.goal.status] || ev.goal.status),
      ev.goal.summary ? el("p", "sub", ev.goal.summary) : null);
  }
  if (ev.checks && ev.checks.length) {
    add(panel, el("h3", null, `Checked (${ev.checks.length})`), list(ev.checks, (c) => [
      el("span", `check check-${c.outcome}`, CHECK_WORDS[c.outcome] || c.outcome),
      el("code", null, c.name),
      c.reason ? el("span", "sub", c.reason) : null,
    ]));
  }
  if (ev.sources && ev.sources.length) {
    add(panel, el("h3", null, "What it rests on"));
    const items = el("ul", "passages");
    for (const line of ev.sources) {
      const item = add(el("li"), el("span", "source", line));
      // The number the answer cites ("[3] ..."), never the line's place: an excerpt given but
      // not cited is not listed, so the two can differ.
      const cited = /^\[(\d+)\]/.exec(line);
      if (ev.passages && cited) {
        const open = button("Read the passage", "link", () => readPassage(view.trace, Number(cited[1]), item, open));
        item.append(open);
      }
      items.append(item);
    }
    panel.append(items);
    add(panel, el("p", "note", "A citation says where a sentence came from; it is not a check that the whole answer is right."));
  }
  return panel;
}

async function readPassage(trace, number, item, opener) {
  const shown = item.querySelector(".passage");
  if (shown) { shown.remove(); opener.textContent = "Read the passage"; return; }
  opener.disabled = true;
  const reply = await get(`/api/evidence?trace=${encodeURIComponent(trace)}&n=${number}`);
  opener.disabled = false;
  const box = el("div", "passage");
  if (!reply.ok) box.append(el("p", "detail", reply.body.error || "It could not be read again."));
  else if (reply.body.changed) box.append(el("p", "detail", reply.body.said));
  else {
    const quote = el("blockquote", null, reply.body.text);
    add(box, el("p", "sub", `${reply.body.document}, ${reply.body.where}`), quote);
  }
  item.append(box);
  opener.textContent = "Hide the passage";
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
