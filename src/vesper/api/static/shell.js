"use strict";
// vesper ui: the page's shell, as the mockup boards draw it (2026-11-15; the owner kept only the
// page's colours, the galaxy and the orb as they were).
//
// - The bar's destinations: Today, Conversation, Spaces. A page inside a space (Memory, Builds,
//   ...) shows where it is instead: "Spaces / Knowledge / Memory" (the Memory board).
// - Every view opens as a page in the middle of the screen (the Today and Memory boards), not a
//   panel at the side; the conversation and the box come back when it closes.
// - Spaces: the destinations grouped as the workbench board groups them, each with its note.
// - A task's state, by its own mark and words, never colour alone (the States board): only
//   what the page was told; a closed connection or a timer is never "done".
// Loaded after views.js and before menu.js (it reads VIEWS; menu.js's MENU_GROUPS at run time).

const SPACE_GROUPS = ["Knowledge", "Work", "Manage"];
const PLACE = { current: "conversation", view: null };

// ------------------------------------------------------------------ destinations and pages
function viewKeyOf(title) {
  return Object.keys(VIEWS).find((key) => VIEWS[key].title === title) || null;
}

function groupOf(key) {
  for (const [label, names] of MENU_GROUPS) if (names.includes(key)) return label;
  return "";
}

