"use strict";
// vesper ui: one menu for every view, and the Ctrl+K palette (2026-10-19, decision 14 of
// documents/ui-frontend-decision.md). Loaded after views.js: it lists VIEWS (shownViews) and uses
// app.js's helpers (el, add, $, get, button, state, autosize) and views.js's colonCommand.
//
// The menu is built from VIEWS, so a new view needs no layout work: each row is the view's icon,
// its title and one line of live state read when the menu opens (/api/menu; nothing polls). On a
// laptop it is a popover under its button; at 640 px or less, or with a coarse pointer, a sheet
// from the bottom with a search field. Ctrl+K (Cmd+K on a Mac) opens a palette over the same rows
// plus the colon commands: type to filter, arrows to move, Enter to open, Escape to close and give
// the keyboard back to where it was. A question always has the stage: one arriving closes both.

const MENU_GROUPS = [ // the mockups' destinations (2026-11-15): Knowledge, Work, Manage
  ["Today", ["today", "now", "inbox", "briefing", "reminders"]],
  ["Knowledge", ["library", "memory", "learning"]],
  ["Work", ["projects", "builds", "research", "github", "history"]],
  ["Activity", ["jobs", "agents", "undo", "gaps"]],
  ["Manage", ["automation", "triggers", "autonomy", "nightshift", "anticipation", "guard", "browser", "voices", "orders", "modes", "places", "signal", "telegram", "channels", "accounts", "google", "phone", "models"]],
  ["Insight", ["reports", "proofs", "exposure", "truth"]],
  ["", ["settings", "help"]],
];
const MENU_ICONS = {
  today: "today", history: "history", memory: "memory", library: "library", projects: "folder", learning: "learn", research: "flask",
  builds: "build", github: "branch", automation: "bolt", accounts: "key", now: "dot", inbox: "stack", agents: "chip", briefing: "sunrise", reminders: "bell", jobs: "stack", undo: "undo", gaps: "star", triggers: "bolt",
  google: "key", phone: "phone", models: "chip", reports: "chart", proofs: "shield", exposure: "search", truth: "history", guard: "key", anticipation: "bolt", browser: "search", voices: "wave", orders: "bell", modes: "sliders", places: "pin", signal: "chat", telegram: "chat", channels: "shield", nightshift: "moon", autonomy: "bolt", settings: "gear", help: "help",
};
// Views that read nothing for the menu say what they are instead.
const MENU_WORDS = {
  today: "what needs you, what is going, what is due",
  history: "what you asked before, to read or search; nothing runs again",
  memory: "what is kept about you, and what waits for your review",
  library: "the books, papers and notes you added",
  projects: "your projects, the active one, its decisions",
  learning: "your goals, on checked answers only",
  research: "the topics and repositories you follow",
  builds: "the build loop: stages, spend, proposals",
  github: "your pull requests, checks, issues and repositories",
  automation: "triggers, routines and the factory, in one place",
  accounts: "what each connected account lets vesper do",
  gaps: "read only when you open it: it shows your own words",
  reports: "spend · daily use · tool coverage",
  settings: "this page, and what is typed at a terminal",
  help: "commands and keys",
};
// The colon commands as the palette offers them; colonCommand (views.js) runs them, as typed.
const COMMANDS = [
  { line: ":undo", says: "put back the last thing vesper changed (shows what, asks first)" },
  { line: ":undo list", says: "what can be undone, numbered" },
  { line: ":why", says: "why the last request went the way it did" },
  { line: ":receipt", says: "what the last request did, what left, and the way back" },
  { line: ":proof", says: "is the record whole, and did anything planted try to leave" },
  { line: ":night", says: "the night shift: what ran while the laptop was idle" },
  { line: ":autonomy", says: "what has earned the right to run without asking" },
  { line: ":exposure", says: "where your card numbers, IDs, keys and passwords sit" },
  { line: ":truth", says: "earlier answers whose sources have changed since" },
  { line: ":guard", says: "other agents' tools, through vesper's gate and undo" },
  { line: ":ahead", says: "reads run before you ask: hits and waste" },
  { line: ":browser", says: "vesper in your browser: shield, memory, watched pages, tab sets" },
  { line: ":voices", says: "hear every voice on this laptop and choose how vesper sounds" },
  { line: ":orders", says: "questions vesper asks for you on a schedule" },
  { line: ":modes", says: "work and personal: what each holds back, which memory it uses" },
  { line: ":places", says: "your places and the phone that says when you arrive or leave" },
  { line: ":signal", says: "your Note to Self in Signal: set up, linked, on" },
  { line: ":telegram", says: "your own Telegram bot: bound, on, what it may send" },
  { line: ":channels", says: "every way into vesper, who it lets in, who was turned away" },
  { line: ":theme dark", says: "the page in neutral graphite (Settings, Appearance)" },
  { line: ":theme midnight", says: "the page in its deep blue night, as it always was" },
  { line: ":good", says: "rate the last answer good" },
  { line: ":bad", says: "rate the last answer bad" },
  { line: ":ask ", says: "ask a hosted model directly (free tier: nothing private)", more: true },
  { line: ":compare ", says: "ask each model the same question, blind, and pick the better answer", more: true },
  { line: ":reminders all", says: "every reminder, done and cancelled too" },
  { line: ":drafts", says: "the email drafts kept on this machine" },
];
const MENU = { open: false, sheet: false, lines: {} };
const PALETTE = { items: [], sel: 0, back: null };
const NARROW = "(max-width: 640px), (pointer: coarse)";

