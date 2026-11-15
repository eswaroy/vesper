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

async function showMemory() {
  const body = drawer("Memory");
  const reply = await get("/api/memory");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { facts, waiting, waiting_count: count, review_here: here } = reply.body;
  body.replaceChildren();
  // Waiting first: it is the part that needs you.
  if (count) {
    add(body, el("h3", null, `Waiting for your review (${count})`),
      el("p", "sub", "Proposed from your own words, by rules on this machine. None is used until you keep it."));
    if (!here) body.append(el("p", "note", "Reviewed on the laptop's page, or with `vesper memory review`."));
    for (const line of waiting) body.append(waitingLine(line));
    if (here && count > waiting.length) body.append(el("p", "note", `${count - waiting.length} more after these.`));
  }
  body.append(el("h3", null, facts.length ? `Kept (${facts.length})` : "Kept"));
  if (!facts.length) {
    body.append(el("p", "sub", "Nothing is kept. Say “remember that …” to keep a fact or a preference."));
  } else {
    body.append(numbered(list(facts, factRow)));
    add(body, el("p", "note", "Forgetting a fact takes all its versions and cannot be undone, so it is typed:"),
      add(el("div", "copyline"), el("code", null, "vesper memory forget N"), copyButton("vesper memory forget N")));
  }
}

function factRow(fact) {
  const tags = [fact.scope];
  if (fact.key) tags.push(`key ${fact.key}`);
  if (fact.local_only) tags.push("stays on this machine");
  if (fact.personal) tags.push("personal: never sent to a hosted model");
  if (fact.expires_at) tags.push(`until ${new Date(fact.expires_at * 1000).toLocaleDateString()}`);
  tags.push(fact.origin === "owner_reviewed" ? "kept after your review" : "you said to remember it");
  if (fact.replaces) tags.push(`corrects fact ${fact.replaces}`);
  return [el("span", "fact-number", `${fact.number}.`),
    el("span", fact.withheld ? "fact-text private" : "fact-text", fact.text),
    el("span", "sub fact-tags", `${new Date(fact.kept_at * 1000).toLocaleDateString()} · ${tags.join(" · ")}`)];
}

function waitingLine(line) {
  const box = el("section", "waiting-line");
  const tag = (CATEGORY_WORDS[line.category] || line.category) + (line.local_only ? " · stays on this machine" : "");
  add(box, el("p", "sub", tag), el("p", "statement", line.statement), el("p", "evidence-line", `from: ${line.evidence}`));
  const actions = el("div", "buttons");
  const keep = button("Keep", "primary", () => decide(box, line, "accept"));
  const edit = button("Keep in my words", "secondary", () => editLine(box, line));
  const reject = button("Reject", "secondary", () => decide(box, line, "reject"));
  add(actions, keep, edit, reject);
  box.append(actions);
  return box;
}

function editLine(box, line) {
  if (box.querySelector("textarea")) return;
  const words = el("textarea", "edit-words");
  words.value = line.statement;
  words.rows = 2;
  words.setAttribute("aria-label", "Your wording of this line");
  const save = button("Keep this wording", "primary", () => decide(box, line, "edit", words.value));
  box.insertBefore(add(el("div", "edit-box"), words, save), box.lastElementChild);
  words.focus();
}

async function decide(box, line, decision, text) {
  for (const b of box.querySelectorAll("button")) b.disabled = true;
  const r = await call("/api/memory/review", { number: line.number, decision, text: text || "" });
  if (!r.ok) {
    for (const b of box.querySelectorAll("button")) b.disabled = false;
    return toast("Not decided", r.body.error);
  }
  box.replaceChildren(el("p", "sub", r.body.said));
  box.classList.add("decided");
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
  add(body, el("p", "note", "Removing a source is typed:"),
    add(el("div", "copyline"), el("code", null, "vesper knowledge remove N"), copyButton("vesper knowledge remove N")));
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
      sayIt("start a project called atlas in D:\code\atlas", "A project is a name and its folder:"));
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
