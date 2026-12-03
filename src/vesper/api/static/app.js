"use strict";
// vesper ui: the page's script (2026-10-04, documents/ui-frontend-decision.md).
//
// It talks only to the server that served it (127.0.0.1), with this run's token in a header.
// Everything shown is set as text, never as HTML, so nothing in an answer, a file name or a web
// page's title can become markup. A result is rendered by the `display` its capability's output
// schema declares: one function per display value (DISPLAYS), never one per capability.

const $ = (id) => document.getElementById(id);
const TOKEN_KEY = "vesper-ui-token";
const state = { token: null, turns: new Map(), asked: [], showing: null, info: {}, retry: 1000,
  attach: { batch: null, files: [], pending: 0, failed: [] } };

// ------------------------------------------------------------------ small helpers
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function add(parent, ...children) {
  for (const child of children) if (child) parent.append(child);
  return parent;
}

function stored(get, value) {
  // A phone keeps its token across restarts, because capture must work with the page closed
  // (W13: queue.js reads its copy). The laptop's still lapses with the tab, as it always did.
  const kept = onPhone() ? localStorage : sessionStorage;
  try {
    if (get) return kept.getItem(TOKEN_KEY);
    if (value === null) kept.removeItem(TOKEN_KEY);
    else kept.setItem(TOKEN_KEY, value);
    if (onPhone()) VQ.setToken(value).catch(() => {});
  } catch (_) { /* storage blocked: the token lives in memory only */ }
  return null;
}

function copyButton(text) {
  const button = el("button", "copy", "copy");
  button.type = "button";
  button.title = "Copy";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = "copied";
    } catch (_) {
      button.textContent = "select it";
    }
    setTimeout(() => { button.textContent = "copy"; }, 1500);
  });
  return button;
}

function link(url, text) {
  // Only an ordinary web address becomes a link, and it opens elsewhere, telling nobody where from.
  if (typeof url === "string" && /^https?:\/\//i.test(url)) {
    const a = el("a", null, text || url);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }
  return el("span", null, text || url || "");
}

function list(items, render) {
  const ul = el("ul");
  for (const item of items || []) add(ul, add(el("li"), ...[].concat(render(item))));
  return ul;
}

function short(value) {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

// ------------------------------------------------------------------ the server
async function call(path, body) {
  const headers = { "Content-Type": "application/json" };
  if (state.token) headers["X-Vesper-Token"] = state.token;
  try {
    const reply = await fetch(path, { method: "POST", headers, body: JSON.stringify(body || {}) });
    const data = await reply.json().catch(() => ({}));
    if (reply.status === 401) lock(data.error);
    if (reply.status === 423) lockedUntilUnlocked(data.error);
    return { ok: reply.ok, status: reply.status, body: data };
  } catch (error) {
    return { ok: false, status: 0, body: { error: "vesper ui is not answering: is it still running?" } };
  }
}

// ------------------------------------------------------------------ in front (2026-11-22)
// The corner orb (cli/pill.py) hides while this page is in front of the owner and comes back when
// they leave it (the owner's word). The page says so on focus, on leaving and every
// PRESENCE_BEAT_MS while in front (api/presence.py: a page silent 45 s stops counting). Only this
// page's own random id is sent; the phone never says it (it is not in front of the laptop).
const PRESENCE_BEAT_MS = 20000;
const PRESENCE = { wired: false, id: "", here: null, beat: null };

function inFront() {
  return document.visibilityState === "visible" && document.hasFocus();
}

function sayPresence(force) {
  const here = inFront();
  if (here === PRESENCE.here && !force) return;
  PRESENCE.here = here;
  clearInterval(PRESENCE.beat);
  PRESENCE.beat = here ? setInterval(() => sayPresence(true), PRESENCE_BEAT_MS) : null;
  call("/api/presence", { page: PRESENCE.id, here });
}

function wirePresence() {
  if (PRESENCE.wired) { sayPresence(true); return; } // a reconnect: vesper ui may have restarted
  PRESENCE.wired = true;
  const bytes = crypto.getRandomValues(new Uint8Array(12));
  PRESENCE.id = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  for (const name of ["focus", "blur"]) window.addEventListener(name, () => sayPresence(false));
  document.addEventListener("visibilitychange", () => sayPresence(false));
  // closed or reloaded: said once more on the way out (keepalive lets it leave with the page)
  window.addEventListener("pagehide", () => {
    clearInterval(PRESENCE.beat);
    const headers = { "Content-Type": "application/json" };
    if (state.token) headers["X-Vesper-Token"] = state.token;
    fetch("/api/presence", { method: "POST", headers, keepalive: true,
      body: JSON.stringify({ page: PRESENCE.id, here: false }) }).catch(() => {});
  });
  sayPresence(true);
}

// What the owner's `tailscale serve` answers for a request lost on its way to vesper (measured
// 2026-11-15: the lost ones never reached it). A read is asked for once more; a post never is,
// since a post may start work.
const DROPPED = new Set([502, 503, 504]);

async function get(path) {
  for (let attempt = 1; ; attempt++) {
    try {
      const reply = await fetch(path, { headers: { "X-Vesper-Token": state.token } });
      if (DROPPED.has(reply.status) && attempt < 2) continue;
      const data = await reply.json().catch(() => ({}));
      if (reply.status === 401) lock(data.error);
      if (reply.status === 423) lockedUntilUnlocked(data.error);
      return { ok: reply.ok, status: reply.status, body: data };
    } catch (error) {
      return { ok: false, status: 0, body: { error: String(error) } };
    }
  }
}

// Clicking the name shows how smoothly the sky is being drawn, measured on this machine.
function wireBrand() {
  const brand = document.querySelector(".brand");
  brand.title = "vesper (on a page: back to the conversation; else how smoothly the sky is drawn)";
  brand.addEventListener("click", () => {
    if (document.body.classList.contains("paged")) return closeDrawer();
    state.perf = !state.perf;
    document.body.classList.toggle("perf", state.perf);
    if (state.perf) perfLoop();
    else showInfo();
  });
}

function perfLoop() {
  if (!state.perf) return;
  const s = window.vesperSky && window.vesperSky.stats();
  if (s) $("status").textContent = `${s.fps} fps · slowest 5% of frames ${s.p95_ms} ms · ${s.points} points · ${s.renderer}`;
  setTimeout(perfLoop, 1000);
}

// The on-screen keyboard (2026-10-19): a phone shrinks the visible part of the page under it while
// the layout may stay as it was, so the box would sit behind the keys. The covered height goes
// into --kb, which the box and the transcript keep clear of (style.css). Android's Chrome resizes
// the layout itself (interactive-widget, index.html), so there it stays 0.
function wireKeyboard() {
  const view = window.visualViewport;
  if (!view) return;
  const place = () => {
    const covered = Math.max(0, window.innerHeight - view.height - view.offsetTop);
    document.documentElement.style.setProperty("--kb", `${Math.round(covered)}px`);
  };
  view.addEventListener("resize", place);
  view.addEventListener("scroll", place);
  place();
}

async function start() {
  wireBrand();
  wireKeyboard();
  wirePairing();
  const launchCode = new URLSearchParams(location.hash.slice(1)).get("launch");
  if (launchCode) {
    history.replaceState(null, "", location.pathname); // the code leaves the address bar at once
    const reply = await call("/api/launch", { code: launchCode });
    if (!reply.ok) return lock(reply.body.error);
    state.token = reply.body.token;
    stored(false, state.token);
  } else {
    state.token = stored(true);
    if (!state.token) return lock(onPhone() ? "" : "This page was opened without its address from vesper ui.");
  }
  begin();
}

// Wired once; after a phone pairs again (its token lapsed), only the stream starts again.
function begin() {
  if (state.begun) return listen();
  state.begun = true;
  wirePrompt();
  restoreDraft(); // the box as it was before a reload (vesper ui's memory)
  wireInspector(); // evidence.js: the passage panel
  wireSide(); // workbench.js: the conversation's header and panel
  wirePlaces(); // shell.js: Today, Conversation, Spaces
  wireComposer(); // the voice button or the send arrow, at the end of the box's row
  wireModels();
  wireNeeds(); // today.js: the bar's "Needs you"
  wireMenu(); // menu.js: the menu, the Ctrl+K palette, Settings
  wirePhoneApp(); // phoneviews.js: the installed app and its queue, on the phone only
  listen();
}

// The page on the owner's paired phone, through their own tailnet (api/remote.py): anything but
// the laptop's own address. The server decides what a phone may do; this only words the page.
function onPhone() {
  return location.hostname !== "127.0.0.1";
}

function wirePairing() {
  $("pair").addEventListener("submit", async (event) => {
    event.preventDefault();
    const reply = await call("/api/remote/pair", { code: $("pair-code").value });
    if (!reply.ok) {
      $("locked-why").textContent = reply.body.error || "That code did not pair this phone.";
      return;
    }
    $("pair-code").value = "";
    state.token = reply.body.token;
    stored(false, state.token);
    state.lockedShown = false;
    $("locked").hidden = true;
    $("prompt").hidden = false;
    begin();
  });
}

function lock(why) {
  stored(false, null);
  state.token = null;
  const phone = onPhone();
  $("locked-why").textContent = why || (phone
    ? "Pair this phone: type the code the laptop's page shows."
    : "This page is not connected to a running vesper ui.");
  $("locked-laptop").hidden = phone;
  $("pair").hidden = !phone;
  $("locked").hidden = false;
  $("prompt").hidden = true;
  connected(false);
  if (phone) $("pair-code").focus();
}

// Known but not unlocked (W13): after eight idle hours or a restart. The token stays, because the
// phone can still hand things in; the rest waits for a fingerprint, or a code from the laptop.
async function lockedUntilUnlocked(why) {
  if (state.lockedShown) return;
  state.lockedShown = true;
  $("locked-why").textContent = why || "Unlock this phone.";
  $("locked-laptop").hidden = true;
  $("pair").hidden = false;
  $("locked").hidden = false;
  $("prompt").hidden = true;
  connected(false);
  const unlock = $("unlock");
  unlock.hidden = true;
  const level = await get("/api/remote/level");
  if (level.ok && level.body.fingerprint) {
    unlock.hidden = false;
    unlock.onclick = async () => {
      const proved = await fingerprint("unlock");
      if (!proved.ok) { $("locked-why").textContent = proved.why || "That did not unlock it."; return; }
      state.lockedShown = false;
      $("locked").hidden = true;
      $("prompt").hidden = false;
      begin();
    };
  }
}

function connected(yes, words) {
  const dot = $("link-dot");
  dot.classList.toggle("on", yes);
  dot.title = yes ? (state.remote ? "connected to vesper on your laptop" : "connected to vesper on this machine") : "not connected";
  for (const said of [$("link-state"), $("convo-link")]) { // the bar's, and the workbench header's
    if (said) { said.textContent = yes ? "Connected" : "Not connected"; said.classList.toggle("on", yes); }
  }
  phoneHeader(yes); // shell.js: the phone's own words for the laptop's state
  streamState(yes); // shell.js: a task still going says "Disconnected", then gets its state back
  if (!yes && words) $("hint").textContent = words;
}

async function listen() {
  while (state.token) {
    try {
      // Where this page got to: the server replays what a sleeping phone missed (W13).
      const after = state.place === undefined ? "" : `?after=${state.place}`;
      const reply = await fetch(`/api/events${after}`, { headers: { "X-Vesper-Token": state.token } });
      if (reply.status === 401) return lock((await reply.json().catch(() => ({}))).error);
      if (reply.status === 423) return lockedUntilUnlocked((await reply.json().catch(() => ({}))).error);
      if (!reply.ok || !reply.body) throw new Error(`status ${reply.status}`);
      const reader = reply.body.getReader();
      const decoder = new TextDecoder();
      let held = "";
      state.retry = 1000;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        held += decoder.decode(value, { stream: true });
        let cut;
        while ((cut = held.indexOf("\n")) >= 0) {
          const line = held.slice(0, cut);
          held = held.slice(cut + 1);
          if (line.trim()) dispatch(JSON.parse(line));
        }
      }
    } catch (_) { /* reconnect below */ }
    if (!state.token) return;
    connected(false, "Not connected to vesper ui: trying again…");
    await new Promise((resolve) => setTimeout(resolve, state.retry));
    state.retry = Math.min(state.retry * 2, 8000);
  }
}

