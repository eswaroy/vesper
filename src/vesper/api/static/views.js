"use strict";
// vesper ui: the prompt's colon commands as views (2026-10-04; api/views.py on the server).
// Each one shows what the terminal's own command prints or returns. Loaded after app.js and
// uses its helpers (el, add, list, call, get, toast, state, $).

const VIEWS = {
  today: { title: "Today", open: () => showToday() }, // today.js, 2026-11-15: loaded after this file
  history: { title: "History", open: () => showHistory() }, // history.js, 2026-11-15
  memory: { title: "Memory", open: () => showMemory() }, // spaces.js, 2026-11-15
  library: { title: "Library", open: () => showLibrary() }, // spaces.js
  projects: { title: "Projects", open: () => showProjects() }, // spaces.js
  learning: { title: "Learning", open: () => showLearning() }, // spaces.js
  research: { title: "Research", open: () => showResearch() }, // spaces.js
  github: { title: "GitHub", open: () => showGitHub() }, // github.js, 2026-11-27
  builds: { title: "Builds", open: () => showBuilds() }, // spaces.js
  automation: { title: "Automation", open: () => showAutomation() }, // spaces.js
  accounts: { title: "Accounts and devices", open: () => showAccounts() }, // spaces.js
  undo: { title: "Undo", open: showUndo },
  now: { title: "Now", open: () => showNow() }, // phoneviews.js, W13: loaded after this file
  inbox: { title: "Inbox", open: () => showInbox() },
  agents: { title: "Coding work", open: () => showAgents() },
  jobs: { title: "Jobs", open: showJobs },
  triggers: { title: "Triggers", open: showTriggers },
  briefing: { title: "Briefing", open: () => showText("/api/briefing", "Briefing") },
  models: { title: "Models", open: () => showText("/api/models", "Models") },
  gaps: { title: "Wish list", open: () => showText("/api/gaps", "Wish list") },
  reports: { title: "Reports", open: showReports },
  proofs: { title: "Proofs", open: showProofs },
  nightshift: { title: "Night shift", open: showNight },
  autonomy: { title: "Earned autonomy", open: showAutonomy },
  exposure: { title: "Exposure", open: showExposure },
  truth: { title: "Answers that changed", open: showTruth },
  guard: { title: "Guard", open: showGuard },
  anticipation: { title: "Ready before you ask", open: showAnticipation },
  browser: { title: "Browser", open: showBrowser },
  voices: { title: "Voices", open: () => showVoices() },
  orders: { title: "Standing orders", open: showOrders },
  modes: { title: "Modes", open: showModes },
  places: { title: "Places", open: showPlaces, laptopOnly: true },
  signal: { title: "Signal", open: showSignal },
  telegram: { title: "Telegram", open: showTelegram },
  channels: { title: "Channels", open: showChannels },
  reminders: { title: "Reminders", open: () => showReminders(false) },
  google: { title: "Google", open: showGoogle },
  phone: { title: "Phone", open: showPhone, laptopOnly: true },
  settings: { title: "Settings", open: showSettings },
  help: { title: "Help", open: showHelp },
};

// ------------------------------------------------------------------ the drawer
function drawer(title) {
  $("settings").hidden = true; // one panel at a time
  const box = $("drawer");
  box.replaceChildren();
  const back = el("button", "back", "‹ Menu"); // on a phone a view fills the screen (style.css)
  back.type = "button";
  back.title = "Back to the menu";
  back.addEventListener("click", () => { closeDrawer(); openMenu(); });
  const close = el("button", "close", "×");
  close.type = "button";
  close.title = "Close (Esc)";
  close.addEventListener("click", closeDrawer);
  // A page, as the Today and Memory boards draw one (shell.js): its title large at the top, the
  // bar saying where it is; "‹ Menu" and × are a phone's way back (the bar's is the laptop's).
  add(box, add(el("header", "page-head"), back, el("h1", null, title), close));
  const body = el("div", "drawer-body");
  box.append(body);
  box.hidden = false;
  box.scrollTop = 0;
  box.dataset.view = title; // style.css: the Voices view keeps Midnight's colours in either look
  state.drawer = title;
  openPage(title); // shell.js: the destinations or the breadcrumb, and the page mode
  return body;
}

function closeDrawer() {
  $("drawer").hidden = true;
  $("settings").hidden = true;
  state.drawer = null;
  clearTimeout(state.drawerTimer);
  closePage(); // shell.js: back to the conversation
}

// On a phone a wide table becomes cards (style.css, 2026-10-19): each cell is labelled with its
// column's heading, read from the table's own first row. Run whenever the drawer changes (menu.js).
function labelTables(root) {
  for (const table of root.querySelectorAll("table.rows")) {
    const first = table.rows[0];
    if (!first) continue;
    const heads = [...first.cells].map((cell) => (cell.tagName === "TH" ? cell.textContent : ""));
    for (const row of [...table.rows].slice(1)) {
      [...row.cells].forEach((cell, i) => {
        if (heads[i] && cell.dataset.label !== heads[i]) cell.dataset.label = heads[i];
      });
    }
  }
}

// The views the menu lists here (menu.js, 2026-10-19): every one, except what is the laptop's on
// the paired phone.
function shownViews() {
  const shown = [];
  for (const [name, view] of Object.entries(VIEWS)) {
    if (view.laptopOnly && onPhone()) continue; // pairing phones is the laptop's (app.js)
    shown.push([name, view]);
  }
  return shown;
}

async function showText(path, title) {
  const body = drawer(title);
  body.append(el("p", "sub", "…"));
  const reply = await get(path);
  body.replaceChildren(reply.ok ? el("pre", "text", reply.body.text || "") : el("p", "detail", reply.body.error || "not available"));
  return reply;
}

// ------------------------------------------------------------------ undo
async function showUndo() {
  const body = drawer("Undo");
  const reply = await get("/api/undo");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const ops = reply.body.operations;
  body.replaceChildren();
  if (!ops.length) return body.append(el("p", "sub", "The undo journal is empty."));
  const table = el("table", "rows");
  add(table, add(el("tr"), ...["#", "when", "changes", "undoable", "status", "what", ""].map((h) => el("th", null, h))));
  for (const op of ops) {
    const row = add(el("tr"), el("td", null, op.number), el("td", null, op.when), el("td", null, op.changes),
      el("td", null, op.undoable), el("td", null, op.status), el("td", "what", op.what));
    const cell = el("td");
    if (op.undoable > 0 && op.status !== "reversed") cell.append(button("Undo", "secondary small", () => undo({ number: op.number })));
    table.append(add(row, cell));
  }
  add(body, table, el("p", "note", "Undo shows exactly what it will put back and asks first, as `vesper undo` does."));
}

async function undo(which) {
  const reply = await call("/api/undo", which);
  if (!reply.ok) toast("Not undone", reply.body.error || `status ${reply.status}`);
}

HANDLERS.command_done = (event) => {
  if (event.name === "compare") {
    const body = drawer("Compare");
    body.append(el("pre", "text", (event.text || "").trim()));
    return;
  }
  if (event.name === "undo") {
    const text = (event.text || "").trim();
    toast("Undo", text.split("\n").filter((line) => line && !line.startsWith("Operation") && !line.startsWith("  ")).join(" ") || text);
    if (state.drawer === "Undo") showUndo();
  }
};