function icon(name) {
  const svg = $("tpl-icon").content.firstElementChild.cloneNode(true);
  svg.querySelector("use").setAttribute("href", `#i-${name}`);
  return svg;
}

// MENU_GROUPS, with what this page shows; a view no group names goes with the last group.
function menuGroups() {
  const shown = new Map(shownViews());
  const placed = new Set();
  const groups = MENU_GROUPS.map(([label, names]) => {
    const members = names.filter((name) => shown.has(name));
    members.forEach((name) => placed.add(name));
    return [label, members];
  });
  groups[groups.length - 1][1].push(...[...shown.keys()].filter((name) => !placed.has(name)));
  return groups.filter(([, members]) => members.length);
}

// ------------------------------------------------------------------ rows
function viewRow(name, tag) {
  const row = el(tag || "button", "row");
  if (!tag) row.type = "button";
  row.dataset.view = name;
  const known = MENU.lines[name];
  const line = el("span", known && known.tone ? `line ${known.tone}` : "line", known ? known.text : MENU_WORDS[name] || "");
  line.dataset.line = name;
  add(row, add(el("span", "icon"), icon(MENU_ICONS[name] || "dot")),
    add(el("span", "words"), el("span", "title", VIEWS[name].title), line));
  return row;
}

function commandRow(command, tag) {
  const row = el(tag || "button", "row command");
  if (!tag) row.type = "button";
  add(row, el("span", "icon colon", ":"), add(el("span", "words"),
    el("span", "title", command.line.trim() + (command.more ? " …" : "")), el("span", "line", command.says)));
  return row;
}

function itemRow(item, tag) {
  const row = item.kind === "view" ? viewRow(item.name, tag) : commandRow(item.command, tag);
  row.addEventListener("click", () => pick(item));
  return row;
}

// How well the words match: the title's start, then anywhere in it, then the line, then the
// letters in order (a few letters find a view).
function score(query, title, extra) {
  const q = query.replace(/^:/, "");
  if (!q) return 1;
  const t = title.toLowerCase().replace(/^:/, "");
  if (t.startsWith(q)) return 300 - t.length;
  const at = t.indexOf(q);
  if (at >= 0) return 200 - at;
  if (extra.toLowerCase().includes(q)) return 60;
  let from = 0;
  let run = 0;
  let total = 0;
  for (const letter of q) {
    const found = t.indexOf(letter, from);
    if (found < 0) return 0;
    run = found === from ? run + 1 : 0;
    total += 1 + run * 2;
    from = found + 1;
  }
  return total;
}

function paletteItems(query) {
  const q = query.trim().toLowerCase();
  const items = [];
  for (const [label, names] of menuGroups()) {
    for (const name of names) {
      const line = MENU.lines[name];
      const s = score(q, VIEWS[name].title, `${line ? line.text : MENU_WORDS[name] || ""} ${name}`);
      if (s > 0) items.push({ kind: "view", name, group: label || "More", s });
    }
  }
  for (const command of COMMANDS) {
    const s = score(q, command.line, command.says);
    if (s > 0) items.push({ kind: "command", command, group: "Commands", s });
  }
  if (q) items.sort((a, b) => b.s - a.s);
  return items;
}