// ------------------------------------------------------------------ events
const HANDLERS = {
  hello: (e) => {
    if (state.place === undefined) state.place = e.place;
    state.info = e;
    state.remote = Boolean(e.remote); // the paired phone: the laptop's own calls refused
    showInfo();
    connected(true);
    if (!state.remote) wirePresence(); // the corner orb hides while this page is in front
    if (!state.remote) wireVoice(); // voice.js: the microphone button, when voice can run here
    else wireTalk(); // talk.js: the phone's push-to-talk, while the owner allows it at the laptop
    if (state.remote) get("/api/remote/level").then((r) => { // a yes here asks for the fingerprint
      if (r.ok) { state.fingerprint = Boolean(r.body.fingerprint); phoneHeader(true); }
    });
    if (!state.greeted) { state.greeted = true; openingView(); } // today.js: Today if a question waits
    else reconcileQuestions(); // after a reconnect: questions closed while away are put away
  },
  ping: () => {},
  request: (e) => { const turn = turnFor(e.rid); fillSaid(turn, e.text, e.entry, e.options, e.attached); },
  text: (e) => { const turn = turnFor(e.rid); turn.card.hidden = false; turn.answer.textContent += e.piece; scrollDown(); },
  console: (e) => {
    if (!e.rid) return; // a command's own output (undo): shown by its question and its notice
    const turn = turnFor(e.rid);
    turn.card.hidden = false;
    turn.console.hidden = false;
    turn.console.textContent += e.text;
  },
  progress: (e) => showProgress(turnFor(e.rid), e), // W04: a plan's steps, as they happen
  result: (e) => showResult(turnFor(e.rid), e),
  question: (e) => ask(e),
  question_closed: (e) => closeQuestion(e.id),
  attach_state: (e) => attachState(e), // api/reading.py: what an attached file holds
  continuing: (e) => showContinuing(e), // history.js: an old conversation picked up
  inbox: (e) => { if (e.ready) toast("Inbox", "Something you captured can run now: the menu's Inbox."); },
  notice: (e) => toast(e.title, e.body),
  reminder: (e) => reminderNotice(e), // core/alarms.py: a reminder fell due
  briefing: (e) => stickyNotice("Good morning", e.text), // core/alarms.py: the briefing's time
  calendar: (e) => stickyNotice(e.title, e.body), // core/alarms.py: an event is near
  alert: (e) => stickyNotice(e.title, e.body), // core/alarms.py: a Kaggle run ended (2026-10-16)
};