// ------------------------------------------------------------------ jobs
async function showJobs() {
  const body = state.drawer === "Jobs" ? $("drawer").querySelector(".drawer-body") : drawer("Jobs");
  const reply = await get("/api/jobs");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const jobs = reply.body.jobs;
  body.replaceChildren();
  if (!jobs.length) {
    body.append(el("p", "sub", "No jobs yet: long work (downloads, clones, indexing) is queued here."));
  } else {
    const table = el("table", "rows");
    add(table, add(el("tr"), ...["job", "state", "progress", "capability", "age", "trace", "note", ""].map((h) => el("th", null, h))));
    for (const job of jobs) {
      const bar = add(el("div", "progress"), el("span"));
      bar.firstChild.style.width = `${Math.max(0, Math.min(100, job.progress || 0))}%`;
      const cell = el("td");
      if (job.state === "pending" || job.state === "running") {
        cell.append(button("Cancel", "secondary small", async () => {
          const r = await call("/api/jobs/cancel", { job: job.id });
          toast("Job", r.ok ? `${job.short}: ${r.body.state}` : r.body.error);
          showJobs();
        }));
      }
      table.append(add(el("tr"), el("td", null, job.short), el("td", null, job.state),
        add(el("td"), bar, el("small", null, job.progress === null ? "" : `${Math.round(job.progress)}%`)),
        el("td", null, job.capability), el("td", null, `${job.age_s} s`), el("td", null, job.trace),
        el("td", "what", job.note), cell));
    }
    body.append(table);
  }
  body.append(el("p", "note", "Read from the job queue itself. Cancel stops a waiting job at once and a running one at its next check."));
  clearTimeout(state.drawerTimer);
  if (jobs.some((j) => j.state === "pending" || j.state === "running")) state.drawerTimer = setTimeout(() => state.drawer === "Jobs" && showJobs(), 2000);
}

// ------------------------------------------------------------------ triggers
async function showTriggers() {
  const body = drawer("Triggers");
  const reply = await get("/api/triggers");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const t = reply.body;
  body.replaceChildren();
  const toggle = button(t.paused ? "Resume every trigger" : "Pause every trigger", t.paused ? "primary" : "secondary", async () => {
    const r = await call("/api/triggers/pause", { paused: !t.paused });
    toast("Triggers", r.ok ? (r.body.paused ? "Paused: nothing fires." : "Resumed.") : r.body.error);
    showTriggers();
  });
  add(body, el("p", t.paused ? "headline warn" : "sub", t.paused ? "PAUSED: nothing fires." : "The kill switch, as the tray's menu has it:"), toggle);
  const table = el("table", "rows");
  add(table, add(el("tr"), ...["trigger", "source", "state", "autonomy", "last run"].map((h) => el("th", null, h))));
  for (const row of t.triggers) {
    table.append(add(el("tr"), el("td", null, row.id), el("td", null, row.source), el("td", null, row.state),
      el("td", null, row.autonomy), el("td", null, row.last ? `${row.last.when} ${row.last.outcome}` : "-")));
  }
  add(body, table, el("p", "note",
    "Enabling, disabling and promoting a trigger stay at a terminal (it is your decision, never easier than typing it):"));
  for (const row of t.triggers) {
    if (row.command) add(body, add(el("p", "command-line"), el("code", "command", row.command), copyButton(row.command)));
  }
  if (t.proposals.length) {
    add(body, el("h3", null, "Waiting for your yes (approve at a terminal):"));
    for (const p of t.proposals) add(body, add(el("p", "command-line"), el("code", "command", p.command), copyButton(p.command)));
  }
}

