"use strict";
// vesper ui: Today, as its board draws it (2026-11-15, documents/ui-next-level-plan.md section 4).
//
// A page: Today, the date and when it was read, the conversation still under way; then Needs
// you (each question once, the lines about you waiting for review, captures waiting for Run),
// In progress (requests, jobs, Kaggle runs, builds), Due (the day's calendar, reminders,
// commitments within the week), Recent outcomes folded into one line, and the briefing's state.
// Read from what the server serves (/api/tasks, /api/reminders, /api/away, /api/today,
// /api/conversations) when Today opens or is refreshed: nothing here polls. Opening Today never
// opens the briefing (reading it marks it as given). On the laptop a question is answered in the
// question itself, through the gate; on the phone its card carries the same two answers (the
// phone's Today board), and what only the laptop may approve says so.

// A question as one line: what it asks, in the gate's own words where there is a gate.
function questionLine(q) {
  if (q.kind === "confirm" && q.gate) return q.gate.title || q.gate.headline || "A step needs your answer";
  if (q.kind === "choose") return "Which one did you mean?";
  if (q.kind === "undo") return "Undo these changes?";
  if (q.kind === "compare") return "Which answer is better?";
  return q.text || "A question is waiting";
}

function localDate(when) {
  const d = when || new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function clock(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function since(seconds) {
  const when = new Date(seconds * 1000);
  return localDate(when) === localDate() ? clock(seconds) : when.toLocaleDateString([], { day: "numeric", month: "short" });
}

function minutesAgo(seconds) {
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - seconds) / 60));
  return minutes < 1 ? "updated just now" : minutes < 60 ? `updated ${minutes} min ago` : `updated ${plainAge(minutes * 60)}`;
}

// A row of Needs you or In progress, as the board draws it: what, its detail, when, one action.
function todayRow(kind, title, detail, when, action) {
  const row = el("div", `today-row ${kind}`);
  if (kind === "running") row.append(el("span", "dot-run"));
  add(row, add(el("div", "today-what"), el("span", "today-title", title), detail ? el("span", "sub", detail) : null),
    when ? el("span", "today-when", when) : null, action);
  return row;
}