function dispatch(event) {
  if (event.seq) state.place = event.seq;
  const handle = HANDLERS[event.type];
  if (handle) handle(event);
  if (window.vesperOrb) window.vesperOrb.seen(event); // orb.js: what vesper is doing, on the orb
}

function showInfo() {
  const info = state.info;
  const parts = [];
  if (info.capabilities) parts.push(`${info.capabilities} capabilities`);
  parts.push(info.models ? "models ready" : "no model key: local work only");
  $("status").textContent = parts.join(" · ");
  $("words").title = info.cwd ? `A file named without its folder is looked for in ${info.cwd}` : "";
}

// ------------------------------------------------------------------ turns
function turnFor(rid) {
  let turn = state.turns.get(rid);
  if (turn) return turn;
  const node = el("article", "turn busy");
  node.dataset.rid = rid;
  turn = {
    node,
    said: el("div", "said"),
    card: el("section", "answer-card"), // the mockup's card: levels, the outcome, its footer
    answer: el("div", "answer"),
    console: el("pre", "console"),
    result: el("div", "result"),
    meta: el("footer", "meta"),
  };
  turn.console.hidden = true;
  turn.card.setAttribute("aria-label", "vesper's answer");
  turn.cardHead = el("div", "card-top");
  turn.stateEl = el("span", "task-state");
  turn.cardHead.append(turn.stateEl);
  add(turn.card, turn.cardHead, turn.answer, turn.console, turn.result, turn.meta);
  setTaskState(turn, "running"); // shell.js: until the server says how it ended
  add(node, turn.said, turn.card);
  state.turns.set(rid, turn);
  $("transcript").append(node);
  scrollDown();
  mood();
  return turn;
}

function fillSaid(turn, text, entry, options, attached) {
  if (turn.said.childElementCount) return;
  // A request typed on the paired phone shows on the laptop's page as the phone's (api/remote.py),
  // and one said into it (api/talk.py) as said there.
  const who = entry === "ui_voice" ? "You said"
    : entry === "ui_remote_voice" ? (state.remote ? "You said" : "Said on your phone")
      : entry === "ui_remote" && !state.remote ? "Your phone" : "You";
  const when = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  add(turn.said, el("span", "who", `${who}, ${when}`), el("span", "words", text));
  for (const [name, value] of Object.entries(options || {})) {
    const label = { dry_run: "dry run", fresh: "fresh", offline: "offline", ask: "asked a model directly", deliver_to: `copy into ${value}`, model: `your pick: ${modelName(value)}` }[name];
    if (label) add(turn.said, el("span", "chip", label));
  }
  const files = (attached || []).map((f) => (typeof f === "string" ? { name: f } : f));
  if (files.length) {
    const row = el("div", "said-files");
    for (const f of files) {
      add(row, add(el("span", "chip file"), el("span", "kind", (f.name.split(".").pop() || "").toUpperCase()),
        el("span", null, f.name), f.pages ? el("span", "pages", `${f.pages} page${f.pages === 1 ? "" : "s"}`) : null));
    }
    turn.said.append(row);
  }
  noteRequest(text, files.map((f) => f.name)); // workbench.js: the conversation's title and files
}

// The sky (spiral.js) brightens and turns a little faster while vesper is working on something.
function mood() {
  const working = document.querySelector(".turn.busy") !== null;
  if (window.vesperSky) window.vesperSky.energy(working ? 1 : 0);
}

function scrollDown() {
  const main = $("transcript");
  main.scrollTop = main.scrollHeight;
}

// A composite's or a plan's steps, each a confirmed fact from the runner (W04 item 7): the line is
// the terminal's own (cli/request.describe_progress). Stop asks the runner to end before the next
// step; a step already changing a file is never cut off half way.
function showProgress(turn, e) {
  if (!turn.steps) {
    turn.steps = new Map();
    turn.stepList = el("ol", "steps");
    turn.stop = button("stop after this step", "link", () => stopRequest(turn));
    turn.card.hidden = false;
    turn.result.parentNode.insertBefore(turn.stepList, turn.result);
    turn.result.parentNode.insertBefore(turn.stop, turn.result);
  }
  let item = turn.steps.get(e.step);
  if (!item) {
    item = el("li", "step");
    turn.steps.set(e.step, item);
    turn.stepList.append(item);
  }
  item.textContent = e.line;
  item.className = `step state-${e.state}`;
  if (turn.state === "running" || turn.state === "disconnected") setTaskState(turn, "running", e.line);
  scrollDown();
}

async function stopRequest(turn) {
  turn.stop.disabled = true;
  turn.stop.textContent = "stopping after this step";
  setTaskState(turn, "stopping", "the step in flight may still finish");
  const r = await call("/api/request/stop", { rid: turn.node.dataset.rid });
  if (!r.ok) { toast("Not stopped", r.body.error); turn.stop.remove(); }
}

function showResult(turn, view) {
  if (turn.stop) turn.stop.remove(); // the request has ended: nothing left to stop
  turn.node.classList.remove("busy");
  mood();
  turn.node.classList.add(`kind-${view.kind || "done"}`);
  setTaskState(turn, stateOfView(view)); // shell.js: how it ended, as the server said
  if (view.trace) turn.node.dataset.trace = view.trace; // a citation chip opens its passage
  if (view.trace) { // the answer's own words, for the passage panel's "Supports" (evidence.js)
    const field = (view.fields || []).find((f) => f.name === "answer");
    state.answerText = state.answerText || {};
    state.answerText[view.trace] = view.text || (field && field.value) || turn.answer.textContent || "";
  }
  if (view.evidence && view.evidence.passages) turn.node.dataset.passages = "1";
  // An answer from cited passages: its Outcome is the answer alone (the compact board); the
  // passages, the checks and how much was read are its Evidence.
  if (view.evidence && view.evidence.rows && view.evidence.sources) turn.node.classList.add("cited");
  const render = KINDS[view.kind] || KINDS.done;
  add(turn.result, ...[].concat(render(view, turn)));
  githubEnded(turn.node.dataset.rid, view); // github.js: a request its buttons sent has ended
  // A model's answer that ended with a picture (canvas.js; checked on the server): drawn beside
  // the words that streamed; one that did not check out is said in a line.
  if (view.canvas) add(turn.result, renderCanvas(view.canvas));
  else if (view.canvas_note) add(turn.result, el("p", "note", view.canvas_note));
  // A model's streamed answer, now complete, is drawn with its formatting (rich.js); while it
  // streamed it was plain text, so a half-written table or list never jumps about.
  if (turn.answer.textContent && !turn.answer.classList.contains("rich")) {
    const streamed = turn.answer.textContent;
    turn.answer.replaceChildren(renderRich(streamed));
    turn.answer.classList.add("rich");
  }
  linkCitations(turn.node);
  const meta = [];
  if (view.footer) meta.push(view.footer);
  if (view.short) meta.push(`trace ${view.short}`);
  turn.meta.textContent = meta.join(" · ");
  turnActions(turn, view); // views.js: why, good, bad, undo
  turnLevels(turn, view); // evidence.js: Outcome, Evidence, Receipt
  noteResult(turn, view); // workbench.js: Evidence, Files, Changes beside the conversation
  refreshRailRecent(); // menu.js: the rail's recent conversations
  scrollDown();
}

