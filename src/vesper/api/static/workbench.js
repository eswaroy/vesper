"use strict";
// vesper ui: the workbench (2026-11-15, the page plan's section 4 and its "workbench option"
// mockup). With the rail pinned on a wide screen, the conversation has a header (the active
// project and the conversation's title) and a panel beside it with three tabs about this
// conversation: Evidence (the newest answer's, from its own outcome), Files (attached to its
// requests, or made by them) and Changes (what its requests changed that the undo journal holds,
// each with its undo, asked first as always). Everything here is read from what this page was
// already sent; nothing is fetched but the active project's name. Loaded after evidence.js.

const WORKBENCH = { tab: "evidence", evidence: null, files: [], changes: [], title: "" };
const WIDE_PANEL = "(min-width: 1440px) and (pointer: fine)";

// The conversation's title: its first request's words, or the old conversation continued.
function setConversationTitle(title) {
  WORKBENCH.title = title;
  const head = $("convo-title");
  if (head) head.textContent = title.length > 90 ? `${title.slice(0, 89)}…` : title;
}

// Called for every request this page sees (app.js fillSaid) and every result (showResult).
function noteRequest(text, attached) {
  if (!WORKBENCH.title && text) setConversationTitle(text);
  for (const name of attached || []) WORKBENCH.files.push({ name, how: "attached" });
  foldEarlier();
  renderSide();
}

// The workbench board's "Earlier, 14:02": with the rail pinned, every finished turn before the
// newest request folds to one card of its answer's opening words; a press opens it again.
function foldEarlier() {
  const turns = [...state.turns.values()];
  const newest = turns[turns.length - 1];
  for (const turn of turns) {
    if (turn === newest || turn.node.classList.contains("busy") || turn.fold) continue;
    const said = (turn.node.dataset.trace && state.answerText && state.answerText[turn.node.dataset.trace])
      || turn.result.textContent || "";
    const at = turn.said.querySelector(".who") ? turn.said.querySelector(".who").textContent.split(", ").pop() : "";
    const fold = button("", "fold-summary", () => turn.node.classList.toggle("folded"),
      "Show this turn in full, or fold it again");
    add(fold, el("span", "fold-when", `Earlier, ${at}`), el("span", "fold-words", said.length > 220 ? `${said.slice(0, 219)}…` : said));
    turn.node.prepend(fold);
    turn.fold = fold;
    turn.node.classList.add("folded");
  }
}

function noteResult(turn, view) {
  if (view.evidence && hasEvidence(view.evidence)) {
    WORKBENCH.evidence = { view, words: turnWords(turn), at: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) };
  }
  for (const path of view.files || []) WORKBENCH.files.push({ name: path, how: "made" });
  if (view.undoable || (view.fields || []).some((f) => f.display === "changes")) {
    WORKBENCH.changes.push({ trace: view.trace, short: view.short, words: turnWords(turn), headline: view.headline || "" });
  }
  renderSide();
}

function turnWords(turn) {
  const words = turn.said.querySelector(".words");
  return words ? words.textContent : "";
}

function renderSide() {
  const side = $("side");
  if (!side || side.hidden) return;
  const body = side.querySelector(".side-body");
  for (const tab of side.querySelectorAll("[role=tab]")) {
    const on = tab.dataset.tab === WORKBENCH.tab;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
  }
  body.replaceChildren();
  if (WORKBENCH.tab === "evidence") {
    const kept = WORKBENCH.evidence;
    if (!kept) return body.append(el("p", "sub", "No answer in this conversation holds evidence yet: a question about a file, or one answered from your files, does."));
    body.append(sideEvidence(kept));
  } else if (WORKBENCH.tab === "files") {
    if (!WORKBENCH.files.length) return body.append(el("p", "sub", "No file was attached to, or made by, this conversation's requests."));
    body.append(list(WORKBENCH.files, (f) => [el("span", "chip file", f.how), el("code", "path", f.name), f.how === "made" ? copyButton(f.name) : null]));
  } else {
    if (!WORKBENCH.changes.length) return body.append(el("p", "sub", "Nothing this conversation's requests did can be undone, because nothing was changed (or what was changed cannot be taken back, which the request said)."));
    for (const c of WORKBENCH.changes) {
      body.append(add(el("div", "change-row"), add(el("div", null), el("p", "fact-text", c.words || c.headline), el("p", "sub", `trace ${c.short}`)),
        button("Undo", "secondary", () => undo({ trace: c.trace }), "Shows what would be put back, and asks first")));
    }
  }
}

// The workbench board's Evidence: "Answer of 14:02: 2 sources, all 12 pages read", the passages
// as quotes (each opens the evidence panel), then Checked, Not checked and Sent.
function sideEvidence(kept) {
  const ev = kept.view.evidence;
  const rows = new Map(ev.rows || []);
  const box = el("div", "side-evidence");
  const n = (ev.sources || []).length;
  const read = (rows.get("Read") || "").split(": ").slice(1).join(": ").replace(/, on this machine$/, "");
  const readWords = !read ? "" : read.startsWith("all ") ? `, ${read} read` : `, ${read}`;
  box.append(el("p", "sub", `Answer of ${kept.at || ""}: ${n} source${n === 1 ? "" : "s"}${readWords}`));
  for (const line of ev.sources || []) {
    const cited = /^\[(\d+)\]\s*(.*)$/s.exec(line);
    if (!cited) continue;
    const cut = cited[2].indexOf(": ");
    const where = cut >= 0 ? cited[2].slice(0, cut) : cited[2];
    const quote = cut >= 0 ? cited[2].slice(cut + 2) : "";
    const doc = ev.document ? `${ev.document.name}, ` : "";
    const open = button(`${cited[1]}. ${doc}${where}`, "link side-source", () => openInspector(kept.view.trace, Number(cited[1]), open));
    add(box, open, quote ? el("blockquote", "passage-text", `“${quote}”`) : null);
  }
  const facts = el("dl", "facts side-facts");
  for (const label of ["Checked", "Not checked", "Sent"]) {
    if (rows.has(label)) add(facts, el("dt", null, label), el("dd", null, rows.get(label)));
  }
  box.append(facts);
  return box;
}

function wireSide() {
  const side = $("side");
  for (const tab of side.querySelectorAll("[role=tab]")) {
    tab.addEventListener("click", () => { WORKBENCH.tab = tab.dataset.tab; renderSide(); });
  }
  const apply = () => {
    const shown = document.body.classList.contains("railed") && matchMedia(WIDE_PANEL).matches;
    side.hidden = !shown;
    document.body.classList.toggle("paneled", shown);
    $("convo-head").hidden = !document.body.classList.contains("railed");
    if (shown) renderSide();
    if (!$("convo-head").hidden) activeProject();
  };
  matchMedia(WIDE_PANEL).addEventListener("change", apply);
  new MutationObserver(apply).observe(document.body, { attributes: true, attributeFilter: ["class"] });
  apply();
}

async function activeProject() {
  if (WORKBENCH.projectRead) return;
  WORKBENCH.projectRead = true;
  const [reply, talks] = await Promise.all([get("/api/projects"), get("/api/conversations")]);
  const line = $("convo-project");
  line.textContent = reply.ok && reply.body.active ? `Project: ${reply.body.active}` : "No project active";
  // A conversation still under way (its newest turn within 30 minutes) keeps its own title.
  const newest = talks.ok ? (talks.body.conversations || [])[0] : null;
  if (newest && !WORKBENCH.title && Date.now() / 1000 - newest.at < 30 * 60) setConversationTitle(newest.title);
}