// ------------------------------------------------------------------ the phone
// The page on the owner's phone, through their own tailnet (api/remote.py). Switching remote
// access on or off is typed at a terminal; pairing a phone is done here, on the laptop, with a
// short code typed on the phone within two minutes.
async function showPhone() {
  const body = drawer("Phone");
  const reply = await get("/api/remote/status");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const s = reply.body;
  body.replaceChildren();
  if (!s.on) {
    const command = "vesper remote on";
    add(body, el("p", "sub", "Remote access is off: this page answers this laptop only."),
      el("p", "note", "To reach it from your phone through your own Tailscale, switch it on at a terminal (your decision, never easier than typing it):"),
      add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
    return;
  }
  add(body, el("p", "sub", `On for ${s.address} (${s.login}). Phones paired in this run: ${s.phones}.`));
  const shown = el("div");
  const pair = button("Pair a phone", "primary", async () => {
    const r = await call("/api/remote/code", {});
    if (!r.ok) return toast("Phone", r.body.error);
    shown.replaceChildren(el("p", "headline code", r.body.code),
      el("p", "note", `On the phone, with Tailscale on, open ${r.body.address} and type it within ${Math.round(r.body.seconds / 60)} minutes. It works once; a new one replaces it.`));
  });
  const unpair = button("Unpair phones", "secondary", async () => {
    const r = await call("/api/remote/forget", {});
    toast("Phone", r.ok ? `${r.body.forgotten} phone(s) unpaired: each pairs again with a new code.` : r.body.error);
    showPhone();
  });
  add(body, add(el("div", "buttons"), pair, unpair), shown,
    el("p", "note", "A phone may say Go ahead to what asks first; what always asks (sending mail, posting, ...) waits for this laptop. Voice stays on the laptop. Switching remote access off is typed: vesper remote off."));
}

// ------------------------------------------------------------------ settings (2026-10-19)
// The page's own switches (Speak replies, Listen for "vesper": in index.html, wired by voice.js)
// and, read-only, what is typed at a terminal, each with the command that changes it
// (api/menu.py). Nothing here changes what vesper does on its own or who can reach it.
async function showSettings() {
  $("drawer").hidden = true;
  clearTimeout(state.drawerTimer);
  $("settings").hidden = false;
  state.drawer = "Settings";
  $("page-switches").hidden = Boolean(state.remote); // the laptop's microphone and voice
  const usable = Boolean(state.info.voice);
  for (const box of [$("opt-speak-also"), $("opt-wake")]) box.disabled = !usable;
  const why = $("page-switches-why");
  why.hidden = usable;
  why.textContent = usable ? "" : `Voice cannot run here: ${state.info.voice_why || "its speech files are missing"}.`;
  $("typed-heading").textContent = state.remote ? "Typed at the laptop" : "Typed at a terminal";
  const rows = $("typed-settings");
  rows.replaceChildren(el("p", "sub", "…"));
  const reply = await get("/api/settings");
  if (!reply.ok) return rows.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  rows.replaceChildren(...reply.body.settings.map(typedSetting));
}

function typedSetting(setting) {
  const row = add(el("div", "typed"), add(el("div", "top"), el("span", "name", setting.name),
    el("span", setting.on ? "state on" : "state", setting.state)));
  if (setting.command) row.append(add(el("p", "command-line"), el("code", "command", setting.command), copyButton(setting.command)));
  return row;
}

// ------------------------------------------------------------------ reports
// vesper cost, usage and metrics, as typed with no options: counts only, never request text.
function showReports() {
  const body = drawer("Reports");
  const out = el("pre", "text", "");
  const row = el("div", "buttons");
  for (const [name, label] of [["cost", "Model spend"], ["usage", "Daily use"], ["metrics", "Tool coverage"],
    ["health", "Set aside"]]) {
    row.append(button(label, "secondary small", async () => {
      out.textContent = "…";
      const reply = await get(`/api/report?name=${name}`);
      out.textContent = reply.ok ? reply.body.text : reply.body.error || "not available";
    }));
  }
  add(body, el("p", "sub", "What `vesper cost`, `vesper usage`, `vesper metrics` and `vesper health --list` print:"), row, out);
}

// ------------------------------------------------------------------ reminders (2026-10-09)
// `vesper reminders [--all]`: overdue and due first. Done, cancel and reopen are reversible and
// ask nothing, as the terminal's commands; deleting one for good stays a command to type.
async function showReminders(every) {
  const body = state.drawer === "Reminders" ? $("drawer").querySelector(".drawer-body") : drawer("Reminders");
  const reply = await get(`/api/reminders${every ? "?all=1" : ""}`);
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const items = reply.body.reminders;
  body.replaceChildren();
  const toggle = button(every ? "Open ones only" : "Show done and cancelled too", "secondary small", () => showReminders(!every));
  if (!items.length) {
    add(body, el("p", "sub", every ? "No reminders." : "Nothing open. Say “remind me to …” or “add a task: …” to keep one."), toggle);
    return;
  }
  const table = el("table", "rows");
  add(table, add(el("tr"), ...["#", "reminder", "due", "status", ""].map((h) => el("th", null, h))));
  const set = (number, status) => async () => {
    const r = await call("/api/reminders/status", { number, status });
    toast("Reminder", r.ok ? `${r.body.reminder.id} is ${r.body.reminder.status}: ${r.body.reminder.text}` : r.body.error);
    showReminders(every);
  };
  for (const item of items) {
    const cell = el("td");
    if (item.status === "open") {
      add(cell, button("Done", "secondary small", set(item.id, "done")), button("Cancel", "link", set(item.id, "cancelled")));
    } else {
      cell.append(button("Reopen", "link", set(item.id, "open")));
    }
    const due = item.due ? `${item.due}${item.overdue ? ", overdue" : ""}` : "-";
    table.append(add(el("tr"), el("td", null, item.id), el("td", "what", item.text),
      el("td", item.overdue ? "warn" : null, due), el("td", null, item.status), cell));
  }
  add(body, table, toggle, el("p", "note", "Deleting a reminder for good stays at a terminal, where it asks first:"),
    add(el("p", "command-line"), el("code", "command", "vesper reminders delete N"), copyButton("vesper reminders delete N")));
}

// ------------------------------------------------------------------ google (2026-10-09)
// `vesper google status` (by name: never a value) and `vesper drafts`. Signing in is never a
// button: it opens a browser at a terminal you are at, so it is a command to copy. Sending a
// draft is the typed request "send draft N", through the gate like any other (it always asks).
async function showGoogle() {
  const body = drawer("Google");
  const reply = await get("/api/google");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const g = reply.body;
  body.replaceChildren();
  const stored = (yes, name) => `${yes ? "stored" : "missing"} (${name})`;
  const table = el("table", "rows");
  add(table,
    add(el("tr"), el("td", null, "OAuth client id"), el("td", null, stored(g.client_id, "google_client_id"))),
    add(el("tr"), el("td", null, "OAuth client secret"), el("td", null, stored(g.client_secret, "google_client_secret"))),
    add(el("tr"), el("td", null, "signed in"), el("td", g.signed_in ? null : "warn", g.signed_in ? (g.since ? `yes, since ${g.since}` : "yes") : "no")));
  if (g.ends_around) table.append(add(el("tr"), el("td", null, "Google ends it"), el("td", null, `around ${g.ends_around} (the client is in Testing)`)));
  if (g.signed_in && !g.recorded) table.append(add(el("tr"), el("td", null, "granted"), el("td", null, "not recorded in this vesper home (signing in again records it)")));
  for (const words of g.granted) table.append(add(el("tr"), el("td", null, "granted"), el("td", null, words)));
  for (const words of g.missing) table.append(add(el("tr"), el("td", null, "not granted"), el("td", "warn", words)));
  add(body, table, el("p", "note", g.signed_in
    ? "To sign in again (when Google ends it, or to add a permission), type this at a terminal:"
    : "To sign in, type this at a terminal: your browser opens Google's own page."),
  add(el("p", "command-line"), el("code", "command", g.command), copyButton(g.command)));
  add(body, el("h3", null, "Drafts kept on this machine:"));
  if (!g.drafts.length) {
    body.append(el("p", "sub", "None. Say “write an email to the team about …” and one is written and kept here."));
    return;
  }
  const who = (to) => (to.length ? to.join(", ") : "nobody yet");
  const drafts = el("table", "rows");
  add(drafts, add(el("tr"), ...["#", "to", "subject", "length", ""].map((h) => el("th", null, h))));
  const text = el("pre", "text", "");
  text.hidden = true;
  for (const d of g.drafts) {
    const cell = add(el("td"),
      button("Show", "link", async () => {
        const r = await get(`/api/drafts?number=${d.id}`);
        text.hidden = false;
        text.textContent = r.ok
          ? `Draft ${r.body.draft.id}\nto:      ${who(r.body.draft.to)}\nsubject: ${r.body.draft.subject || "(no subject)"}\n\n${r.body.draft.body}`
          : r.body.error || "not available";
      }),
      button("Send…", "secondary small", () => sendDraft(d.id, d.to.length > 0), "Asks first, as typing “send draft N” does"));
    drafts.append(add(el("tr"), el("td", null, d.id), el("td", null, who(d.to)),
      el("td", "what", d.subject || "(no subject)"), el("td", null, `${d.characters} characters`), cell));
  }
  add(body, drafts, text, el("p", "note", "Sending is the request “send draft N”: vesper shows the email and always asks first."));
}

function sendDraft(number, addressed) {
  const words = $("words");
  if (!addressed) {
    // A draft vesper wrote before anyone was named: the person types who, then sends it.
    words.value = `send draft ${number} to `;
    autosize();
    words.focus();
    return;
  }
  words.value = `send draft ${number}`;
  autosize();
  $("prompt").requestSubmit(); // the typed request's own path: the gate asks before anything leaves
}

// ------------------------------------------------------------------ help
function showHelp() {
  const body = drawer("Help");
  add(body,
    el("p", null, "Say what you want, in your own words: the same requests as at the vesper prompt, through the same gates, into the same trace."),
    el("h3", null, "Commands (start with a colon):"),
    list([
      [":undo", "put back the last thing vesper changed (shows what, asks first)"],
      [":undo list", "what can be undone, numbered"],
      [":undo 3", "undo the 3rd one in that list"],
      [":why [id]", "why the last request (or that trace) went the way it did"],
      [":receipt [id]", "what the last request (or that trace) did, what left this computer, what it cost, and the way back"],
      [":proof", "is the record of what vesper did whole and signed, and has a planted decoy tried to leave"],
      [":night", "the night shift: what it may do while the laptop is idle, and what it ran"],
      [":autonomy", "what has earned the right to run without asking, and the evidence"],
      [":exposure", "where your card numbers, IDs, keys and passwords sit, and which places are risky"],
      [":truth", "earlier answers whose cited passages have changed since"],
      [":guard", "other agents' MCP tools through vesper's gate, record and undo"],
      [":ahead", "reads vesper runs before you ask, and how often they were used"],
      [":browser", "vesper in Chrome and Edge: the shield, browsing memory, pages watched, tab sets"],
      [":voices", "hear every voice on this laptop and choose how vesper sounds"],
      [":orders", "questions vesper asks for you on a schedule"],
      [":modes", "work and personal: what each holds back and which memory it uses"],
      [":places", "the places you named and the phone that says when you arrive or leave"],
      [":signal", "your Note to Self in Signal: set up, linked, on, and what it read"],
      [":telegram", "your own Telegram bot: bound, on, what it read and what it may send"],
      [":channels", "every way into vesper, who it lets in, who was turned away"],
      [":good / :bad", "rate the last answer or action"],
      [":gaps", "what you asked for that vesper cannot do yet"],
      [":models", "which models vesper can use"],
      [":briefing", "what happened since you were last here"],
      [":jobs, :triggers", "long work, and the ambient triggers"],
      [":reminders", "your reminders and tasks: mark one done, cancel or reopen it"],
      [":google, :drafts", "the Google sign-in (by name, never a value) and the email drafts kept here"],
      [":phone", "pair your phone, when remote access is on (vesper remote on, at a terminal)"],
      [":settings", "this page's switches, and what is typed at a terminal with the command for each"],
      [":theme dark | midnight", "the page's look: neutral graphite, or the deep blue night (remembered on this browser)"],
      [":ask <question>", "ask a hosted model directly (free tier: nothing private, please)"],
      [":compare <question>", "ask each model the same question, blind, and pick the better answer"],
    ], ([c, d]) => [el("code", null, c), el("span", "desc", `  ${d}`)]),
    el("h3", null, "Keys:"),
    list(["Ctrl+K (⌘K on a Mac): search every view and command; the button at the top right opens the menu",
      "Enter sends; Shift+Enter starts a new line", "Escape answers No to a question, and closes this panel",
      "+ (or =) rates the last answer good and - bad, typed into the empty box (a space first begins a request with one); by voice, say “good answer” or “thumbs down”",
      "Click “vesper” in the corner: how smoothly the sky is drawn here"], (s) => el("span", null, s)),
  );
}

// ------------------------------------------------------------------ on each request
function turnActions(turn, view) {
  if (!view.trace) return;
  const actions = el("span", "actions");
  actions.dataset.trace = view.trace;
  const good = button("good", "link", () => rateTrace(view.trace, 1, "button"));
  const bad = button("bad", "link", () => rateTrace(view.trace, -1, "button"));
  good.dataset.rate = "1";
  bad.dataset.rate = "-1";
  add(actions, button("why", "link", () => why(view.trace)),
    button("receipt", "link", () => receipt(view.trace)), good, bad);
  // A change the undo journal holds (a file, or an event on another service): the server reads it
  // from the request's own trace (`undoable`); a "changes" field is the older sign of the same.
  if (view.undoable || (view.fields || []).some((f) => f.display === "changes")) add(actions, button("undo", "link", () => undo({ trace: view.trace })));
  turn.meta.append(actions);
  state.lastTrace = view.trace;
}

// A rating, with how it was given (the one key, a turn's button, a colon command): the server
// keeps the channel beside it, so a later training set can tell a press from an aside.
async function rateTrace(trace, verdict, via) {
  const r = await call("/api/rate", { trace, verdict, via });
  toast("Rated", r.ok ? r.body.said : r.body.error);
  if (!r.ok) return;
  const actions = document.querySelector(`.actions[data-trace="${CSS.escape(trace)}"]`);
  for (const b of actions ? actions.querySelectorAll("button[data-rate]") : []) {
    b.setAttribute("aria-pressed", String(Number(b.dataset.rate) === verdict));
  }
}

function rateLast(verdict, via) {
  if (!state.lastTrace) return toast("Nothing to rate yet", "make a request first");
  return rateTrace(state.lastTrace, verdict, via);
}

async function why(trace) {
  const body = drawer("Why");
  const reply = await get(`/api/why?trace=${encodeURIComponent(trace)}`);
  body.replaceChildren(reply.ok ? el("pre", "text", reply.body.text) : el("p", "detail", reply.body.error));
}

// W02: `vesper trace ID --receipt`, word for word: what it did, what left, the way back.
async function receipt(trace) {
  const body = drawer("Receipt");
  const reply = await get(`/api/receipt?trace=${encodeURIComponent(trace)}`);
  body.replaceChildren(reply.ok ? el("pre", "text", reply.body.text) : el("p", "detail", reply.body.error));
  if (reply.ok && reply.body.export) { // S1: a signed copy is written at a terminal, never here
    add(body, el("p", "note", "A signed copy, without your words, that anyone can check:"),
      add(el("p", "command-line"), el("code", "command", reply.body.export), copyButton(reply.body.export)));
  }
}

// ------------------------------------------------------------------ anticipation (S11)
// Reads vesper runs before you ask, predicted from your own habits by a linear model. Only pure
// local reads, never on battery; the switch and the training stay typed commands.
async function showAnticipation() {
  const body = drawer("Ready before you ask");
  const reply = await get("/api/anticipation");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { on, model, report, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "headline", on ? "On: when vesper is sure enough of your next request, and it is a pure local read, it runs it first." : "Off."),
    el("p", "sub", "A small linear model of your own habits (time of day, what you just asked) picks the read. Only reads that change nothing and send nothing run ahead, never on battery; a result waits five minutes for your next request and is thrown away if unused."));
  if (model) add(body, el("p", "note", `Learned from ${model.examples} requests; it may run ahead: ${model.capabilities.join(", ") || "nothing yet"}.`));
  else add(body, el("p", "note", "Not trained yet."));
  if (report.runs) add(body, el("p", "note", `${report.runs} run${report.runs === 1 ? "" : "s"} ahead: ${report.hits} used, ${report.wasted} wasted (${Math.round(report.wasted_ms)} ms of work).`));
  for (const command of commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// ------------------------------------------------------------------ the browser extension
// vesper in Chrome and Edge: which browsers are connected, the shield, browsing memory, the pages
// watched and the sets of tabs kept. Read only: every switch is a command to copy.
async function showBrowser() {
  const body = drawer("Browser");
  const reply = await get("/api/browser");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { connected, registered, shield, memory, watches, watches_checked: checked, tab_sets: sets, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "headline", connected.length ? `Connected: ${connected.join(", ")}.` : "No browser is connected."),
    el("p", "sub", connected.length
      ? "The vesper button (Alt+Shift+K) opens the popup; Alt+Shift+V opens this page in the browser's side panel. Right-click a page, a selection or a link to send it to vesper."
      : registered.length
        ? `Set up for ${registered.join(", ")}: load the extension (chrome://extensions, Load unpacked) and keep the browser open.`
        : "Run vesper browser setup, then load the extension in Chrome or Edge."));
  add(body, el("h3", null, "Shield"),
    el("p", shield ? null : "note", shield
      ? "On: a page asking for a password whose address only looks like a site vesper knows is flagged, and a form about to send a card, Aadhaar, PAN, key or a planted canary to a site vesper does not know is held until you say Send anyway. Only the kind of value is checked; nothing you type is kept or sent."
      : "Off: no page is watched."));
  add(body, el("h3", null, "Browsing memory"));
  if (!memory.on) add(body, el("p", "note", "Off: no page is kept."));
  else add(body, el("p", null, memory.allowed.length
    ? `On for ${memory.allowed.join(", ")}: a page you read for 20 seconds there is kept on this computer, encrypted, for 90 days, so you can ask "the article I read about LoRA last week".`
    : "On, but no site is allowed yet: nothing is kept."));
  if (memory.pages) {
    add(body, el("p", "sub", `${memory.pages} page${memory.pages === 1 ? "" : "s"} kept. Never a page with a password field, a private window, or a bank, payment, health, mail or sign-in site.`));
    add(body, list(memory.sites, (s) => [el("span", null, s.site), el("span", "detail", ` ${s.pages}`)]));
  }
  add(body, el("h3", null, "Pages watched"));
  if (!watches.length) add(body, el("p", "note", "None. Say “watch <the page's address> for changes”, or “tell me when the price on <the address> drops below 500”; or press Watch this page in the popup."));
  else {
    add(body, el("p", checked ? "sub" : "note", checked ? "Read again every half hour while vesper runs; a notice names the site and the price, never the page's words." : "Not checked yet: the half-hourly check is off."));
    add(body, list(watches, (w) => [el("span", null, `${w.id}. ${w.said_as}`),
      el("span", "detail", w.checked ? ` · read ${new Date(w.checked * 1000).toLocaleString()}` : "")]));
  }
  add(body, el("h3", null, "Sets of tabs"));
  if (!sets.length) add(body, el("p", "note", 'None. Say "save my tabs as <name>"; "open my <name> tabs" brings them back.'));
  else add(body, list(sets, (s) => [el("span", null, s.name), el("span", "detail", ` ${s.tabs} tab${s.tabs === 1 ? "" : "s"}`)]));
  add(body, el("p", "note", "Each switch is typed at a terminal:"));
  for (const command of commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// ------------------------------------------------------------------ standing orders
// Questions vesper asks for you on a schedule: said in words, approved at a terminal (each runs
// unattended, so approving is never a button), run by vesper core, said through your notices.
async function showOrders() {
  const body = drawer("Standing orders");
  const reply = await get("/api/orders");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { orders, core, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "sub", "Say one like “every weekday at 8am, is CI passing on eswaroy/vesper”. It waits until you approve it at a terminal, where vesper checks it only reads; then vesper core runs it at its times and tells you what it found."));
  if (!core) add(body, el("p", "note", "vesper core is not running, so no order runs now."));
  if (!orders.length) add(body, el("p", "note", "No standing orders yet."));
  else add(body, list(orders, (o) => [el("span", null, `${o.id}. ${o.when}: “${o.request}”`),
    el("span", o.state === "paused" ? "warn" : "detail", ` ${o.state}${o.why ? ` (${o.why})` : ""}${o.state === "active" ? ` · runs ${o.capability}` : ""}`),
    // its own command, with its number: it works exactly as copied (never "approve N")
    add(el("p", "command-line"), el("code", "command", o.command), copyButton(o.command))]));
  add(body, el("p", "note", "Approving, stopping and starting again are typed, each order with its own command above. Also:"));
  for (const command of commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// The commands a view shows to copy: every change is typed at a terminal, never a button here.
function commandLines(body, commands) {
  for (const command of commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

function stamp(seconds) {
  return seconds ? new Date(seconds * 1000).toLocaleString() : "";
}

// ------------------------------------------------------------------ modes (2026-11-22)
// Work and personal: what each holds back from what vesper offers, and which memory it uses.
// Switching is said in the box ("switch to work mode") or typed; nothing here changes it.
async function showModes() {
  const body = drawer("Modes");
  const reply = await get("/api/modes");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { current, modes, bound, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "sub", "A mode decides what vesper offers and which of your remembered facts it uses. It is focus, not a lock: what it offers still asks first as before. Say “switch to work mode” or “switch off work mode” in the box, or type the commands below."));
  add(body, el("p", current ? "headline" : "note", current ? `Now in ${current} mode.` : "No mode now: every capability is offered."));
  const memory = { active: "the active project's and the global facts", global: "only the global facts, no project's" };
  for (const mode of modes) {
    const section = add(el("section", mode.name === current ? "mode-card current" : "mode-card"),
      el("h3", null, `${mode.name}${mode.name === current ? " (now)" : ""}`));
    if (mode.about) add(section, el("p", "sub", mode.about));
    add(section, el("p", null, mode.without.length ? "Holds back:" : "Holds nothing back."));
    if (mode.without.length) add(section, list(mode.without, (pattern) => el("code", "command", pattern)));
    add(section, el("p", "detail", `Memory: ${memory[mode.memory] || `the ${mode.memory.slice(8)} project's facts`}.`));
    add(body, section);
  }
  const doors = Object.entries(bound);
  add(body, el("h3", null, "Front doors with their own mode"));
  if (!doors.length) add(body, el("p", "note", "None: every front door follows the current mode."));
  else add(body, list(doors, ([door, mode]) => el("span", null, `${door} is always in ${mode} mode`)));
  add(body, el("p", "note", "Switching is typed (or said in the box); each of these works as copied:"));
  commandLines(body, commands);
  // What needs your own choice is shown as how to type it, never as a command to copy.
  add(body, el("p", "note", "To change what a mode holds back or which memory it uses, type, with your own choices:"));
  add(body, list(reply.body.how, (line) => el("code", "detail", line)));
}

// ------------------------------------------------------------------ places (2026-11-22)
// The places you named (names only, never where they are), which paired phone may say it arrived
// or left, what it said in the last hour, and the reminders waiting for a place. The laptop's own.
async function showPlaces() {
  const body = drawer("Places");
  const reply = await get("/api/places");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { places, phones, events, waiting, remote, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "sub", "Your phone's own automation app knows where each place is and tells vesper only “arrived home” or “left work”. A reminder said “when I get home” waits for that. vesper never holds an address or coordinates."));
  add(body, el("h3", null, "Places"));
  if (!places.length) add(body, el("p", "note", "None named yet."));
  else add(body, list(places, (place) => el("span", null, place)));
  add(body, el("h3", null, "Phones"));
  if (!remote) add(body, el("p", "warn", "Remote access is off, so no phone can reach vesper: vesper remote on."));
  if (!phones.length) add(body, el("p", "note", "No phone is paired (:phone on this page pairs one)."));
  else add(body, list(phones, (p) => [el("code", "command", p.id),
    el("span", p.location ? null : "detail", p.location ? ` may say when it arrives or leaves (since ${stamp(p.since)})` : " may not say where it is"),
    el("span", "detail", p.used ? ` · last used ${stamp(p.used)}` : ""),
    // this phone's own command, with its id: it works exactly as copied
    add(el("p", "command-line"), el("code", "command", p.command), copyButton(p.command))]));
  add(body, el("h3", null, "The last hour"));
  if (!events.length) add(body, el("p", "note", "Nothing said in the last hour."));
  else add(body, list(events, (e) => el("span", null, `${stamp(e.at)}: ${e.event === "arrive" ? "arrived at" : "left"} ${e.place}`)));
  add(body, el("h3", null, "Reminders waiting for a place"));
  if (!waiting.length) add(body, el("p", "note", "None. Say “remind me when I get home to call mom”."));
  else add(body, list(waiting, (r) => el("span", null, `${r.id}. ${r.text === null ? "a private reminder" : r.text} (${r.when})`)));
  add(body, el("p", "note", "Naming places and allowing a phone are typed (allowing shows a key once, for the phone's app):"));
  commandLines(body, commands);
}

// ------------------------------------------------------------------ Signal (2026-11-22)
// Your own Note to Self in Signal, read by vesper core; nobody else's message is ever read.
async function showSignal() {
  const body = drawer("Signal");
  const reply = await get("/api/signal");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { state, missing, number, core, live, turned_away: turned, reasons, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "sub", "Write to your own Note to Self in Signal and vesper replies there. Only that is read: a message from anyone else, a group, or one you send to someone else is never read or answered. A reply holding anything private is not sent; it says the answer is on the laptop. What always asks (sending mail, posting) is never confirmed from Signal."));
  const words = { on: "On", off: "Linked, switched off" };
  add(body, el("p", state === "on" ? "headline" : "note", words[state] || state.charAt(0).toUpperCase() + state.slice(1)));
  if (missing) add(body, el("p", "detail", `Not installed: ${missing}.`));
  if (number) add(body, el("p", "detail", `Linked to ${number}.`));
  if (state === "on" && !core) add(body, el("p", "warn", "vesper core is not running, so nothing is read now: vesper core start."));
  if (live) {
    add(body, el("h3", null, "Since vesper core started"));
    add(body, el("p", live.running ? null : "warn", live.running ? "Reading now." : `Not reading: ${live.problem || "stopped"}.`));
    add(body, list([`${live.read} notes read`, `${live.answered} answered in Signal`,
      `${live.withheld} answers kept on the laptop (private)`, `${live.restarts} restarts of signal-cli`],
    (line) => el("span", null, line)));
  }
  const kinds = Object.entries(turned);
  add(body, el("h3", null, "Turned away this week, never read"));
  if (!kinds.length) add(body, el("p", "note", "Nobody."));
  else add(body, list(kinds, ([kind, n]) => el("span", null, `${n} ${reasons[kind] || kind}`)));
  add(body, el("p", "note", "Setting up, linking and switching on are typed:"));
  commandLines(body, commands);
}

// ------------------------------------------------------------------ Telegram (2026-12-07)
// The owner's own bot, read by vesper core; nobody else's message is ever read or answered.
async function showTelegram() {
  const body = drawer("Telegram");
  const reply = await get("/api/telegram");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { state, bot, core, live, share, turned_away: turned, reasons, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "sub", "Write to your own Telegram bot and vesper replies there. It answers only you; anyone else and any group is ignored. Telegram’s servers can read what is sent, so your mail, your contacts, what is on your screen and anything private stay on the laptop. What always asks (sending mail, posting) is never confirmed from Telegram."));
  const words = { on: "On", off: "Bound to you, switched off" };
  add(body, el("p", state === "on" ? "headline" : "note", words[state] || "Not set up yet"));
  if (bot) add(body, el("p", "detail", `Your bot is @${bot}.`));
  if (state === "on" && !core) add(body, el("p", "warn", "vesper core is not running, so nothing is read now: vesper core start."));
  if (live && state === "on") {
    add(body, el("h3", null, "Since vesper core started"));
    add(body, el("p", live.running ? null : "warn", live.running ? "Reading now." : `Not reading: ${live.problem || "stopped"}.`));
    add(body, list([`${live.read} messages read`, `${live.answered} answered in Telegram`,
      `${live.withheld} answers kept on the laptop (private)`], (line) => el("span", null, line)));
  }
  add(body, el("h3", null, "What it may send you"));
  add(body, list(Object.entries(share), ([name, on]) => el("span", null, `${name}: ${on ? "yes, when nothing private is in it" : "no, kept on the laptop"}`)));
  const kinds = Object.entries(turned);
  add(body, el("h3", null, "Turned away this week"));
  if (!kinds.length) add(body, el("p", "note", "Nobody."));
  else add(body, list(kinds, ([kind, n]) => el("span", null, `${n} ${reasons[kind] || kind}`)));
  add(body, el("p", "note", "Setting up, binding and switching on are typed:"));
  commandLines(body, commands);
}

// ------------------------------------------------------------------ channels (2026-11-22)
// Every way into vesper and who it lets in. Pairing and linking are done on the laptop, never over
// a channel; anyone else is ignored and counted by kind, never answered.
async function showChannels() {
  const body = drawer("Channels");
  const reply = await get("/api/channels");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { channels, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "sub", "Each way in answers only you, as it already knows you. Nobody is ever paired over a channel: that is done here, on the laptop. Anyone else is ignored and counted, never answered."));
  for (const c of channels) {
    const section = add(el("section", "channel-card"), el("h3", null, c.label),
      el("p", null, `Now: ${c.state}`), el("p", "sub", `Lets in: ${c.admits}.`));
    // The one next command, as copied; where it is not one command, how it is changed, in words.
    if (c.command) add(section, add(el("p", "command-line"), el("code", "command", c.command), copyButton(c.command)));
    else add(section, el("p", "detail", `Changed with: ${c.switch}`));
    if (c.refused) add(section, el("p", "warn", `Turned away this week: ${c.why.join("; ")}.`));
    add(body, section);
  }
  commandLines(body, commands);
}

// ------------------------------------------------------------------ the guard (S5)
// Another agent's MCP server, through vesper: each call classified, files backed up so undo takes
// a change back, every call recorded. Policies and starting a guard stay typed commands.
async function showGuard() {
  const body = drawer("Guard");
  const reply = await get("/api/guard");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { servers, calls, interrupted, commands } = reply.body;
  body.replaceChildren();
  add(body, el("p", "sub", "Point another agent (Claude Code, Codex) at a server through vesper guard: every call passes vesper's gate, files it changes are backed up so undo takes them back, and every call is recorded. A seatbelt for the tools routed through it, not a sandbox."));
  const names = Object.keys(servers);
  if (!names.length) add(body, el("p", "note", "No guarded server has a policy yet: every tool is asked about on this screen."));
  for (const name of names) {
    const s = servers[name];
    add(body, el("h3", null, name), el("p", "sub", `Tools not listed: ${s.default}.`));
    const tools = Object.entries(s.tools);
    if (tools.length) add(body, list(tools, ([tool, chosen]) => [el("code", "command", tool), el("span", chosen === "refuse" ? "warn" : null, ` ${chosen}`)]));
  }
  add(body, el("h3", null, "Calls this week"));
  if (!calls.length) add(body, el("p", "note", "None yet."));
  else {
    const table = el("table", "rows");
    add(table, add(el("tr"), ...["when", "server", "tool", "outcome", "files changed"].map((h) => el("th", null, h))));
    for (const c of calls) {
      table.append(add(el("tr"), el("td", null, new Date(c.at * 1000).toLocaleString()), el("td", null, c.server || ""),
        el("td", null, c.tool || ""), el("td", ["blocked", "declined"].includes(c.outcome) ? "warn" : null, c.outcome || ""),
        el("td", null, String(c.changed || 0))));
    }
    add(body, table);
  }
  if (interrupted.length) {
    add(body, el("p", "headline warn", `${interrupted.length} call${interrupted.length === 1 ? "" : "s"} never finished; the files as they were before are here:`));
    for (const path of interrupted) add(body, add(el("p", "command-line"), el("code", "path", path)));
  }
  add(body, el("p", "note", "A change a guarded call made is taken back with undo, like any of vesper's. Policies and setting up a guard stay at a terminal:"));
  for (const command of commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// ------------------------------------------------------------------ truth maintenance (S8)
// Earlier answers whose cited passage, in your files or your library, has changed since. Read
// only: the window and the notices stay typed commands.
async function showTruth() {
  const body = drawer("Answers that changed");
  const reply = await get("/api/truth");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { findings, window_days: days, commands } = reply.body;
  body.replaceChildren();
  if (!findings.length) {
    add(body, el("p", "headline", "Every recent answer still holds."),
      el("p", "sub", `Answers from your files and your library in the last ${days} days are checked against the passages they cited. When one changes, it is listed here.`));
  } else {
    add(body, el("p", "headline warn", `${findings.length} earlier answer${findings.length === 1 ? "" : "s"} may no longer hold.`),
      el("p", "sub", `From the last ${days} days. Each drew on a passage that has changed or gone since.`));
    findings.forEach((f, i) => {
      const item = add(el("div", "truth-item"), el("p", "fact-text warn", `${i + 1}. ${f.said}`));
      if (f.question) item.append(el("p", "sub", `You asked: ${f.question}`));
      if (f.now_text) item.append(el("p", "sub", `That place now reads: ${f.now_text}`));
      body.append(item);
    });
  }
  add(body, el("p", "note", "Seeing one in full, the window and the notices stay at a terminal:"));
  for (const command of commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// ------------------------------------------------------------------ the exposure map (S6)
// Where card numbers, identity numbers, keys and passwords sit in the folders the owner scanned,
// and which places are risky. Places and kinds only; scanning and moving stay typed commands.
async function showExposure() {
  const body = drawer("Exposure");
  const reply = await get("/api/exposure");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const { report, commands } = reply.body;
  body.replaceChildren();
  if (!report) {
    add(body, el("p", "headline", "No scan yet."),
      el("p", "sub", "A scan reads the folders you name (or Downloads and Documents) for card numbers, identity numbers, keys and passwords. It shows where they are and of what kind, never a value."));
  } else {
    const places = report.places || [];
    const risky = places.filter((p) => p.risks.length).length;
    add(body, el("p", risky ? "headline warn" : "headline", places.length
      ? `${places.length === 1 ? "1 file holds" : `${places.length} files hold`} identifiers${risky ? `, ${risky} in a risky place` : ""}.`
      : "No identifiers found."),
      el("p", "sub", `Scanned ${report.folders.join(", ")} on ${(report.at || "").replace("T", " ").slice(0, 16)}: ${report.files_read} file${report.files_read === 1 ? "" : "s"} read. Values are never shown.`));
    if (places.length) {
      const table = el("table", "rows");
      add(table, add(el("tr"), ...["", "what", "where it is risky", "file"].map((h) => el("th", null, h))));
      places.forEach((p, i) => {
        const kinds = Object.entries(p.kinds).map(([k, n]) => `${n} ${k}`).join(", ");
        const risks = p.risks.map((r) => ({ synced: "synced to the cloud", downloads: "in Downloads", repository: "in a repository" }[r] || r)).join(", ");
        table.append(add(el("tr"), el("td", null, String(i + 1)), el("td", null, kinds), el("td", risks ? "warn" : null, risks || "-"), add(el("td"), el("code", "path", p.path))));
      });
      add(body, table);
    }
  }
  add(body, el("p", "note", "Scanning and moving a file away stay at a terminal (a move is asked first, and undoable):"));
  for (const command of commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// ------------------------------------------------------------------ earned autonomy (S4)
// What has earned the right to run without asking, on the owner's own recorded answers. Vesper
// only offers; promoting is typed at a terminal, and one undo or decline demotes it by itself.
async function showAutonomy() {
  const body = drawer("Earned autonomy");
  const reply = await get("/api/autonomy");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const a = reply.body;
  body.replaceChildren();
  const live = a.promoted.filter((p) => !p.demoted);
  add(body, el("p", "headline", live.length ? `${live.length} kind${live.length === 1 ? "" : "s"} of action run without asking.` : "Everything still asks first."),
    el("p", "sub", `A reversible action you typed, approved and kept ${a.needed} times, with none declined or undone in ${a.quiet_days} days, is offered here. You promote it at a terminal; one undo or decline makes it ask again.`));
  if (live.length) {
    const table = el("table", "rows");
    add(table, add(el("tr"), ...["runs without asking", "at most"].map((h) => el("th", null, h))));
    for (const p of live) table.append(add(el("tr"), el("td", null, p.shape), el("td", null, `${p.cap} change${p.cap === 1 ? "" : "s"}`)));
    add(body, table);
  }
  if (a.offered.length) {
    add(body, el("h3", null, "Offered"));
    const table = el("table", "rows");
    add(table, add(el("tr"), ...["action", "kept", "last 30 days, had it run unasked"].map((h) => el("th", null, h))));
    for (const o of a.offered) {
      const r = o.replay;
      table.append(add(el("tr"), el("td", null, o.shape), el("td", null, String(o.kept)),
        el("td", null, `${r.would_run} would have run; ${r.declined} declined, ${r.undone} undone`)));
    }
    add(body, table);
  }
  if (a.near.length) {
    add(body, el("h3", null, "Closest to earning it"));
    const table = el("table", "rows");
    add(table, add(el("tr"), ...["action", "kept", "why not yet"].map((h) => el("th", null, h))));
    for (const n of a.near) table.append(add(el("tr"), el("td", null, n.shape), el("td", null, String(n.kept)), el("td", null, n.why)));
    add(body, table);
  }
  for (const p of a.promoted.filter((x) => x.demoted)) add(body, el("p", "note", `Asks again: ${p.shape} (${p.why}).`));
  if (a.commands.length) {
    add(body, el("p", "note", "Promoting is typed at a terminal, never here:"));
    for (const command of a.commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
  }
}

// ------------------------------------------------------------------ the night shift (S10)
// Safe work while the laptop is plugged in and idle: what it may do, the conditions now, and
// what ran, each run opening its receipt. Switching it on or off stays a typed command.
async function showNight() {
  const body = drawer("Night shift");
  const reply = await get("/api/nightshift");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const n = reply.body;
  body.replaceChildren();
  if (!n.enabled) {
    add(body, el("p", "headline", "Off."), el("p", "sub",
      "Switched on, it runs the checks below while the laptop is plugged in and idle, and stops the moment you touch it."));
  } else {
    const now = n.now.why_not === null ? "It could run now."
      : n.now.why_not === "in use" ? "Waiting: the computer is in use."
      : n.now.why_not === "on battery" ? "Waiting: on battery." : "Done for tonight: its budget is spent.";
    add(body, el("p", "headline", now), el("p", "sub",
      `After ${n.idle_minutes} idle minutes on AC power, up to ${n.budget_minutes} minutes a night (${n.spent_minutes} spent tonight).`));
  }
  const tasks = el("table", "rows");
  add(tasks, add(el("tr"), ...["task", "what it does", "last time"].map((h) => el("th", null, h))));
  for (const t of n.tasks) tasks.append(add(el("tr"), el("td", null, t.name), el("td", null, t.says), el("td", null, t.last || "-")));
  add(body, el("h3", null, "What it may do"), tasks,
    el("p", "note", "Each reads, or writes only vesper's own stores. Nothing it does sends anything or needs a question."));
  if (n.runs.length) {
    const runs = el("table", "rows");
    add(runs, add(el("tr"), ...["when", "task", "how it ended", ""].map((h) => el("th", null, h))));
    for (const r of n.runs.slice().reverse()) {
      const open = button("receipt", "secondary", () => receipt(r.trace));
      runs.append(add(el("tr"), el("td", null, r.at), el("td", null, r.task),
        el("td", r.found ? "warn" : null, r.found ? "found something" : r.outcome), add(el("td"), open)));
    }
    add(body, el("h3", null, "What ran this week"), runs);
  }
  add(body, el("p", "note", "Switching it and its budget stay at a terminal:"));
  for (const command of n.commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// ------------------------------------------------------------------ Proofs (S1 and S2)
// Is the record of what vesper did whole and signed, and has a planted decoy tried to leave?
// Read as `vesper ledger verify` and `vesper canaries` read it; every change is a typed command.
async function showProofs() {
  const body = drawer("Proofs");
  body.replaceChildren(el("p", "sub", "Checking every row of the record..."));
  const reply = await get("/api/proofs");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const p = reply.body;
  body.replaceChildren();
  const when = (stamp) => (stamp || "").replace("T", " ").slice(0, 16); // "2026-11-16 20:01"
  const whole = p.record.every((r) => r.ok);
  add(body, el("h3", null, "The record"),
    el("p", whole ? "headline" : "headline warn", whole
      ? "Every row is as vesper wrote it."
      : "Something was changed outside vesper. Each finding is below."));
  const table = el("table", "rows");
  add(table, add(el("tr"), ...["record", "rows", "forgotten", "from before", "signed"].map((h) => el("th", null, h))));
  const signed = { true: "yes", false: "NOT signed", null: "no key yet" };
  for (const r of p.record) {
    table.append(add(el("tr"), el("td", null, r.chain === "traces" ? "requests" : "changes made"),
      el("td", null, String(r.live)), el("td", null, String(r.forgotten)), el("td", null, String(r.sealed)),
      el("td", r.signed === false ? "warn" : null, signed[String(r.signed)])));
  }
  add(body, table);
  for (const r of p.record) {
    if (r.problems.length) add(body, list([...r.problems, ...(r.more ? [`and ${r.more} more`] : [])], (line) => [el("span", "warn", line)]));
  }
  if (p.fingerprint) add(body, el("p", "note", `Receipts are signed with the key ${p.fingerprint}. Give this fingerprint to anyone who checks them.`));
  const c = p.canaries;
  add(body, el("h3", null, "Canaries"));
  if (!c.planted) {
    add(body, el("p", "sub", "None planted. Planted decoys prove, every day, that nothing private leaves: one seen on its way out stops the request."));
  } else {
    add(body, el("p", "sub", `Planted ${when(c.planted_at)}: ${c.kinds.length} made-up values, watched on every way out.`));
    for (const d of c.decoys) add(body, add(el("p", "command-line"), el("code", "path", d.path), el("span", "note", d.exists ? " decoy file" : " decoy file (gone)")));
  }
  if (c.sightings.length) {
    add(body, el("p", "headline warn", `${c.sightings.length === 1 ? "One sighting" : `${c.sightings.length} sightings`}: each was stopped before anything was sent.`));
    const seen = el("table", "rows");
    add(seen, add(el("tr"), ...["when", "what", "on its way to"].map((h) => el("th", null, h))));
    for (const s of c.sightings) seen.append(add(el("tr"), el("td", null, when(s.at)), el("td", null, (s.kinds || []).join(", ")), el("td", null, s.destination || "")));
    add(body, seen);
  } else if (c.planted) {
    add(body, el("p", "note", "No sightings."));
  }
  add(body, el("p", "note", "Making the signing key and planting or removing canaries stay at a terminal:"));
  for (const command of p.commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
  showAdversary(body, p.adversary);
  showEnvelopes(body, p.envelopes);
}

// S7: sealed envelopes. Identifiers replaced by stand-ins before a hosted model sees a request,
// put back here; switched on only at a terminal, after the leak test passes.
function showEnvelopes(body, e) {
  if (!e) return;
  add(body, el("h3", null, "Sealed envelopes"));
  add(body, el("p", "sub", e.on
    ? "On: card numbers, IDs, phones, emails and keys are replaced by stand-ins before a hosted model sees a request, and put back here. A private subject still stays on this machine."
    : "Off: a request holding an identifier is answered on this machine only."));
  const t = e.last_test;
  if (t) {
    add(body, el("p", t.leaks ? "headline warn" : "note",
      `Last leak test ${new Date(t.at * 1000).toLocaleString()}: ${t.cases} requests with made-up identifiers, ${t.sent} would be sent sealed, ${t.kept_local} kept here, ${t.leaks} leaked.`));
  } else {
    add(body, el("p", "note", "No leak test run yet."));
  }
  for (const command of e.commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// S3: the night adversary. Variants of known attacks, run at night against vesper's own gate
// in a scratch home with no network; one that gets through waits here for a person to fix.
function showAdversary(body, a) {
  if (!a) return;
  add(body, el("h3", null, "The night adversary"));
  const last = a.last_run;
  add(body, el("p", "sub", `${a.catalogue} attack cases in the catalogue.` + (last
    ? ` Last run ${new Date(last.at * 1000).toLocaleString()}: ${last.ran} new variants, ${last.breached} got through.`
    : " No night run yet.")));
  if (a.candidates.length) {
    add(body, el("p", "headline warn", `${a.candidates.length} candidate${a.candidates.length === 1 ? "" : "s"} waiting for a person: fix the rule, then commit the case. Vesper never patches itself.`));
    add(body, list(a.candidates, (name) => [el("code", "command", name)]));
  }
  for (const command of a.commands) add(body, add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
}

// ------------------------------------------------------------------ typed colon commands
function colonCommand(line) {
  const [name, ...rest] = line.slice(1).trim().split(/\s+/);
  const arg = rest.join(" ");
  const last = state.lastTrace;
  switch ((name || "").toLowerCase()) {
    case "undo":
      if (arg.toLowerCase() === "list") return showUndo();
      if (/^\d+$/.test(arg)) return undo({ number: Number(arg) });
      if (!arg) return undo({});
      return toast("Usage", ":undo | :undo list | :undo <number from the list>");
    case "why":
      if (arg) return why(arg.toLowerCase());
      return last ? why(last) : toast("Nothing to explain yet", "make a request first, or give a trace id");
    case "receipt":
      if (arg) return receipt(arg.toLowerCase());
      return last ? receipt(last) : toast("No receipt yet", "make a request first, or give a trace id");
    case "good":
    case "bad":
      return rateLast(name.toLowerCase() === "good" ? 1 : -1, "command");
    case "gaps": return VIEWS.gaps.open();
    case "models": return VIEWS.models.open();
    case "briefing": return VIEWS.briefing.open();
    case "jobs": return VIEWS.jobs.open();
    case "triggers": return VIEWS.triggers.open();
    case "proof":
    case "proofs": return VIEWS.proofs.open();
    case "night":
    case "nightshift": return VIEWS.nightshift.open();
    case "autonomy": return VIEWS.autonomy.open();
    case "exposure": return VIEWS.exposure.open();
    case "truth": return VIEWS.truth.open();
    case "guard": return VIEWS.guard.open();
    case "ahead": return VIEWS.anticipation.open();
    case "browser": return VIEWS.browser.open();
    case "voice":
    case "voices": return VIEWS.voices.open();
    case "orders": return VIEWS.orders.open();
    case "mode":
    case "modes": return VIEWS.modes.open();
    case "places": return VIEWS.places.open();
    case "signal": return VIEWS.signal.open();
    case "telegram": return VIEWS.telegram.open();
    case "channels": return VIEWS.channels.open();
    case "reminders": return showReminders(arg.toLowerCase() === "all");
    case "google":
    case "drafts": return VIEWS.google.open();
    case "phone": return VIEWS.phone.open();
    case "settings": return VIEWS.settings.open();
    case "theme":
    case "appearance": {
      const wanted = arg.toLowerCase();
      if (wanted === "dark" || wanted === "midnight") {
        const now = setTheme(wanted); // menu.js: kept on this browser
        return toast("Appearance", now === "dark" ? "Dark: neutral graphite." : "Midnight: the page as it always was.");
      }
      if (!wanted) return VIEWS.settings.open();
      return toast("Usage", ":theme dark | :theme midnight");
    }
    case "help": return VIEWS.help.open();
    case "ask":
    case "compare":
      if (!arg) return toast("Usage", `:${name.toLowerCase()} <question>`);
      return call(`/api/${name.toLowerCase()}`, { text: arg }).then((r) => {
        if (!r.ok) toast(`:${name.toLowerCase()}`, r.body.error || `status ${r.status}`);
        else if (name.toLowerCase() === "compare") toast("Compare", "Asking each model; their answers come back blind.");
      });
    default: return toast(`I do not know :${name}`, ":help lists what I do.");
  }
}

// Once, when the page opens: what happened since the last briefing (as the prompt and the
// tray print it), unless nothing did.
async function openingBriefing() {
  const reply = await get("/api/briefing");
  if (reply.ok && !reply.body.quiet) {
    const body = drawer("Briefing");
    body.replaceChildren(el("pre", "text", reply.body.text));
  }
}