// One renderer per way a request can end, with the terminal's words (api/present.py).
const KINDS = {
  reply: (v) => el("p", "reply", v.text),
  // A model's answer, and the files it rests on when it came from yours (api/present: "sources")
  answer: (v, turn) => [turn.answer.textContent ? null : add(el("div", "answer rich"), renderRich(v.text || "")),
    ...(v.fields ? success(v) : [])],
  unmet: (v) => [
    el("p", "headline", v.headline),
    el("p", "detail", v.detail),
    v.candidates && v.candidates.length ? el("p", "sub", "The closest things it does:") : null,
    candidates(v.candidates),
    el("p", "note", v.note),
  ],
  ambiguous: (v) => [el("p", "headline", v.headline), candidates(v.candidates), el("p", "detail", v.detail)],
  queued: (v) => [el("p", "headline", v.headline), el("p", "detail", v.detail)],
  question: (v) => [
    el("p", "headline", v.headline),
    v.problems ? list(v.problems, (p) => el("span", null, p)) : null,
    using(v.using),
    v.detail ? el("p", "detail", v.detail) : null,
  ],
  blocked: (v) => [
    el("p", "headline", v.headline),
    el("p", "detail", v.detail),
    v.sends && v.sends.length ? el("p", "sub", "It would have sent:") : null,
    v.sends && v.sends.length ? list(v.sends, (s) => el("span", null, s)) : null,
  ],
  dry_run: (v) => [el("p", "headline", v.headline), using(v.using), v.gate ? gateView(v.gate) : null,
    v.detail ? el("p", "detail", v.detail) : null],
  declined: (v) => [
    el("p", "headline", v.headline),
    v.detail ? el("p", "detail", v.detail) : null,
    // Typed on the paired phone, what always asks is declined too: the offer is the laptop's.
    v.retype && !state.remote ? retypeButton(v.retype) : null,
  ],
  nothing: (v) => el("p", "headline", v.headline),
  cancelled: (v) => el("p", "headline", v.headline),
  failed: (v) => [el("p", "headline", v.headline), ...(v.fields ? success(v) : [])],
  // A detail on a done view says what of the request was not achieved (W01): never shown green.
  done: (v) => [el("p", v.detail ? "headline short" : "headline", v.headline),
    v.detail ? el("p", "detail", v.detail) : null, ...success(v)],
};

function candidates(items) {
  if (!items || !items.length) return null;
  return list(items, (c) => [el("code", null, c.id), el("span", "score", c.score.toFixed(2)), el("span", "desc", c.description)]);
}

function using(notes) {
  if (!notes || !notes.length) return null;
  return add(el("div", "using"), el("p", "sub", "Using:"), list(notes, (n) => el("span", null, n)));
}

function retypeButton(words) {
  const button = el("button", "secondary", "Put these words in the box, to send them typed");
  button.type = "button";
  button.addEventListener("click", () => { $("words").value = words; autosize(); $("words").focus(); });
  return button;
}

function success(view) {
  const parts = [];
  for (const ref of view.references || []) parts.push(el("p", "sub", `from your session: ${ref}`));
  if (view.files && view.files.length) {
    parts.push(list(view.files, (path) => [el("code", "path", path), copyButton(path)]));
  }
  const plain = [];
  for (const field of view.fields || []) {
    if (field.display) {
      const render = DISPLAYS[field.display];
      if (render) {
        const section = add(el("section", `field display-${field.display}`), ...[].concat(render(field)));
        section.dataset.field = field.name;
        parts.push(section);
      }
    } else {
      plain.push(field);
    }
  }
  if (plain.length) {
    const dl = el("dl", "plain");
    for (const field of plain) add(dl, el("dt", null, field.name), el("dd", null, short(field.value)));
    parts.splice(view.files && view.files.length ? 1 : 0, 0, dl);
  }
  if (view.copies) {
    parts.push(el("p", "sub", `Copied into ${view.copies.folder}:`));
    parts.push(list(view.copies.names, (c) => el("span", null, c.name + (c.renamed ? "  (renamed: that name was taken)" : ""))));
    parts.push(el("p", "note", view.copies.undo));
  }
  return parts;
}

function titled(title, body) {
  return [el("h3", null, title), body];
}

function inBase(field) {
  return field.base ? el("p", "base", `in ${field.base}`) : null;
}

// One renderer per `display` value an output schema may declare (capabilities/spec.SCHEMA_DISPLAYS).
const DISPLAYS = {
  canvas: (f) => (f.value ? renderCanvas(f.value) : el("p", "note", f.note || "The picture was not drawn.")),
  results: (f) => (f.value.length
    ? titled(`Found ${f.value.length}:`, list(f.value, (r) => [link(r.url, r.title), r.detail ? el("small", null, r.detail) : null]))
    : el("p", "sub", "Nothing found.")),
  paragraph: (f) => add(el("div", "paragraph rich"), renderRich(f.value)),
  sources: (f) => titled(f.label || "From the file:", list(f.value, (line) => el("span", "source", line))),
  statements: (f) => titled("What is true on this machine:",
    list(f.value, (s) => el("span", null, typeof s === "object" && s ? s.statement : s))),
  commands: (f) => titled("What would fix it (nothing here has been run):",
    list(f.value, (c) => [el("code", "command", c), copyButton(String(c))])),
  // What can be said next (2026-11-27: "merge pr 135" as a button): each asks its words as a
  // request, exactly as typing them, so the gate asks before anything changes; words the person
  // finishes ("comment on pr 7: ...") are put in the box instead.
  asks: (f) => [el("h3", null, "You can say next:"),
    add(el("div", "asks"), ...f.value.map((words) => askChip(String(words))))],
  changes: (f) => [el("h3", null, `Changed (${f.value.length}; vesper undo puts them back):`), inBase(f),
    list(f.value, (c) => el("span", null, c))],
  skipped: (f) => titled(`Not changed (${f.value.length}):`,
    list(f.value, (s) => el("span", null, `${s.target}: ${s.reason}`))),
  hidden: () => null,
  files: (f) => [el("h3", null, `Files named like it (${f.value.length}):`), inBase(f),
    list(f.value, (p) => [el("code", "path", p), copyButton(f.base ? `${f.base}\\${p}` : p)])],
  lines: (f) => [el("h3", null, `Lines that mention it (${f.value.length}):`), inBase(f),
    list(f.value, (l) => [el("code", "path", l.where), el("span", "line", l.text)])],
  sections: (f) => titled(`Sections (${f.value.length}):`, list(f.value, (s) => {
    const item = el("span", `level-${Math.min(Number(s.level) || 1, 4)}`, s.title);
    return [item, el("small", null, `page ${s.page}, ${s.words} words`)];
  })),
  opened: (f) => titled(`Opened (${f.value.length}; close the program yourself to take it back):`,
    list(f.value, (o) => el("span", null, `${o.target}${o.via ? ` with ${o.via}` : ""}`))),
  grid: (f) => {
    const table = el("table", "grid");
    for (const row of f.value) add(table, add(el("tr"), ...row.map((cell) => el("td", null, cell))));
    return add(el("div", "scroll"), table);
  },
  posted: (f) => titled(`Posted publicly (${f.value.length}; vesper cannot take a post back: delete it on Bluesky, and it may already have been seen):`,
    list(f.value, (p) => [link(p.url), el("p", null, p.text)])),
  acted: (f) => titled(`Done in the app (${f.value.length}; nothing on disk changed, and vesper cannot take this back):`,
    list(f.value, (a) => el("span", null, `${a.action} '${a.target}' in ${a.where} (${a.how})`))),
  events: (f) => (f.value.length
    ? titled(`${f.value.length} on the calendar:`, list(f.value, (e) => el("span", null,
      `${e.day}  ${e.when}  ${e.title}${e.location ? `  (${e.location})` : ""}`)))
    : el("p", "sub", "Nothing on the calendar.")),
  reminders: (f) => (f.value.length
    ? titled(`Reminders (${f.value.length}):`, list(f.value, (r) => el("span", null,
      `${r.id}. ${r.text}${r.due ? `  (due ${r.due}${r.overdue ? ", overdue" : ""})` : ""}`
      + `${r.status !== "open" ? `  [${r.status}]` : ""}`)))
    : el("p", "sub", "No reminders.")),
  commitments: (f) => (f.value.length
    ? titled(`Commitments (${f.value.length}):`, list(f.value, (c) => [
      el("span", null,
        `${c.id}. ${c.text}${c.due ? `  (due ${c.due}${c.overdue ? ", overdue" : ""})` : ""}`
        + `${c.status !== "open" ? `  [${c.status}]` : ""}`),
      ...(c.detail ? [el("p", "sub", c.detail)] : [])]))
    : el("p", "sub", "No commitments.")),
};