async function showToday() {
  const body = state.drawer === "Today" ? $("drawer").querySelector(".drawer-body") : drawer("Today");
  if (!body.childElementCount) body.append(el("p", "sub", "Reading what is waiting…"));
  const midnight = new Date();
  midnight.setHours(0, 0, 0, 0);
  const [tasks, reminders, away, extra, talks] = await Promise.all([
    get("/api/tasks"), get("/api/reminders"), get(`/api/away?since=${Math.floor(midnight / 1000)}`),
    get("/api/today"), get("/api/conversations")]);
  if (state.drawer !== "Today") return; // closed while it was being read
  body.replaceChildren();
  const x = extra.ok ? extra.body : {};

  // ---- the head: the date, when it was read, the conversation still under way
  const head = $("drawer").querySelector(".page-head");
  head.querySelector(".today-meta")?.remove();
  const now = new Date();
  const meta = el("div", "today-meta");
  const day = `${now.toLocaleDateString([], { weekday: "long" })} ${now.getDate()} ${now.toLocaleDateString([], { month: "long" })}`;
  add(meta, el("span", "today-date", `${day}, read at ${clock(now / 1000)}`));
  const open = talks.ok ? (talks.body.conversations || [])[0] : null;
  if (open && Date.now() / 1000 - open.at < 30 * 60) {
    meta.append(button(`Your unfinished conversation: ${open.title}`, "link today-convo", () => closeDrawer()));
  }
  meta.append(button("Refresh", "link", () => showToday()));
  head.append(meta);
  if (!tasks.ok) {
    add(body, el("p", "detail", tasks.body.error || "What is going on could not be read."));
    return;
  }
  const t = tasks.body;

  // ---- needs you: each question once, oldest first; lines about you; captures waiting for Run
  const questions = [];
  const seen = new Set();
  for (const q of t.questions || []) if (!seen.has(q.id)) { seen.add(q.id); questions.push(q); }
  const needs = el("section", "today-block needs");
  const rows = [];
  const convo = open ? open.title : "";
  for (const q of questions) rows.push(questionRow(q, convo));
  if (x.memory) {
    const n = x.memory.count;
    rows.push(todayRow("attention", `${n} line${n === 1 ? "" : "s"} about you, proposed from your own words`,
      "Memory. None is used until you accept it.", x.memory.since ? `since ${since(x.memory.since)}` : "",
      button("Review lines", "primary", () => VIEWS.memory.open())));
  }
  if (t.inbox && t.inbox.new) {
    rows.push(todayRow("attention", `${t.inbox.new} captured on your phone, waiting for Run`,
      "Inbox. Nothing runs until you press Run.", "", button("Open inbox", "primary", () => showInbox())));
  }
  if (t.inbox && t.inbox.expired) { // a capture is kept 30 days unrun, then said to have lapsed
    rows.push(todayRow("attention", `${t.inbox.expired} capture${t.inbox.expired === 1 ? "" : "s"} lapsed without being run`,
      "Kept 30 days, then never run. Capture it again to do it.", "", button("Open inbox", "secondary", () => showInbox())));
  }
  add(needs, add(el("h2", "needs-title"), document.createTextNode("Needs you "), el("span", "count", `(${rows.length})`)));
  if (!rows.length) add(needs, el("p", "sub", "Nothing needs you."));
  needs.append(...rows);
  body.append(needs);

  // ---- in progress: requests, longer work, Kaggle runs, builds; each with what can be done to it
  const going = el("section", "today-block");
  add(going, el("h2", null, "In progress"));
  const waitingOn = new Set(questions.map((q) => q.rid));
  for (const r of (t.running || []).filter((y) => !waitingOn.has(y.rid))) { // a waiting one is above
    const stop = button("Stop after this step", "link", async (event) => {
      event.target.disabled = true;
      const reply = await call("/api/request/stop", { rid: r.rid });
      event.target.textContent = reply.ok ? "Stop asked: the step in flight may still finish" : (reply.body.error || "Not stopped");
    });
    going.append(todayRow("running", r.text, "Running. Real steps are shown on the request.", `started ${plainAge(r.age_s)}`, stop));
  }
  for (const j of t.jobs || []) {
    const cancel = button("Cancel", "link", async () => { await call("/api/jobs/cancel", { job: j.id }); showToday(); });
    going.append(todayRow("running", j.capability, `${j.state === "pending" ? "Queued" : "Running"}${j.note ? `: ${j.note}` : ""}`,
      typeof j.age_s === "number" ? `queued ${plainAge(j.age_s)}` : "", cancel));
  }
  for (const run of x.runs || []) {
    going.append(todayRow("running", `Kaggle run: ${run.title}`, `${run.status === "running" ? "Running" : run.status}. You will be told when it ends.`,
      minutesAgo(run.updated_at), run.url ? link(run.url, "Open run") : null));
  }
  for (const b of x.builds || []) {
    going.append(todayRow("running", `Build: ${b.title}`,
      `${b.stage ? `${b.stage.toLowerCase()}, ` : ""}${money(b.spent_usd)} spent${b.budget_usd ? ` of a ${money(b.budget_usd)} cap` : ""}.`,
      `started ${plainAge(Date.now() / 1000 - b.started_at)}`, button("Open build", "link", () => VIEWS.builds.open())));
  }
  if (t.inbox && t.inbox.running) {
    going.append(todayRow("running", `${t.inbox.running} capture${t.inbox.running === 1 ? "" : "s"} from your phone, running`,
      "You pressed Run; each went through the gate as a request.", "", button("Open inbox", "link", () => showInbox())));
  }
  if (!going.querySelector(".today-row")) add(going, el("p", "sub", "Nothing is running."));
  body.append(going);

  // ---- due: the day's calendar, reminders overdue or due today, commitments within the week
  const due = el("section", "today-block");
  add(due, el("h2", null, "Due"));
  const list = el("div", "due-list");
  const items = [];
  for (const e of x.events || []) {
    items.push({ at: e.start || 0, time: e.start ? clock(e.start) : "All day", kind: "event",
      title: `${e.title} (Google Calendar)`, action: null });
  }
  const today = localDate();
  const dueNow = reminders.ok ? reminders.body.reminders.filter((r) => r.status === "open"
    && (r.overdue || (r.due_iso || "").startsWith(today))) : [];
  for (const r of dueNow) {
    const at = r.due_iso ? Date.parse(r.due_iso) / 1000 : 0;
    const done = button("Done", "link", async () => {
      const reply = await call("/api/reminders/status", { number: r.id, status: "done" });
      toast("Reminder", reply.ok ? `${r.id} is done: ${r.text}` : reply.body.error);
      showToday();
    });
    items.push({ at, time: r.overdue ? "Overdue" : (at ? clock(at) : "Today"), kind: r.overdue ? "overdue" : "reminder",
      title: `Reminder: ${r.text}`, action: done });
  }
  for (const c of x.commitments || []) {
    const when = new Date(c.due_at * 1000);
    const time = localDate(when) === today ? (c.has_time ? clock(c.due_at) : "Today") : when.toLocaleDateString([], { weekday: "long" });
    items.push({ at: c.due_at, time, kind: "commitment", title: `Commitment: ${c.text}`,
      action: c.private ? null : button("Plan time", "link", () => reuseWords(`plan time for ${c.text}`)) });
  }
  items.sort((a, b) => a.at - b.at);
  for (const item of items) {
    add(list, add(el("div", `due-row due-${item.kind}`), el("span", "due-time", item.time), el("span", "due-title", item.title),
      item.action || el("span")));
  }
  if (!items.length) add(due, el("p", "sub", "Nothing due today."));
  else due.append(list);
  if (!reminders.ok) add(due, el("p", "detail", "Reminders could not be read."));
  if (x.calendar) add(due, el("p", "note", `Calendar: ${x.calendar}.`));
  body.append(due);

  // ---- recent outcomes: one line, opened on a press
  const done = el("section", "today-block outcomes");
  if (away.ok) {
    const a = away.body;
    const failed = a.failed || 0;
    const finished = (a.ended || 0) - failed;
    const summary = a.ended ? `${finished} finished, ${failed} failed since this morning` : "Nothing has ended yet today.";
    const listed = el("ul", "today-outcomes");
    listed.hidden = true;
    for (const item of a.items || []) {
      const row = add(el("li"), el("span", "when", clock(item.at)), el("span", `outcome outcome-${item.outcome}`, item.outcome),
        el("span", "what", item.what));
      row.append(button("receipt", "link", () => receipt(item.trace)));
      listed.append(row);
    }
    const count = (a.items || []).length;
    const showWords = count < (a.ended || 0) ? `Show the last ${count}` : `Show all ${count}`;
    const toggle = button(showWords, "secondary", () => {
      listed.hidden = !listed.hidden;
      toggle.textContent = listed.hidden ? showWords : "Hide";
      toggle.setAttribute("aria-expanded", String(!listed.hidden));
    });
    toggle.setAttribute("aria-expanded", "false");
    add(done, add(el("div", "outcomes-line"), el("h2", null, "Recent outcomes"), el("span", "sub", summary), count ? toggle : null), listed);
  } else {
    add(done, add(el("div", "outcomes-line"), el("h2", null, "Recent outcomes"), el("span", "detail", away.body.error || "Not available here.")));
  }
  body.append(done);

  // ---- the briefing: opened only on a press, because reading it marks it as given
  const brief = x.briefing;
  const note = el("p", "note briefing-line");
  if (brief && brief.opened_today) {
    add(note, document.createTextNode(`Today's briefing was opened at ${clock(brief.last)}. `), button("Open it again", "link", () => VIEWS.briefing.open()));
  } else {
    add(note, document.createTextNode("Today's spoken briefing has not been opened. "), button("Open the briefing", "link", () => VIEWS.briefing.open()),
      document.createTextNode(" (opening it marks it as given)."));
  }
  body.append(note);
}

