"use strict";
// vesper ui: Memory and Library (2026-11-15, documents/ui-next-level-plan.md section 10, UI4).
//
// Memory: the facts kept (scope, expiry, where each came from, whether it ever leaves this
// machine) and the lines about you waiting for review (GET /api/memory). A waiting line is
// accepted, kept in your own wording, or rejected here on the laptop (POST /api/memory/review),
// exactly as `vesper memory review` does; nothing proposed is used until you say so. Forgetting a
// fact cannot be undone, so it is the typed command, shown to copy.
// Library: the sources you enrolled, their state, why one is held back, and what the library
// could not answer (GET /api/library). Adding is a request ("include <file> in my library"),
// asked about like any other; an upload alone adds nothing. Removing is typed.
// Loaded after views.js (VIEWS names these) and before menu.js.

const CATEGORY_WORDS = { preference: "a preference", interest: "an interest", location: "where you are",
  tool: "a tool you use", work: "your work" }; // core/profilewords.py's categories
const LICENCE_WORDS = { owner_copy: "your copy", personal: "your own writing", open: "openly licensed" }; // memory/knowledge/store.py

// The Memory board: lines about you, proposed only from words you typed; tabs To review,
// Accepted, Rejected; each line with the words it came from (and when they were typed), where it
// is used, how long it is kept, and, for a waiting line, the accepted line it would replace.
// Accept, Edit then accept, Reject (POST /api/memory/review, the laptop's only); a rejected line
// can be taken back. An accepted line is a fact: forgetting it cannot be undone, so it is typed.
const MEMORY = { tab: "waiting" };