// ------------------------------------------------------------------ the gate and other questions
function gateView(gate) {
  const box = el("div", "gate");
  add(box, el("p", "gate-head", gate.headline));
  if (gate.reasons.length) add(box, list(gate.reasons, (r) => el("span", null, r)));
  const table = el("table", "plan");
  for (const [label, text] of gate.rows) {
    // the code a step will run (D2): whole, its lines and indentation kept
    const cell = label === "code" ? add(el("td"), el("pre", "gate-code", text)) : el("td", null, text);
    add(table, add(el("tr"), el("th", null, label), cell));
  }
  add(box, table);
  if (gate.always) add(box, el("p", "always", "This always asks: nothing can pre-approve it."));
  return box;
}

function ask(question) {
  if (state.asked.some((q) => q.id === question.id) || (state.showing && state.showing.id === question.id)) return;
  state.asked.push(question);
  if (!state.showing) nextQuestion();
  updateNeeds(); // today.js: the bar's count
}

// The question's place (2026-11-15, the mockups' approval card): in the conversation, right under
// the request it is about, when that request is on this page; else over the page, as before.
// While a page is open (the GitHub tab sends its buttons' words as requests), the conversation is
// hidden, so the question is shown over the page (2026-11-27); it moves back under its request
// when the page closes (shell.js closePage).
function placeSheet(q) {
  const sheet = $("sheet");
  const paged = document.body.classList.contains("paged");
  const turn = q && q.rid && !paged ? state.turns.get(q.rid) : null;
  if (turn) {
    turn.node.insertBefore(sheet, turn.card);
    setTaskState(turn, "asking");
    sheet.classList.add("inline");
    sheet.setAttribute("role", "region");
    sheet.removeAttribute("aria-modal");
    sheet.setAttribute("aria-label", "vesper asks");
  } else {
    if (sheet.parentNode !== document.body) document.body.append(sheet);
    sheet.classList.remove("inline");
    sheet.setAttribute("role", "dialog");
    sheet.setAttribute("aria-modal", "true");
  }
  document.body.classList.toggle("asking-inline", Boolean(turn));
}