function pick(item) {
  closePalette(true);
  closeMenu(false);
  if (item.kind === "view") return VIEWS[item.name].open();
  if (item.command.more) { // it needs your question: into the box, to finish and send
    const words = $("words");
    words.value = item.command.line;
    autosize();
    words.focus();
    words.setSelectionRange(words.value.length, words.value.length);
    return null;
  }
  return colonCommand(item.command.line);
}

// One line of live state per view (api/menu.py), read each time the menu or palette opens.
async function refreshLines() {
  const reply = await get("/api/menu");
  if (!reply.ok || !reply.body.lines) return;
  MENU.lines = reply.body.lines;
  for (const node of document.querySelectorAll("[data-line]")) {
    const line = MENU.lines[node.dataset.line];
    if (!line) continue;
    node.textContent = line.text;
    node.className = line.tone ? `line ${line.tone}` : "line";
  }
}

// ------------------------------------------------------------------ the menu
function openMenu() {
  closePalette(false);
  MENU.open = true;
  MENU.sheet = matchMedia(NARROW).matches;
  const box = $("menu");
  box.replaceChildren();
  box.classList.toggle("as-sheet", MENU.sheet); // not "sheet": that is the question's (app.js)
  if (MENU.sheet) {
    const search = el("input");
    search.type = "search";
    search.id = "menu-search";
    search.placeholder = "Search views and commands";
    search.autocomplete = "off";
    search.spellcheck = false;
    search.setAttribute("aria-label", "Search views and commands");
    search.addEventListener("input", () => fillMenu(search.value));
    const close = button("", "close", () => closeMenu(true), "Close");
    close.setAttribute("aria-label", "Close the menu");
    close.append(icon("x"));
    add(box, el("div", "handle"), add(el("div", "head"), add(el("label", "search"), icon("search"), search), close));
    // On a phone the model picker lives here, not in the box: the same choice (app.js setModel).
    const picker = el("select");
    picker.id = "menu-model";
    picker.setAttribute("aria-label", "Which model answers");
    const fill = () => {
      picker.replaceChildren(...[...$("model").options].map((option) => option.cloneNode(true)));
      picker.value = $("model").value;
      picker.classList.toggle("picked", picker.value !== "automatic");
    };
    fill();
    picker.addEventListener("change", () => {
      setModel(picker.value, true);
      picker.classList.toggle("picked", picker.value !== "automatic");
    });
    add(box, add(el("label", "pick"), el("span", null, "Which model answers"), picker));
    loadModels().then(fill);
  } else {
    const find = add(button("", "find", openPalette, "Ctrl+K from anywhere on the page"), icon("search"),
      el("span", null, "Search views and commands"), el("kbd", null, "Ctrl K"));
    box.append(find);
  }
  box.append(el("div", "rows"));
  fillMenu("");
  box.hidden = false;
  $("menu-scrim").hidden = !MENU.sheet;
  $("menu-button").setAttribute("aria-expanded", "true");
  if (!MENU.sheet) {
    const first = box.querySelector(".row");
    if (first) first.focus();
  }
  refreshLines();
}

function fillMenu(query) {
  const rows = $("menu").querySelector(".rows");
  rows.replaceChildren();
  if (query.trim()) {
    const found = paletteItems(query);
    if (!found.length) rows.append(el("p", "empty", "Nothing matches."));
    for (const item of found) rows.append(itemRow(item));
    return;
  }
  for (const [label, names] of menuGroups()) {
    const group = el("div", label ? "group" : "group foot");
    if (label) group.append(el("h3", null, label));
    for (const name of names) group.append(itemRow({ kind: "view", name }));
    rows.append(group);
  }
}

function closeMenu(refocus) {
  if (!MENU.open) return;
  MENU.open = false;
  $("menu").hidden = true;
  $("menu-scrim").hidden = true;
  $("menu-button").setAttribute("aria-expanded", "false");
  if (refocus) $("menu-button").focus();
}