// A question's row: the gate's own question and what it would write, open or send; its
// conversation; what leaves and the way back. On the laptop it leads to the question itself; on
// the phone (its Today board) the card carries the answers, and what only the laptop may approve
// says so and offers only No, or reading it in full.
function questionRow(q, convo) {
  const gate = q.kind === "confirm" ? q.gate : null;
  const rows = new Map((gate && gate.summary) || []);
  const target = rows.get("Writes") || rows.get("Opens") || rows.get("Does") || "";
  const asks = gate ? (gate.title || "A step needs your answer") : "";
  const title = !gate ? (q.heard ? `“${q.heard}”` : questionLine(q))
    : state.remote || !target ? asks // the phone board asks the question itself
      : `${asks.replace(/\?$/, "")}: ${target.replace(/ \(new; never over a file\)$/, "")}`;
  const parts = [];
  if (convo) parts.push(`From the conversation “${convo.replace(/[.?!]+$/, "")}”.`);
  if (gate) {
    const sends = rows.get("Sends") || "Nothing leaves this laptop";
    parts.push(`${sends.charAt(0).toUpperCase()}${sends.slice(1)}; ${(rows.get("Undo") || gate.undo || "").replace(/^vesper undo/, "undo")}.`);
  }
  const when = q.at ? `asked ${clock(q.at)}` : "";
  if (!state.remote || !gate) {
    return todayRow("attention", title, parts.join(" "), when, button("Review", "primary", () => { closeDrawer(); bringQuestion(q); }));
  }
  const card = todayRow("attention phone-ask", title, q.always
    ? "This can't be taken back, so only the laptop can say yes. From here you can say no, or leave it waiting."
    : parts.join(" "), when, null);
  const answers = el("div", "card-answers");
  const no = button(gate.no || "No", "secondary", () => answerHere(q, false));
  if (q.always) add(answers, no, button("Read it in full", "secondary", () => { closeDrawer(); bringQuestion(q); }));
  else add(answers, no, button(state.fingerprint ? `${gate.yes || "Go ahead"}, with fingerprint` : (gate.yes || "Go ahead"), "primary", () => answerHere(q, true)));
  card.append(answers);
  return card;
}