// The approval card: one plain question (api/present.approval_title), the first rows (what runs,
// what it writes, sends, opens or does, the way back), when it was asked; every other line of
// the gate under "Show every detail". Only an explicit Go ahead approves.
function approvalCard(sheet, q) {
  const gate = q.gate;
  const head = el("div", "card-head");
  add(head, el("h2", null, gate.title || gate.headline), el("span", "needs", "Needs your answer"));
  sheet.append(head);
  if (q.heard) add(sheet, el("p", "heard", `I heard: “${q.heard}”`));
  const rows = el("dl", "facts approval");
  for (const [label, text] of gate.summary || []) add(rows, el("dt", null, label), el("dd", null, text));
  const asked = new Date((q.at || Date.now() / 1000) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  add(rows, el("dt", null, "Asked"), el("dd", null, `${asked}; a changed plan ends this question and asks again`));
  sheet.append(rows);
  const detail = gateView(gate);
  detail.hidden = Boolean(gate.summary);
  sheet.append(detail);
  if (gate.always) add(sheet, el("p", "always", "This always asks: nothing can pre-approve it."));
  return detail;
}

function nextQuestion() {
  const sheet = $("sheet");
  sheet.replaceChildren();
  state.showing = state.asked.shift() || null;
  document.body.classList.toggle("asking", Boolean(state.showing));
  updateNeeds();
  placeSheet(state.showing);
  if (!state.showing) { sheet.hidden = true; return; }
  const q = state.showing;
  const buttons = el("div", "buttons");
  let safe;
  if (q.kind === "confirm") {
    const detail = approvalCard(sheet, q);
    const yes = q.gate.yes || "Go ahead";
    safe = button(q.gate.no || "No", "secondary", () => answer(q, false));
    if (state.remote && q.always) {
      // What always asks is confirmed on the laptop only (api/remote.py): no from here, or leave it.
      add(sheet, el("p", "note", "This can't be taken back, so only the laptop can say yes. From here you can say no, or leave it waiting."));
      add(buttons, safe, button("Leave it for the laptop", "secondary", () => leaveQuestion(q)));
    } else {
      // On a phone with a fingerprint enrolled, the yes asks for it (answered(), W13): said.
      add(buttons, safe, button(state.remote && state.fingerprint ? `${yes}, with fingerprint` : yes, "primary", () => answer(q, true)));
    }
    if (detail.hidden) {
      const more = button("Show every detail", "link", () => {
        detail.hidden = !detail.hidden;
        more.textContent = detail.hidden ? "Show every detail" : "Hide the detail";
      });
      buttons.append(more);
    }
  } else if (q.kind === "choose") {
    add(sheet, el("h2", null, "vesper asks"));
    add(sheet, el("p", null, "That could mean more than one thing:"));
    q.candidates.forEach((c, i) => add(buttons, button(`${c.id}  (${c.score.toFixed(2)})`, "choice", () => answer(q, i), c.description)));
    safe = button("None of these", "secondary", () => answer(q, null));
    add(buttons, safe);
  } else if (q.kind === "compare") {
    add(sheet, el("h2", null, "vesper asks"));
    // Blind, in random order, as `vesper compare` shows them: who said what comes after the pick.
    add(sheet, el("p", null, "Which answer is better? (Who said which is shown after you pick.)"),
      el("pre", "text", (q.answers || "").trim()));
    for (const letter of q.letters || []) add(buttons, button(letter, "primary", () => answer(q, letter)));
    add(buttons, button("About the same", "secondary", () => answer(q, "T")));
    safe = button("Skip", "secondary", () => answer(q, ""));
    add(buttons, safe);
  } else if (q.kind === "undo") {
    add(sheet, add(el("div", "card-head"), el("h2", null, "Undo these changes?"), el("span", "needs", "Needs your answer")),
      el("pre", "text", q.plan || ""));
    safe = button("No", "secondary", () => answer(q, false));
    add(buttons, safe, button("Undo these changes", "primary", () => answer(q, true)));
  } else {
    add(sheet, el("h2", null, "vesper asks"));
    safe = button("No", "secondary", () => answer(q, false));
    add(sheet, el("p", null, q.text || ""), buttons);
    add(buttons, safe, button("Yes", "primary", () => answer(q, true)));
  }
  add(sheet, buttons);
  sheet.hidden = false;
  if (sheet.classList.contains("inline")) sheet.scrollIntoView({ block: "nearest", behavior: "smooth" });
  if (safe) {
    safe.classList.add("safe"); // on a phone it goes last, nearest the thumb (style.css)
    safe.focus(); // the safe answer has the focus, as the terminal's [y/N] does
  }
}

// One thing the person can say next, as a button: sent as typed, or left in the box to finish.
function askChip(words) {
  const unfinished = /(?:\.\.\.|…)\s*$/.test(words);
  const shown = words.replace(/\s*(?:\.\.\.|…)\s*$/, "").trim();
  return button(unfinished ? `${shown} …` : shown, "ask-chip", () => {
    const box = $("words");
    box.value = unfinished ? `${shown} ` : shown;
    autosize();
    if (unfinished) { box.focus(); return; }
    $("prompt").requestSubmit(); // the typed request's own path: the gate asks as ever
  }, unfinished ? "Puts it in the box for you to finish" : "Asks it, as typing it does");
}

function button(text, cls, onClick, title) {
  const b = el("button", cls, text);
  b.type = "button";
  if (title) b.title = title;
  b.addEventListener("click", onClick);
  return b;
}

// With a fingerprint enrolled, a phone's go-ahead needs it, for exactly this question (W13).
async function answered(question, value) {
  const first = await call("/api/answer", { id: question.id, value });
  if (first.status !== 403 || !first.body.stepup) return first;
  const proved = await fingerprint("answer", question.id);
  if (!proved.ok) return { ok: false, status: 403, body: { error: proved.why || "Your fingerprint did not check out." } };
  return call("/api/answer", { id: question.id, value });
}

async function answer(question, value) {
  if (!state.showing || state.showing.id !== question.id) return;
  const asked = question.rid ? state.turns.get(question.rid) : null;
  if (asked && asked.state === "asking") setTaskState(asked, "running");
  state.answeredHere = question.id; // its closing is this page's own answer, not another screen's
  state.showing = null;
  const sent = await answered(question, value);
  if (!sent.ok && sent.body.error) toast("Not sent", sent.body.error);
  nextQuestion();
}

// Put away on this page only: the question still waits on the laptop's.
function leaveQuestion(question) {
  if (!state.showing || state.showing.id !== question.id) return;
  state.showing = null;
  nextQuestion();
}

// After a reconnect (2026-11-15, the plan's section 13): the server's list of open questions is
// the truth. A question this page still holds that the server has closed (answered elsewhere, or
// ended while the stream was down and its closing fell out of the replay) is put away; one the
// server still asks that this page never saw is shown. Nothing is answered for the owner.
async function reconcileQuestions() {
  const tasks = await get("/api/tasks");
  if (!tasks.ok) return;
  const open = new Map((tasks.body.questions || []).map((q) => [q.id, q]));
  const held = [...state.asked.map((q) => q.id), ...(state.showing ? [state.showing.id] : [])];
  for (const id of held) if (!open.has(id)) closeQuestion(id);
  for (const [id, q] of open) if (!held.includes(id)) ask(q);
}

// The server closed a question: answered here, answered on another screen (the corner pill, the
// paired phone, another tab: the first answer wins, api/events.py), or no longer asked. A
// question this page was showing that it did not answer says so, rather than vanishing.
function closeQuestion(id) {
  const waiting = state.asked.some((q) => q.id === id);
  state.asked = state.asked.filter((q) => q.id !== id);
  if (state.showing && state.showing.id === id) {
    state.showing = null;
    nextQuestion();
    if (state.answeredHere !== id) toast("Answered elsewhere", "That question was answered on another screen, or is no longer asked.");
  } else if (waiting && state.answeredHere !== id) {
    toast("Answered elsewhere", "A question waiting here was answered on another screen.");
  }
  updateNeeds();
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && state.showing) {
    event.preventDefault(); // this Escape is the question's, not the drawer's
    const q = state.showing;
    // Escape is always the safe answer: none of these, skip the pick, or No.
    answer(q, q.kind === "choose" ? null : q.kind === "compare" ? "" : false);
  }
});

// ------------------------------------------------------------------ the prompt
function autosize() {
  const words = $("words");
  words.style.height = "auto";
  words.style.height = `${Math.min(words.scrollHeight, 240)}px`;
  composerAction();
}

// The one place at the end of the box's row (2026-11-22, the owner: as Claude's and ChatGPT's
// boxes work): the voice button while there is nothing to send, the send arrow once there are
// words or files. Without a microphone (voice not set up) the arrow is always there. A
// microphone that is listening stays in view even while words are typed, so it can be stopped.
function composerAction() {
  const box = document.querySelector(".box");
  if (!box) return;
  const typed = Boolean($("words").value.trim()) || state.attach.files.length > 0 || state.attach.pending > 0;
  box.classList.toggle("typed", typed);
  box.classList.toggle("voiced", !$("mic").hidden);
}

function wireComposer() {
  // voice.js and talk.js show or hide the microphone once they know whether voice runs here
  new MutationObserver(composerAction).observe($("mic"), { attributes: true, attributeFilter: ["hidden"] });
  composerAction();
}

// ------------------------------------------------------------------ files for a request
// (2026-11-15, documents/ui-next-level-plan.md section 3.) A browser gives a page a file's bytes,
// never its path, so each file is posted to 127.0.0.1 and kept there for the next request
// (memory/uploads.py), which names it in its words (core/attachwords.py). Nothing here reads a
// file the person did not choose, drop or paste, and nothing is sent anywhere but this machine.
const ATTACH_MAX = 25_000_000;
const ATTACH_FILES = 10;

function sizeWords(bytes) {
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1_000_000) return `${Math.round(bytes / 1000)} KB`;
  return `${(bytes / 1_000_000).toFixed(1)} MB`;
}

async function postFile(file) {
  const query = new URLSearchParams({ name: file.name });
  if (state.attach.batch) query.set("batch", state.attach.batch);
  try {
    const reply = await fetch(`/api/attach?${query}`, {
      method: "POST",
      headers: { "X-Vesper-Token": state.token, "Content-Type": "application/octet-stream" },
      body: file,
    });
    const data = await reply.json().catch(() => ({}));
    if (reply.status === 401) lock(data.error);
    if (reply.status === 423) lockedUntilUnlocked(data.error);
    return { ok: reply.ok, body: data };
  } catch (error) {
    return { ok: false, body: { error: "vesper ui is not answering: is it still running?" } };
  }
}

async function attachFiles(files) {
  for (const file of files) {
    if (state.attach.files.length + state.attach.pending >= ATTACH_FILES) {
      toast("Not added", `one request takes at most ${ATTACH_FILES} files`);
      return;
    }
    if (file.size > ATTACH_MAX) {
      state.attach.failed.push({ name: file.name, why: `over ${ATTACH_MAX / 1_000_000} MB` });
      showAttachments();
      continue;
    }
    state.attach.pending += 1;
    showAttachments();
    // One at a time: the first file's answer names the batch the rest join.
    const reply = await postFile(file);
    state.attach.pending -= 1;
    if (reply.ok) {
      state.attach.batch = reply.body.batch;
      state.attach.files.push(reply.body);
    } else {
      // Kept in view with its reason until removed, never sent (the plan's per-file failure)
      state.attach.failed.push({ name: file.name, why: reply.body.error || "it could not be added" });
    }
    showAttachments();
  }
  $("words").focus();
}