function menuKeys(event) {
  const items = [...$("menu").querySelectorAll("#menu-search, .find, .row")];
  const at = items.indexOf(document.activeElement);
  const go = (i) => { event.preventDefault(); items[(i + items.length) % items.length].focus(); };
  if (event.key === "ArrowDown") go(at + 1);
  else if (event.key === "ArrowUp") go(at - 1);
  else if (event.key === "Home") go(0);
  else if (event.key === "End") go(items.length - 1);
  else if (event.key === "Tab" && !MENU.sheet) closeMenu(false);
}

// ------------------------------------------------------------------ the palette (Ctrl+K)
function openPalette() {
  if (state.showing) return; // a question has the keyboard
  const palette = $("palette");
  if (palette.hidden) PALETTE.back = document.activeElement;
  closeMenu(false);
  palette.hidden = false;
  $("palette-scrim").hidden = false;
  const input = $("palette-input");
  input.value = "";
  PALETTE.sel = 0;
  renderPalette();
  input.focus();
  refreshLines().then(() => { if (!palette.hidden) renderPalette(); });
}

function closePalette(restore) {
  const palette = $("palette");
  if (palette.hidden) return;
  palette.hidden = true;
  $("palette-scrim").hidden = true;
  if (!restore) return;
  const back = PALETTE.back;
  (back && back !== document.body && document.contains(back) && !back.closest("[hidden]") ? back : $("menu-button")).focus();
}

function renderPalette() {
  const query = $("palette-input").value;
  PALETTE.items = paletteItems(query);
  const list = $("palette-list");
  list.replaceChildren();
  if (!PALETTE.items.length) {
    list.append(el("p", "empty", "Nothing matches. Enter puts what you typed in the box."));
    $("palette-input").removeAttribute("aria-activedescendant");
    return;
  }
  PALETTE.sel = Math.min(PALETTE.sel, PALETTE.items.length - 1);
  let group = null;
  PALETTE.items.forEach((item, i) => {
    if (!query.trim() && item.group !== group) {
      group = item.group;
      list.append(el("h3", null, group));
    }
    const row = itemRow(item, "div");
    row.id = `palette-${i}`;
    row.setAttribute("role", "option");
    list.append(row);
  });
  markPalette();
}

function markPalette() {
  const rows = $("palette-list").querySelectorAll("[role=option]");
  rows.forEach((row, i) => row.setAttribute("aria-selected", String(i === PALETTE.sel)));
  $("palette-input").setAttribute("aria-activedescendant", `palette-${PALETTE.sel}`);
  if (rows[PALETTE.sel]) rows[PALETTE.sel].scrollIntoView({ block: "nearest" });
}

function paletteKeys(event) {
  const n = PALETTE.items.length;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    if (n) {
      PALETTE.sel = (PALETTE.sel + (event.key === "ArrowDown" ? 1 : n - 1)) % n;
      markPalette();
    }
  } else if (event.key === "Enter" && !event.isComposing) {
    event.preventDefault();
    if (n) {
      pick(PALETTE.items[PALETTE.sel]);
      return;
    }
    const typed = $("palette-input").value.trim();
    closePalette(false);
    const words = $("words");
    words.value = typed;
    autosize();
    words.focus();
  } else if (event.key === "Tab") {
    event.preventDefault(); // the palette keeps the keyboard until it closes
  }
}

// ------------------------------------------------------------------ wiring
// ------------------------------------------------------------------ the rail (2026-11-15)
// The menu pinned to the left on a wide screen: an option the owner keeps beside the menu, never in
// place of it (documents/ui-next-level-plan.md, section 18). The same groups, rows and live lines as
// the menu, so the two can never disagree. A preference of this browser only: it grants nothing.
const RAIL_KEY = "vesper-ui-rail";
const RAIL_WIDE = "(min-width: 1280px) and (pointer: fine)";

function railPinned() {
  try { return localStorage.getItem(RAIL_KEY) === "pinned"; } catch (_) { return false; }
}

function setRailPinned(on) {
  try { if (on) localStorage.setItem(RAIL_KEY, "pinned"); else localStorage.removeItem(RAIL_KEY); } catch (_) { /* kept for this page only */ }
  MENU.railWanted = on;
  applyRail();
}

function applyRail() {
  const wanted = MENU.railWanted === undefined ? railPinned() : MENU.railWanted;
  const shown = wanted && !onPhone() && matchMedia(RAIL_WIDE).matches;
  const rail = $("rail");
  document.body.classList.toggle("railed", shown);
  rail.hidden = !shown;
  const box = $("opt-rail");
  if (box) box.checked = Boolean(wanted);
  if (shown) renderRail();
}