async function showMemory(tab) {
  if (tab) MEMORY.tab = tab;
  const body = state.drawer === "Memory" ? $("drawer").querySelector(".drawer-body") : drawer("Memory");
  const reply = await get("/api/memory");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const m = reply.body;
  body.replaceChildren(el("p", "lead", "Lines about you, proposed only from words you typed. None is given to any model until you accept it, and seeing one here accepts nothing."));
  const tabs = el("div", "memory-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "Which lines");
  for (const [key, label] of [["waiting", "To review"], ["accepted", "Accepted"], ["rejected", "Rejected"]]) {
    const tabButton = button(`${label} (${m.counts[key] || 0})`, "memory-tab", () => showMemory(key));
    tabButton.setAttribute("role", "tab");
    tabButton.setAttribute("aria-selected", String(MEMORY.tab === key));
    tabs.append(tabButton);
  }
  body.append(tabs);
  if (MEMORY.tab === "waiting") {
    if (!m.review_here && m.counts.waiting) body.append(el("p", "note", "Lines are reviewed on the laptop's page, or with `vesper memory review`."));
    if (!m.waiting.length && m.review_here) body.append(el("p", "sub", "Nothing is waiting for your review. `vesper memory learn` proposes lines from your own words, after showing what it would read."));
    for (const line of m.waiting) body.append(lineCard(line, "waiting"));
  } else if (MEMORY.tab === "accepted") {
    if (!m.accepted.length) body.append(el("p", "sub", "Nothing is kept. Say “remember that …” to keep a fact or a preference."));
    for (const fact of m.accepted) body.append(lineCard(fact, "accepted"));
    if (m.accepted.length) {
      add(body, el("p", "note", "Forgetting a line takes all its versions and cannot be undone, so it is typed:"),
        add(el("div", "copyline"), el("code", null, "vesper memory forget N"), copyButton("vesper memory forget N")));
    }
  } else {
    if (!m.rejected.length) body.append(el("p", "sub", "Nothing has been rejected."));
    for (const line of m.rejected) body.append(lineCard(line, "rejected"));
  }
}

function typedWhen(at) {
  if (!at) return "";
  const when = new Date(at * 1000);
  return ` (typed ${when.toLocaleDateString([], { day: "numeric", month: "short" })}, ${when.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })})`;
}

function lineCard(line, kind) {
  const card = el("article", `line-card line-${kind}`);
  const text = line.statement || line.text;
  const said = { waiting: "Waiting for you", accepted: "Accepted: used from now on", rejected: "Rejected: never used" }[kind];
  add(card, add(el("div", "line-top"), el("p", line.withheld ? "line-text private" : "line-text", text),
    el("span", `line-state state-${kind}`, said)));
  const facts = el("dl", "facts line-facts");
  if (line.quote) add(facts, el("dt", null, "From your words"), el("dd", null, `“${line.quote}”${typedWhen(line.typed_at)}`));
  if (line.used_in) add(facts, el("dt", null, "Used in"), el("dd", null, line.used_in));
  if (line.kept) add(facts, el("dt", null, "Kept"), el("dd", null, line.kept));
  if (kind === "accepted") add(facts, el("dt", null, "Number"), el("dd", null, String(line.number)));
  card.append(facts);
  if (line.conflict) {
    const at = new Date(line.conflict.accepted_at * 1000).toLocaleDateString([], { day: "numeric", month: "short" });
    card.append(el("div", "line-conflict", `Differs from an accepted line: “${line.conflict.text}” (accepted ${at}). Accepting this replaces it; the old line stays in its history.`));
  }
  if (kind === "waiting") {
    const actions = el("div", "buttons line-actions");
    add(actions, button("Accept", "primary", () => decideLine(card, line, "accept")),
      button("Edit, then accept", "secondary", () => editLine(card, line)),
      button("Reject", "secondary", () => decideLine(card, line, "reject")));
    card.append(actions);
  } else if (kind === "rejected") {
    card.append(button("Take back this answer", "link line-undo", () => decideLine(card, line, "reopen")));
  }
  return card;
}

function editLine(card, line) {
  if (card.querySelector("textarea")) return;
  const words = el("textarea", "edit-words");
  words.value = line.statement;
  words.rows = 2;
  words.setAttribute("aria-label", "Your wording of this line");
  const save = button("Accept this wording", "primary", () => decideLine(card, line, "edit", words.value));
  card.insertBefore(add(el("div", "edit-box"), words, save), card.querySelector(".line-actions"));
  words.focus();
}

async function decideLine(card, line, decision, text) {
  for (const b of card.querySelectorAll("button")) b.disabled = true;
  const r = await call("/api/memory/review", { number: line.number, decision, text: text || "" });
  if (!r.ok) {
    for (const b of card.querySelectorAll("button")) b.disabled = false;
    return toast("Not decided", r.body.error);
  }
  toast("Memory", r.body.said);
  showMemory(); // the counts and the tabs, read again
}

async function showLibrary() {
  const body = drawer("Library");
  const reply = await get("/api/library");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { sources, counts, gaps, gap_count: gapCount } = reply.body;
  body.replaceChildren();
  if (!sources.length) {
    add(body, el("p", "sub", "The library is empty."),
      el("p", "note", "Add a book, a paper or notes by asking: “include D:\\books\\linear-algebra.pdf in my library”. It is asked about first; a file attached to a request is never added by itself."));
    return;
  }
  add(body, el("p", "sub", `${counts.ready} of ${counts.sources} sources searchable · ${counts.passages} passages · ${counts.vectors} with meaning search`),
    el("p", "note", "Asked of only when your words ask it (“in my library”, “from my books”). Adding is a request, asked about first; an attached file is never added by itself."));
  const rows = list(sources, (s) => [
    el("span", "fact-number", `${s.number}.`),
    el("span", "fact-text", s.title + (s.year ? ` (${s.year})` : "")),
    el("span", `sub source-state state-${s.status}`, [s.status === "ready" ? "searchable" : s.status, s.reason, s.authors, LICENCE_WORDS[s.licence] || s.licence].filter(Boolean).join(" · ")),
  ]);
  body.append(numbered(rows));
  if (gapCount) {
    body.append(el("h3", null, `Not answered from it (${gapCount})`));
    if (gaps.length) body.append(list(gaps, (g) => [el("span", "when", new Date(g.asked_at * 1000).toLocaleDateString()), el("span", null, g.question)]));
    else body.append(el("p", "sub", "Your questions are shown on the laptop's page."));
  }
  showTested(body, reply.body);
  add(body, el("p", "note", "Removing a source is typed:"),
    add(el("div", "copyline"), el("code", null, "vesper knowledge remove N"), copyButton("vesper knowledge remove N")));
}

// S9: how well vesper answers from each chapter, by test questions made by rule from the text
// itself and marked by rule. The page only shows them: running them is typed, or the night shift.
function showTested(body, { tested = [], flagged = 0 }) {
  body.append(el("h3", null, tested.length
    ? `How well it answers from each chapter${flagged ? ` (${flagged} flagged)` : ""}`
    : "How well it answers from each chapter"));
  if (!tested.length) {
    body.append(el("p", "sub", "Not tested yet. Test questions are made from the text itself (definitions, numbered results, a hidden word) and asked through the same search an answer uses; no model writes or marks one."));
  } else {
    body.append(list(tested, (s) => [
      el("span", s.flags.length ? "fact-text warn" : "fact-text", s.said),
    ]));
    body.append(el("p", "note", "These questions use the book's own words, so they are easier than yours: a low score is a sure sign of trouble, a high one is not proof."));
  }
  add(body, el("p", "note", "Run them now (the night shift also does, plugged in and idle):"),
    add(el("div", "copyline"), el("code", null, "vesper knowledge selftest run"), copyButton("vesper knowledge selftest run")));
}

function numbered(items) { // its rows carry their own numbers: no bullets beside them
  items.classList.add("numbered");
  return items;
}

// ------------------------------------------------------------------ Projects, Learning, Research
// Each reads its own store (GET /api/projects, /api/learning, /api/research); what changes
// anything is a request in words, put in the box to send, asked about like any other.

async function showProjects() {
  const body = drawer("Projects");
  const reply = await get("/api/projects");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { projects, active, decisions, decision_count: count } = reply.body;
  body.replaceChildren();
  if (!projects.length) {
    return add(body, el("p", "sub", "No project yet."),
      sayIt("start a project called atlas in D:\\code\\atlas", "A project is a name and its folder:"));
  }
  body.append(numbered(list(projects, (p) => [
    el("span", "fact-text", p.name + (p.active ? "  · active" : "")),
    el("span", "sub fact-tags", `${p.folder} · ${p.decisions} decision${p.decisions === 1 ? "" : "s"} logged`),
  ])));
  if (active) {
    body.append(el("h3", null, count ? `Decisions in ${active} (${count})` : `Decisions in ${active}`));
    if (decisions.length) {
      body.append(list(decisions, (d) => [el("span", "when", new Date(d.at * 1000).toLocaleDateString()),
        el("span", d.withheld ? "fact-text private" : null, d.text)]));
    } else body.append(el("p", "sub", "None logged yet."));
    add(body, sayIt(`standup for ${active}`, "Since your last working day, from this machine:"),
      sayIt("log a decision: ", "Log one in so many words:"));
  } else {
    body.append(sayIt(`switch to project ${projects[0].name}`, "No project is active. Make one active:"));
  }
}

async function showLearning() {
  const body = drawer("Learning");
  const reply = await get("/api/learning");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { goals } = reply.body;
  body.replaceChildren();
  if (!goals.length) {
    return add(body, el("p", "sub", "No learning goal yet."), sayIt("I want to learn linear algebra", "Start one:"));
  }
  body.append(el("p", "note", "Only checked answers count: time spent and unchecked answers never do."));
  for (const goal of goals) {
    const box = el("section", "learning-goal");
    add(box, el("h3", null, `${goal.topic} · ${goal.level} · ${goal.minutes_week} min a week`),
      list(goal.skills, (s) => [el("span", `skill-state state-${s.state}`, s.state), el("span", null, s.skill), el("span", "sub", s.why)]),
      el("p", "sub", goal.level_shown ? "Every skill of this level is shown." : `Next: ${goal.next}`));
    for (const change of goal.waiting) {
      add(box, el("p", "detail", `Change ${change.number} waits for you: ${change.change} (${change.reason}).`),
        add(el("div", "buttons"),
          button("Put “accept” in the box", "secondary", () => reuseWords(`accept learning change ${change.number}`)),
          button("Put “decline” in the box", "secondary", () => reuseWords(`decline learning change ${change.number}`))));
    }
    box.append(sayIt(`quiz me on ${goal.topic}`, "Practise:"));
    body.append(box);
  }
}

async function showResearch() {
  const body = drawer("Research");
  const reply = await get("/api/research");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { following, last_digest: last } = reply.body;
  body.replaceChildren();
  if (!following.length) {
    return add(body, el("p", "sub", "You follow nothing yet."), sayIt("follow papers on speculative decoding", "Follow a topic or a repository's releases:"));
  }
  add(body, el("h3", null, `Following (${following.length})`),
    numbered(list(following, (f) => [el("span", "fact-text", f.said),
      el("span", "sub fact-tags", `since ${new Date(f.since * 1000).toLocaleDateString()}`)])),
    el("p", "sub", last ? `Last digest: ${new Date(last * 1000).toLocaleString()}` : "No digest given yet."),
    sayIt("what's new in my research topics", "The digest asks arXiv, Hugging Face and GitHub, at most every 6 hours:"),
    sayIt("unfollow ", "Stop following one:"));
}

// The words that do it, to put in the box: sending them is a request like any other.
function sayIt(words, lead) {
  return add(el("div", "say-it"), el("p", "sub", lead),
    add(el("div", "copyline"), el("code", null, words.trim() + (words.endsWith(" ") ? " …" : "")),
      button("Put in the box", "link", () => reuseWords(words))));
}

// ------------------------------------------------------------------ Builds, Automation, Accounts
// Read from their own stores (GET /api/builds, /api/automation, /api/accounts). A build's every
// stage is approved in words through the gate; triggers, routines and the factory change only by
// their typed commands, shown to copy; an account is connected only at the terminal.

const BUILD_WORDS = { DEVELOP: "developing", PLAN: "planning", DESIGN: "designing", VALIDATE: "validating",
  DOCUMENT: "writing its documents", DONE: "done", STOPPED: "stopped" };

async function showBuilds() {
  const body = drawer("Builds");
  const reply = await get("/api/builds");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { builds, proposals } = reply.body;
  body.replaceChildren();
  if (!builds.length && !proposals.length) {
    return add(body, el("p", "sub", "No build on record."),
      sayIt("start a build of a csv cleaner", "A build is planned, designed, developed, validated and documented, each stage approved by you:"));
  }
  if (builds.length) {
    body.append(el("h3", null, `Builds (${builds.length})`));
    body.append(numbered(list(builds, (b) => [
      el("span", "fact-number", `${b.number}.`),
      el("span", "fact-text", b.title),
      el("span", "sub fact-tags", [BUILD_WORDS[b.state] || String(b.state).toLowerCase(),
        b.stage ? `stage ${String(b.stage).toLowerCase()}` : null,
        `${money(b.spent_usd)} spent${b.budget_usd ? ` of ${money(b.budget_usd)}` : ""}`,
        `${b.iterations} iteration${b.iterations === 1 ? "" : "s"}`, b.units ? `${b.units} units` : null, b.note || null]
        .filter(Boolean).join(" · ")),
    ])));
    add(body, el("p", "note", "Every stage is approved in words, through the gate: “approve build N”."),
      add(el("div", "copyline"), el("code", null, "vesper build show N"), copyButton("vesper build show N")));
  }
  if (proposals.length) {
    body.append(el("h3", null, `Proposed, waiting (${proposals.length})`));
    body.append(list(proposals, (p) => [el("span", "fact-text", p.goal), el("span", "sub", new Date(p.at * 1000).toLocaleDateString())]));
    body.append(el("p", "note", "Nothing starts from a proposal by itself."));
  }
}

function money(value) {
  return `$${Number(value || 0).toFixed(2)}`;
}

async function showAutomation() {
  const body = drawer("Automation");
  const [auto, trig] = await Promise.all([get("/api/automation"), get("/api/triggers")]);
  body.replaceChildren();
  if (trig.ok) {
    const t = trig.body;
    const on = t.triggers.filter((x) => x.state === "enabled").length;
    add(body, el("h3", null, `Triggers (${on} on of ${t.triggers.length})`),
      el("p", t.paused ? "detail" : "sub", t.paused ? "Paused: no trigger fires until resumed." : "Running: enabled triggers fire as their rules say."));
    body.append(numbered(list(t.triggers, (x) => [el("span", "fact-text", x.id),
      el("span", "sub fact-tags", [x.state, x.autonomy, x.source, x.last ? `last ${x.last}` : null].filter(Boolean).join(" · "))])));
    body.append(button("Open Triggers (the kill switch)", "link", () => showTriggers()));
  }
  if (!auto.ok) return body.append(el("p", "detail", auto.body.error || "not available"));
  const { routines, groups, proposals } = auto.body;
  body.append(el("h3", null, routines.length ? `Routines (${routines.length})` : "Routines"));
  if (!routines.length) body.append(el("p", "sub", "None kept. Say “watch me” before doing something in the browser, or keep a finished task."));
  for (const r of routines) {
    const row = add(el("div", "copyline"), el("span", "fact-text", `${r.number}. ${r.name}`),
      el("span", "sub", `${r.steps} steps · ${r.approved ? `approved, run ${r.runs} time${r.runs === 1 ? "" : "s"}` : "waiting for your approval"}`));
    if (r.command) add(row, el("code", null, r.command), copyButton(r.command));
    body.append(row);
  }
  body.append(el("h3", null, "Tools vesper may write for itself"));
  if (!groups.length && !proposals.length) body.append(el("p", "sub", "Nothing grouped from your wish list yet (vesper factory gaps)."));
  if (groups.length) body.append(list(groups, (g) => [el("span", "fact-text", `group ${g.number}: ${g.suggested}`), el("span", "sub", `${g.requests} requests · ${g.status}`)]));
  for (const p of proposals) {
    body.append(add(el("div", "copyline"), el("span", null, `proposal ${p.number}${p.capability ? ` (${p.capability})` : ""}: ${p.status}`),
      el("code", null, p.command), copyButton(p.command)));
  }
  body.append(el("p", "note", "Enabling a trigger, approving a routine or a tool are typed at a terminal: the page never does them."));
}

const VERDICT_TONE = { "least that works": "good", "not connected": "faint", "asked every time": "good" };

async function showAccounts() {
  const body = drawer("Accounts and devices");
  const reply = await get("/api/accounts");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  body.replaceChildren(el("p", "note", "Read by name only: no key, token or value is shown or sent. Connecting one is typed at a terminal."));
  for (const c of reply.body.connectors) {
    const box = el("section", "account");
    add(box, add(el("div", "card-head"), el("h3", null, c.name),
      el("span", `verdict ${VERDICT_TONE[c.verdict] || ""}`, c.connected === null ? "vesper cannot see it" : c.verdict)));
    if (c.allows && c.allows.length) add(box, el("p", "sub", `Allows: ${c.allows.join("; ")}`));
    if (c.used_by && c.used_by.length) add(box, el("p", "sub", `Used by: ${c.used_by.slice(0, 8).join(", ")}${c.used_by.length > 8 ? ` and ${c.used_by.length - 8} more` : ""}`));
    for (const f of c.findings || []) box.append(el("p", "detail", f));
    body.append(box);
  }
  body.append(add(el("div", "buttons"), button("Google", "secondary", () => showGoogle()),
    !state.remote ? button("Phone", "secondary", () => showPhone()) : null, button("Models", "secondary", () => VIEWS.models.open())));
}