// The phone's in-card answer: the question comes to the front and is answered there, through
// the same path as its own card (answer(): one answer, the fingerprint when enrolled).
async function answerHere(q, value) {
  bringQuestion(q);
  if (state.showing && state.showing.id === q.id) await answer(q, value);
  showToday();
}

// The question itself, on screen: the one already showing stays; one this page holds comes to the
// front; one it never saw (asked while it was closed) is asked here. Answering is the question's.
function bringQuestion(q) {
  if (state.showing && state.showing.id === q.id) return;
  const held = state.asked.find((a) => a.id === q.id);
  if (held) {
    state.asked = [held, ...state.asked.filter((a) => a.id !== q.id)];
    if (state.showing) state.asked.push(state.showing);
    state.showing = null;
    nextQuestion();
    return;
  }
  ask(q);
}

// ---- the bar's "Needs you": every question waiting on this page, each counted once
function updateNeeds() {
  refreshRailNeeds(); // menu.js: the rail says the same number
  const pill = $("needs-you");
  if (!pill) return;
  const ids = new Set(state.asked.map((q) => q.id));
  if (state.showing) ids.add(state.showing.id);
  pill.hidden = ids.size === 0;
  pill.textContent = `Needs you: ${ids.size}`;
  pill.setAttribute("aria-label", `${ids.size} question${ids.size === 1 ? "" : "s"} waiting for your answer`);
}

function wireNeeds() {
  const pill = $("needs-you");
  if (!pill) return;
  pill.addEventListener("click", () => {
    if (state.showing) { // the question is already up: bring the keyboard to it
      closeDrawer();
      const safe = $("sheet").querySelector("button.safe");
      if (safe) safe.focus();
      return;
    }
    showToday();
  });
}

// The page's opening view (the owner's start view, decided 2026-11-15): the conversation, with the
// box ready; Today instead when a question is already waiting as the page opens. The briefing opens
// as it always did when nothing is waiting.
async function openingView() {
  // The phone's tabs on the capture page lead here as /#today and /#more.
  const asked = location.hash;
  if (asked === "#today" || asked === "#more") {
    history.replaceState(null, "", location.pathname);
    if (asked === "#today") return showToday();
    return openMenu();
  }
  const tasks = await get("/api/tasks");
  if (tasks.ok && (tasks.body.questions || []).length) return showToday();
  return openingBriefing();
}