// The rail, as the workbench board draws it: plain rows, each with its note on the right ("231
// sources", "4 to review", "1 running"), only the board's destinations (Today and the
// Conversation, then Knowledge, Work, Manage), then the recent conversations. Every other view
// is a search away (Ctrl K), and the menu is one press on the pin.
const RAIL_GROUPS = [["Knowledge", ["library", "memory", "learning"]], ["Work", ["projects", "builds", "research"]],
  ["Manage", ["automation", "accounts"]]];
const RAIL_TONES = { memory: "warm", builds: "cool" };

function railRow(name, title, onClick) {
  const row = button("", "rail-row", onClick);
  row.dataset.view = name;
  add(row, el("span", "rail-title", title), el("span", `rail-note ${RAIL_TONES[name] || ""}`));
  return row;
}

function renderRail() {
  const rail = $("rail");
  rail.replaceChildren();
  const unpin = button("", "unpin", () => setRailPinned(false), "Unpin the rail (the menu stays)");
  unpin.setAttribute("aria-label", "Unpin the rail; the menu stays");
  unpin.append(icon("pin"));
  add(rail, add(el("div", "rail-head"), button("vesper", "rail-brand", () => { closeDrawer(); $("words").focus(); }), unpin));
  const find = add(button("", "find", openPalette, "Ctrl+K from anywhere on the page"), icon("search"),
    el("span", null, "Search"), el("kbd", null, "Ctrl K"));
  rail.append(find);
  const top = el("div", "group top");
  const today = railRow("today", "Today", () => VIEWS.today.open());
  const convo = railRow("conversation", "Conversation", () => { closeDrawer(); $("words").focus(); });
  convo.classList.add("here");
  add(top, today, convo);
  rail.append(top);
  for (const [label, names] of RAIL_GROUPS) {
    const group = el("div", "group");
    group.append(el("h3", null, label));
    for (const name of names.filter((n) => VIEWS[n])) group.append(railRow(name, VIEWS[name].title, () => VIEWS[name].open()));
    rail.append(group);
  }
  const recent = el("div", "group recent");
  add(recent, el("h3", null, "Recent conversations"), el("p", "sub", "Reading…"));
  rail.append(recent);
  markRail();
  refreshRailNeeds();
  refreshRailNotes();
  refreshRecent(recent);
}

// The notes beside the destinations (GET /api/rail: each read from its own store).
async function refreshRailNotes() {
  const reply = await get("/api/rail");
  if (!reply.ok) return;
  for (const [name, note] of Object.entries(reply.body.notes || {})) {
    const cell = document.querySelector(`#rail [data-view="${name}"] .rail-note`);
    if (cell) cell.textContent = note;
  }
}

// Which row is where you are: the page open, else the conversation.
function markRail() {
  const here = PLACE.view || (document.body.classList.contains("paged") ? "" : "conversation");
  for (const row of document.querySelectorAll("#rail .rail-row")) {
    const on = row.dataset.view === here;
    row.classList.toggle("here", on);
    if (on) row.setAttribute("aria-current", "page"); else row.removeAttribute("aria-current");
  }
}

// The newest conversations (GET /api/conversations), each opened read only with Continue.
async function refreshRecent(box) {
  const reply = await get("/api/conversations");
  if (!box.isConnected) return;
  box.querySelector("p")?.remove();
  for (const old of box.querySelectorAll(".recent-row")) old.remove();
  if (!reply.ok) return box.append(el("p", "sub", "Could not be read."));
  const list = reply.body.conversations || [];
  if (!list.length) box.append(el("p", "sub", "None yet."));
  list.forEach((c, i) => {
    const row = button(c.title, "recent-row", () => showConversation(c.last, c.title),
      `${c.turns} turn${c.turns === 1 ? "" : "s"} · ${c.where} · ${new Date(c.at * 1000).toLocaleString()}`);
    if (i === 0 && Date.now() / 1000 - c.at < 30 * 60) row.classList.add("here"); // still under way
    box.append(row);
  });
}