async function detach(file) {
  state.attach.files = state.attach.files.filter((f) => f !== file);
  showAttachments();
  await call("/api/attach/remove", { batch: file.batch, name: file.name });
}

function clearAttachments() {
  state.attach = { batch: null, files: [], pending: 0, failed: [] };
  showAttachments();
}

function showAttachments() {
  const row = $("attached");
  row.replaceChildren();
  for (const file of state.attach.files) {
    const chip = el("span", `attachment ${file.kind || ""}`);
    const close = el("button", "remove", "×");
    close.type = "button";
    close.setAttribute("aria-label", `Remove ${file.name}`);
    close.title = "Remove this file";
    close.addEventListener("click", () => detach(file));
    const reading = readingWords(file);
    chip.classList.add(`state-${file.state || "kept"}`);
    add(chip, el("span", "kind", (file.name.split(".").pop() || "").toUpperCase()),
      el("span", "name", file.name), file.size ? el("span", "size", sizeWords(file.size)) : null,
      el("span", "reading", reading), close);
    chip.title = reading;
    row.append(chip);
  }
  for (const failed of state.attach.failed) {
    const chip = el("span", "attachment failed");
    const close = el("button", "remove", "×");
    close.type = "button";
    close.setAttribute("aria-label", `Remove the note about ${failed.name}`);
    close.addEventListener("click", () => {
      state.attach.failed = state.attach.failed.filter((f) => f !== failed);
      showAttachments();
    });
    add(chip, el("span", "name", failed.name), el("span", "why", `not added: ${failed.why}`), close);
    row.append(chip);
  }
  if (state.attach.pending) {
    row.append(el("span", "attachment adding", state.attach.pending === 1 ? "adding a file…" : `adding ${state.attach.pending} files…`));
  }
  // What a kept file is, said once, truthfully: kept here, not yet read or checked (the gate decides
  // later what may leave this machine; an upload decides nothing).
  if (state.attach.files.length) {
    row.append(el("p", "attached-note", "Kept on this laptop for your next request and read here to say what it holds; what may leave this machine is decided when the request runs."));
  }
  row.hidden = !row.childElementCount;
  const send = $("send");
  const reading = state.attach.files.find((f) => f.state === "reading");
  send.disabled = state.attach.pending > 0 || Boolean(reading);
  send.title = state.attach.pending ? "Waiting for a file to finish adding"
    : reading ? `Waiting for ${reading.name} to finish reading` : "Send (Enter)";
  $("send-why").textContent = state.attach.pending ? "Send waits for a file being added" : reading ? `Send waits for ${reading.name}` : "";
  composerAction();
  keepDraft();
}

// What a file's chip says of it (api/reading.py's states, told as "attach_state" events).
function readingWords(file) {
  if (file.state === "reading") return file.page ? `Reading: page ${file.page} of ${file.of}` : "Reading…";
  if (file.state === "read" || file.state === "partial" || file.state === "unreadable") return file.detail || file.state;
  return file.detail || "Kept on this laptop";
}

function attachState(e) {
  const file = state.attach.files.find((f) => f.batch === e.batch && f.name === e.name);
  if (!file) return; // another screen's file, or one removed since
  Object.assign(file, { state: e.state, page: e.page, of: e.of, detail: e.detail, pages: e.pages });
  showAttachments();
}

// ------------------------------------------------------------------ the box's draft
// Kept by vesper ui in its own memory (GET/POST /api/draft): a reload finds the words and the
// files again; nothing is written to the browser's storage or a disk, and a restart forgets it.
let draftTimer = 0;
function keepDraft() {
  if (!state.draftRead) return; // not before the kept one is read back
  clearTimeout(draftTimer);
  draftTimer = setTimeout(() => {
    call("/api/draft", { words: $("words").value, batch: state.attach.batch || "",
      names: state.attach.files.map((f) => f.name) });
  }, 400);
}

async function restoreDraft() {
  const reply = await get("/api/draft");
  state.draftRead = true;
  if (!reply.ok) return;
  const { words, batch, files } = reply.body;
  if (words && !$("words").value) { $("words").value = words; autosize(); }
  if (batch && files.length && !state.attach.files.length) {
    state.attach.batch = batch;
    state.attach.files = files.map((f) => ({ ...f, kind: kindOf(f.name) }));
    showAttachments();
  }
  if (words || files.length) $("hint").textContent = "Your unsent words and files are back, as you left them.";
}

function kindOf(name) {
  const ext = (name.split(".").pop() || "").toLowerCase();
  return ["png", "jpg", "jpeg", "webp"].includes(ext) ? "image" : ["csv", "tsv", "json", "jsonl", "parquet", "xlsx"].includes(ext) ? "data" : "document";
}

function wireAttachments() {
  const input = $("attach-input");
  $("attach-button").addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    const files = [...input.files];
    input.value = ""; // the same file may be chosen again
    attachFiles(files);
  });
  // Dropped anywhere on the page. Only a drag that carries files is taken: text dragged within
  // the page behaves as it always did.
  const carriesFiles = (event) => event.dataTransfer && [...event.dataTransfer.types].includes("Files");
  let depth = 0;
  document.addEventListener("dragenter", (event) => {
    if (!carriesFiles(event)) return;
    depth += 1;
    document.body.classList.add("dropping");
  });
  document.addEventListener("dragleave", (event) => {
    if (!carriesFiles(event)) return;
    depth = Math.max(0, depth - 1);
    if (!depth) document.body.classList.remove("dropping");
  });
  document.addEventListener("dragover", (event) => {
    if (carriesFiles(event)) event.preventDefault();
  });
  document.addEventListener("drop", (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    depth = 0;
    document.body.classList.remove("dropping");
    attachFiles([...event.dataTransfer.files]);
  });
}