function setPlace(place) {
  PLACE.current = place;
  for (const button of document.querySelectorAll("#places [data-place]")) {
    if (button.dataset.place === place) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  $("places").hidden = false;
  $("crumbs").hidden = true;
}

function showCrumbs(key, title) {
  const crumbs = $("crumbs");
  crumbs.replaceChildren();
  const group = groupOf(key);
  const parts = [];
  if (SPACE_GROUPS.includes(group)) parts.push(button("Spaces", "crumb", () => showSpaces()), el("span", "sep", "/"), el("span", "crumb-group", group));
  else if (group === "Today") parts.push(button("Today", "crumb", () => VIEWS.today.open()));
  else if (group) parts.push(el("span", "crumb-group", group));
  if (parts.length) parts.push(el("span", "sep", "/"));
  parts.push(el("span", "here", title));
  crumbs.append(...parts);
  crumbs.hidden = false;
  $("places").hidden = true;
}

// Called by views.js drawer() as a view opens: the page takes the middle of the screen.
function openPage(title) {
  const key = viewKeyOf(title);
  PLACE.view = key;
  document.body.classList.add("paged");
  if (key === "today") setPlace("today");
  else if (title === "Spaces") setPlace("spaces");
  else showCrumbs(key, title);
  markRail(); // menu.js: the rail's row for where you are
}

function closePage() {
  document.body.classList.remove("paged");
  PLACE.view = null;
  setPlace("conversation");
  markRail();
}

function wirePlaces() {
  for (const button of document.querySelectorAll("#places [data-place]")) {
    button.addEventListener("click", () => {
      const place = button.dataset.place;
      if (place === "today") return VIEWS.today.open();
      if (place === "spaces") return showSpaces();
      closeDrawer();
      $("words").focus();
    });
  }
}

// ------------------------------------------------------------------ Spaces
const SPACE_WORDS = {
  library: "Books, papers and notes you added; what it could not answer",
  memory: "Lines about you, proposed only from your words, used once you accept them",
  learning: "Your goals, on checked answers only",
  projects: "Your projects, the active one, its decisions",
  builds: "The build loop: plan, design, develop, validate, document",
  research: "The topics and repositories you follow",
  history: "What you asked before, to read or search",
  automation: "Triggers, routines and the tools vesper may write",
  triggers: "The kill switch and every trigger's state",
  accounts: "What each connected account lets vesper do",
  google: "Your Google sign-in and the drafts kept here",
  phone: "Pairing your phone",
  models: "The models vesper can ask",
};

async function showSpaces() {
  const body = drawer("Spaces");
  body.append(el("p", "lead", "Everything vesper keeps for you, by where it lives. Each page reads its own store; what changes anything is asked, or typed at a terminal."));
  const notes = await get("/api/rail");
  const said = notes.ok ? notes.body.notes || {} : {};
  for (const [label, names] of MENU_GROUPS) {
    if (!SPACE_GROUPS.includes(label)) continue;
    const shown = names.filter((name) => VIEWS[name] && !(VIEWS[name].laptopOnly && onPhone()));
    if (!shown.length) continue;
    const grid = el("div", "space-grid");
    for (const name of shown) {
      const card = button("", "space-card", () => VIEWS[name].open());
      add(card, add(el("span", "space-head"), el("span", "space-title", VIEWS[name].title), said[name] ? el("span", "space-note", said[name]) : null),
        el("span", "space-words", SPACE_WORDS[name] || ""));
      grid.append(card);
    }
    add(body, el("h2", "space-group", label), grid);
  }
  const rest = Object.keys(VIEWS).filter((name) => !MENU_GROUPS.some(([label, names]) => SPACE_GROUPS.includes(label) && names.includes(name))
    && name !== "today" && !(VIEWS[name].laptopOnly && onPhone()));
  add(body, el("h2", "space-group", "Everything else"),
    add(el("div", "space-links"), ...rest.map((name) => button(VIEWS[name].title, "link", () => VIEWS[name].open()))));
}

// ------------------------------------------------------------------ a task's state
// The States board, mark by mark. Each answer card carries one; the words say only what the
// page was told (api/present's view, a question, a stop pressed, the stream lost).
const TASK_STATES = {
  queued: { mark: "…", name: "Queued", shape: "round" },
  running: { mark: "›", name: "Running", shape: "round" },
  asking: { mark: "!", name: "Needs your answer", shape: "square solid" },
  stopping: { mark: "‖", name: "Stop requested", shape: "square" },
  stopped: { mark: "■", name: "Stopped", shape: "square" },
  partly: { mark: "◐", name: "Partly done", shape: "round" },
  checked: { mark: "✓", name: "Done and checked", shape: "round solid" },
  done: { mark: "✓", name: "Done, not checked", shape: "round" },
  answered: { mark: "·", name: "Answered", shape: "round" },
  failed: { mark: "✕", name: "Failed", shape: "square solid" },
  blocked: { mark: "✕", name: "Not sent", shape: "square" },
  declined: { mark: "■", name: "You said no", shape: "square" },
  unmet: { mark: "–", name: "Not done: on the wish list", shape: "round" },
  dryrun: { mark: "○", name: "Dry run: nothing ran", shape: "round" },
  unknown: { mark: "?", name: "Outcome unknown", shape: "round dashed" },
  disconnected: { mark: "⌁", name: "Disconnected", shape: "round dashed" },
};

function setTaskState(turn, key, detail) {
  const known = TASK_STATES[key];
  if (!known || !turn.stateEl) return;
  turn.state = key;
  const badge = turn.stateEl;
  badge.className = `task-state state-${key}`;
  badge.replaceChildren(el("span", `mark ${known.shape}`, known.mark), el("span", "name", known.name));
  if (detail) badge.append(el("span", "detail", detail));
  badge.setAttribute("aria-label", detail ? `${known.name}: ${detail}` : known.name);
  // A request waiting on its approval card shows the card alone: nothing has run to show yet.
  const empty = !turn.answer.textContent && !turn.result.childElementCount && turn.console.hidden && !turn.stepList;
  turn.card.hidden = key === "asking" && empty;
}

// The state a finished request ended in, from the view the server sent (api/present.py).
function stateOfView(view) {
  if (view.status === "interrupted") return "unknown";
  switch (view.kind) {
    case "queued": return "queued";
    case "failed": return "failed";
    case "blocked": return "blocked";
    case "declined": return "declined";
    case "cancelled": return "stopped";
    case "unmet": return "unmet";
    case "dry_run": return "dryrun";
    case "question": case "ambiguous": return "asking";
    case "answer": case "reply": return "answered";
    case "nothing": return "done";
    default: // done
      if (view.detail) return "partly";
      return /\| verified\b/.test(view.footer || "") ? "checked" : "done";
  }
}

// While the stream is down, a task still going says so; its own state comes back with it.
function streamState(up) {
  for (const turn of state.turns.values()) {
    if (!turn.node.classList.contains("busy")) continue;
    if (!up) { turn.stateBefore = turn.state; setTaskState(turn, "disconnected", "reconnecting"); }
    else if (turn.state === "disconnected") setTaskState(turn, turn.stateBefore || "running");
  }
}

// ------------------------------------------------------------------ the composer's voice word
// The board's "Voice off" beside the orb, kept in step with the microphone button's own state.
function wireVoiceWord() {
  const mic = $("mic");
  const word = $("voice-word");
  const sync = () => {
    word.hidden = mic.hidden;
    word.textContent = mic.getAttribute("aria-pressed") === "true" ? "Voice on" : "Voice off";
  };
  new MutationObserver(sync).observe(mic, { attributes: true, attributeFilter: ["hidden", "aria-pressed"] });
  sync();
}

// ------------------------------------------------------------------ the phone's header
// The phone boards' header: "vesper" and the laptop's state in words ("Laptop reachable, full
// session"; "Laptop asleep since 22:40" once the stream is lost), never a dot alone.
function phoneHeader(up) {
  if (!onPhone()) return;
  const said = $("link-state");
  if (up) {
    state.lostAt = null;
    said.textContent = state.phoneLevel === "known" ? "Laptop reachable, capture only" : "Laptop reachable, full session";
  } else {
    state.lostAt = state.lostAt || new Date();
    said.textContent = `Laptop not reachable since ${state.lostAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
  }
}