// After a result, the rail's recent conversations are read again (at most every 5 seconds).
let recentAt = 0;
function refreshRailRecent() {
  const box = document.querySelector("#rail .group.recent");
  if (!box || Date.now() - recentAt < 5000) return;
  recentAt = Date.now();
  refreshRecent(box);
}

// The rail's "N needs you", kept in step with the bar's count (today.js updateNeeds).
function refreshRailNeeds() {
  const cell = document.querySelector('#rail [data-view="today"] .rail-note');
  if (!cell) return;
  const waiting = needsCount();
  cell.textContent = waiting ? `${waiting} need${waiting === 1 ? "s" : ""} you` : "";
  cell.classList.toggle("badge", Boolean(waiting));
}

// How many questions wait (today.js keeps the bar's count; the rail says the same number).
function needsCount() {
  return new Set([...state.asked.map((q) => q.id), ...(state.showing ? [state.showing.id] : [])]).size;
}

function wireRail() {
  const box = $("opt-rail");
  if (onPhone()) {
    const row = $("opt-rail-row");
    if (row) row.hidden = true; // a phone has its own tabs
    return;
  }
  if (box) box.addEventListener("change", () => setRailPinned(box.checked));
  matchMedia(RAIL_WIDE).addEventListener("change", applyRail);
  applyRail();
}

// ------------------------------------------------------------------ appearance (2026-11-22)
// Midnight or Dark, as Settings' two cards or :theme choose; load.js keeps and applies it. Only the
// page's own surfaces change: the galaxy, the orb and the Voices view look the same in both.
function setTheme(name) {
  const theme = applyTheme(name);
  try {
    if (theme === "midnight") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, theme);
  } catch (_) { /* kept for this page only */ }
  showTheme();
  return theme;
}

function showTheme() {
  const now = document.documentElement.dataset.theme || "midnight";
  for (const pick of document.querySelectorAll("[data-theme-pick]")) {
    const on = pick.dataset.themePick === now;
    pick.setAttribute("aria-checked", String(on));
    pick.tabIndex = on ? 0 : -1;
  }
}

function wireTheme() {
  const picks = [...document.querySelectorAll("[data-theme-pick]")];
  for (const pick of picks) {
    pick.addEventListener("click", () => setTheme(pick.dataset.themePick));
    // a radio group: the arrows move the choice, as a person expects of one
    pick.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const next = picks[(picks.indexOf(pick) + step + picks.length) % picks.length];
      setTheme(next.dataset.themePick);
      next.focus();
    });
  }
  showTheme();
}

function wireMenu() {
  wireRail();
  wireTheme();
  $("menu-button").addEventListener("click", () => (MENU.open ? closeMenu(true) : openMenu()));
  $("search-bar").addEventListener("click", openPalette); // the bar's search: the palette itself
  $("menu-scrim").addEventListener("click", () => closeMenu(false));
  $("palette-scrim").addEventListener("click", () => closePalette(true));
  $("menu").addEventListener("keydown", menuKeys);
  $("palette-input").addEventListener("input", () => { PALETTE.sel = 0; renderPalette(); });
  $("palette-input").addEventListener("keydown", paletteKeys);
  $("settings-close").addEventListener("click", closeDrawer);
  $("settings-back").addEventListener("click", () => { closeDrawer(); openMenu(); });
  // a view's table becomes cards on a phone: label each cell as the view renders (views.js)
  new MutationObserver(() => labelTables($("drawer"))).observe($("drawer"), { childList: true, subtree: true });
  // Escape closes the palette, else the menu, before anything else hears it (a question excepted:
  // Escape is always its safe answer, app.js).
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || state.showing) return;
    if (!$("palette").hidden) closePalette(true);
    else if (MENU.open) closeMenu(true);
    else return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
  document.addEventListener("keydown", (event) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== "k") return;
    event.preventDefault();
    if ($("palette").hidden) openPalette();
    else closePalette(true);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !event.defaultPrevented && !state.showing && state.drawer) closeDrawer();
  });
  document.addEventListener("pointerdown", (event) => {
    if (MENU.open && !MENU.sheet && !$("menu").contains(event.target) && !$("menu-button").contains(event.target)) closeMenu(false);
  });
  const putQuestion = HANDLERS.question;
  HANDLERS.question = (event) => {
    closePalette(false);
    closeMenu(false);
    putQuestion(event);
  };
}