function wirePrompt() {
  const words = $("words");
  words.addEventListener("input", autosize);
  words.addEventListener("input", keepDraft);
  // W02: what is pasted into the box is material, not the person's instruction. The page keeps
  // the pasted text (never reads the clipboard otherwise) and sends what is still in the words
  // with the request (core/provenance.py); the server drops anything no longer there.
  state.pasted = [];
  words.addEventListener("paste", (event) => {
    // A pasted file (a screenshot, a file copied in Explorer) is attached, not typed in.
    const files = event.clipboardData ? [...event.clipboardData.files] : [];
    if (files.length) {
      event.preventDefault();
      attachFiles(files);
      return;
    }
    const text = event.clipboardData ? event.clipboardData.getData("text") : "";
    if (text && text.trim() && state.pasted.length < 20) state.pasted.push(text);
  });
  wireAttachments();
  words.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      $("prompt").requestSubmit();
      return;
    }
    // One key rates the last answer (2026-10-18, views.js rateLast): + or = good, - bad, typed
    // into the empty box, only while nothing is being worked on or asked, so it is never mistaken
    // for the answer still being written or a question's reply.
    const rating = { "+": 1, "=": 1, "-": -1 }[event.key];
    if (rating && !words.value && !event.ctrlKey && !event.altKey && !event.metaKey && !event.isComposing
      && !state.showing && !document.querySelector(".turn.busy") && state.lastTrace) {
      event.preventDefault();
      rateLast(rating, "key");
    }
  });
  $("options-button").addEventListener("click", () => {
    const options = $("options");
    options.hidden = !options.hidden;
    $("options-button").setAttribute("aria-expanded", String(!options.hidden));
  });
  $("prompt").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = words.value.trim();
    const files = state.attach.files;
    if (!text && !files.length) return;
    if (state.attach.pending) {
      $("hint").textContent = "Not sent yet: a file is still being added. Send once its chip shows.";
      return;
    }
    const pasted = state.pasted.filter((span) => text.includes(span.trim()));
    if (text.startsWith(":")) { // the prompt's colon commands, never a request (views.js)
      state.pasted = [];
      words.value = "";
      autosize();
      colonCommand(text);
      return;
    }
    // In the browser's side panel (inpanel.js): the page or selection attached goes with the words,
    // marked as pasted, so what it says can never choose what vesper does without asking.
    const attached = window.vesperPanel ? window.vesperPanel.attach(text) : null;
    if (attached) pasted.push(attached.material);
    const body = {
      text: attached ? attached.text : text,
      dry_run: $("opt-dry-run").checked,
      fresh: $("opt-fresh").checked,
      offline: $("opt-offline").checked,
      out: $("opt-out").value.trim() || null,
      model: state.model || "automatic", // stays until changed: it is always in view
      client_id: onPhone() ? crypto.randomUUID() : undefined, // a retry here runs once (W13)
      pasted,
      attached: files.length ? { batch: state.attach.batch, names: files.map((f) => f.name) } : undefined,
    };
    let reply = await call("/api/request", body);
    if (reply.status === 0 && onPhone()) { // the phone's connection blinked: once more, same name
      await new Promise((resolve) => setTimeout(resolve, 1500));
      reply = await call("/api/request", body);
    }
    if (!reply.ok) {
      toast("Not sent", reply.body.error || `status ${reply.status}`);
      return;
    }
    if (attached) window.vesperPanel.sent();
    fillSaid(turnFor(reply.body.rid), attached ? attached.shown : text, "ui", body.dry_run || body.fresh || body.offline || body.out
      ? { dry_run: body.dry_run, fresh: body.fresh, offline: body.offline, deliver_to: body.out } : {},
    files.map((f) => ({ name: f.name, pages: f.pages })));
    words.value = "";
    state.pasted = []; // the next request's pastes are its own
    clearAttachments(); // sent: the files are the request's now, kept for it on this machine
    keepDraft(); // the server dropped the draft as it took the request; this says so again
    $("opt-dry-run").checked = false; // one request's switches, as a command's flags are
    $("opt-fresh").checked = false;
    $("opt-out").value = "";
    autosize();
  });
  words.focus();
}

// ------------------------------------------------------------------ which model answers
// The picker in the prompt box: "Automatic" (vesper's own order of models, exactly as before the
// picker) or the one model the person picks for what they type or say on this page. A pick
// changes only who writes a model's answer: tools, the gate and what may leave this machine are
// decided as always, and the server says when the pick cannot answer (offline, a personal
// request for a hosted model). The list is the server's (/api/model-choices, from
// core/model_registry.selectable) and is read again whenever the picker is about to be used, so
// a model added to vesper's pins, a key just stored or a lost network shows without a reload.
const MODEL_KEY = "vesper-ui-model";
const AUTOMATIC_TITLE = "Which model answers a question no tool does. Automatic: vesper chooses, as always";

function rememberedModel() {
  try { return sessionStorage.getItem(MODEL_KEY) || "automatic"; } catch (_) { return "automatic"; }
}

function modelName(id) {
  const option = [...$("model").options].find((o) => o.value === id);
  return option ? option.dataset.label || option.textContent : id;
}

function modelOption(choice) {
  const option = el("option", null, choice.available ? choice.label : `${choice.label}: ${choice.why_unavailable}`);
  option.value = choice.id;
  option.dataset.label = choice.label;
  option.disabled = !choice.available;
  const where = choice.where === "local" ? "on this machine, for any request" : `hosted, ${choice.accepts} requests`;
  option.title = choice.available
    ? `${choice.model}: ${where}${choice.status === "candidate" ? " (a candidate: not in vesper's own order)" : ""}`
    : choice.why_unavailable;
  return option;
}

async function loadModels() {
  const reply = await get("/api/model-choices");
  if (!reply.ok || !Array.isArray(reply.body.choices)) return;
  const seen = JSON.stringify(reply.body.choices);
  if (seen === state.modelList) return; // unchanged: an open list is left alone
  state.modelList = seen;
  const automatic = el("option", null, "Automatic");
  automatic.value = "automatic";
  automatic.title = "vesper chooses, as always";
  $("model").replaceChildren(automatic, ...reply.body.choices.map(modelOption));
  const wanted = state.model || rememberedModel();
  const usable = [...$("model").options].some((o) => o.value === wanted && !o.disabled);
  setModel(usable ? wanted : "automatic", !usable && wanted !== "automatic");
}

function setModel(value, tell) {
  const picker = $("model");
  picker.value = value;
  state.model = value;
  try { sessionStorage.setItem(MODEL_KEY, value); } catch (_) { /* memory only */ }
  picker.classList.toggle("picked", value !== "automatic");
  picker.title = value === "automatic" ? AUTOMATIC_TITLE
    : `${modelName(value)} answers what you ask here, and no other model does (tools are unaffected). Pick Automatic to let vesper choose.`;
  // What is said into the laptop's page follows it. The paired phone sends its pick with each
  // request and each press instead (/api/voice/ is the laptop's: it would be refused).
  if (tell && !onPhone()) call("/api/voice/model", { model: value });
}

function wireModels() {
  const picker = $("model");
  picker.title = AUTOMATIC_TITLE;
  picker.addEventListener("pointerenter", loadModels); // fresh before it is clicked
  picker.addEventListener("focus", loadModels);
  picker.addEventListener("change", () => setModel(picker.value, true));
  window.addEventListener("focus", loadModels);
  loadModels().then(() => { if (!onPhone()) call("/api/voice/model", { model: state.model || "automatic" }); });
}

// ------------------------------------------------------------------ notices
function toast(title, body) {
  const note = add(el("div", "toast"), el("strong", null, title), el("p", null, body || ""));
  $("toasts").append(note);
  setTimeout(() => note.remove(), 9000);
}

// A reminder that fell due stays until it is dismissed: it may come while nobody is looking.
// A personal one says only its number (the server never sends its words in the notice).
function reminderNotice(e) {
  const note = add(el("div", "toast reminder"), el("strong", null, e.title), el("p", null, e.body || ""),
    add(el("div", "actions"),
      button("Reminders", "secondary small", () => { VIEWS.reminders.open(); note.remove(); }),
      button("Dismiss", "link", () => note.remove())));
  note.setAttribute("role", "alert");
  $("toasts").append(note);
}

// The morning briefing and a calendar alert (core/alarms.py) stay until dismissed, like a
// reminder. Their words are the voice's: a private event is already "a private event" in them.
function stickyNotice(title, body) {
  const note = add(el("div", "toast reminder"), el("strong", null, title || ""),
    el("p", null, body || ""),
    add(el("div", "actions"), button("Dismiss", "link", () => note.remove())));
  note.setAttribute("role", "status");
  $("toasts").append(note);
}

// start() is called by load.js once every part of the page has run.
