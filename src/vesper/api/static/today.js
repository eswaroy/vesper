"use strict";
// vesper ui: Today, a list of decisions (2026-11-15, documents/ui-next-level-plan.md section 4).
//
// In the plan's order: what needs you, what is in progress, what is due, then the day's outcomes
// folded away. Read from what the server already serves (/api/tasks, /api/reminders, /api/away),
// each reader's own words, when Today opens or is refreshed: nothing here polls. Opening Today
// never opens the briefing (reading it marks it as given) and never reads the wish list. A row
// leads somewhere specific; answering a question still happens in the question itself, through
// the gate. Loaded after views.js (whose VIEWS lists it) and phoneviews.js, whose helpers it uses.

// A question as one line: what it asks, in the gate's own words where there is a gate.
function questionLine(q) {
  if (q.kind === "confirm" && q.gate) return q.gate.headline || "A step needs your answer";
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

async function showToday() {
  const body = state.drawer === "Today" ? $("drawer").querySelector(".drawer-body") : drawer("Today");
  if (!body.childElementCount) body.append(el("p", "sub", "Reading what is waiting…"));
  const midnight = new Date();
  midnight.setHours(0, 0, 0, 0);
  const [tasks, reminders, away] = await Promise.all([
    get("/api/tasks"), get("/api/reminders"), get(`/api/away?since=${Math.floor(midnight / 1000)}`)]);
  if (state.drawer !== "Today") return; // closed while it was being read
  body.replaceChildren();
  const read = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  add(body, add(el("div", "today-head"), el("span", "sub", `Read at ${read}`),
    button("Refresh", "link", () => showToday())));
  if (!tasks.ok) {
    add(body, el("p", "detail", tasks.body.error || "What is going on could not be read."));
    return;
  }
  const t = tasks.body;

  // ---- needs you: each question once, oldest first; the question itself answers it
  const questions = [];
  const seen = new Set();
  for (const q of t.questions || []) if (!seen.has(q.id)) { seen.add(q.id); questions.push(q); }
  const needs = el("section", "today-block needs");
  add(needs, el("h3", null, questions.length ? `Needs you (${questions.length})` : "Needs you"));
  if (!questions.length) add(needs, el("p", "sub", "Nothing is waiting for your answer."));
  // A question is named by its request's own words (what you asked), with the gate's first reason
  // under it; the gate's opening line ("X asks first, because:") says nothing on its own.
  const asked = new Map((t.running || []).map((r) => [r.rid, r.text]));
  for (const q of questions) {
    const words = asked.get(q.rid) || questionLine(q);
    const why = q.kind === "confirm" && q.gate && q.gate.reasons && q.gate.reasons.length
      ? `Asks first: ${q.gate.reasons[0]}` : questionLine(q);
    const line = add(el("div", "today-row attention"), add(el("div", "today-what"),
      el("span", "today-title", q.heard ? `“${q.heard}”` : words), el("span", "sub", why)));
    add(line, button("Answer", "primary small", () => { closeDrawer(); bringQuestion(q); }));
    needs.append(line);
  }
  if (t.inbox && t.inbox.new) {
    needs.append(add(el("div", "today-row"), add(el("div", "today-what"),
      el("span", "today-title", `${t.inbox.new} captured on your phone, waiting for Run`),
      el("span", "sub", "Nothing runs until you press Run.")), button("Open inbox", "secondary small", () => showInbox())));
  }
  if (t.inbox && t.inbox.expired) { // a capture is kept 30 days unrun, then said to have lapsed
    needs.append(add(el("div", "today-row"), add(el("div", "today-what"),
      el("span", "today-title", `${t.inbox.expired} capture${t.inbox.expired === 1 ? "" : "s"} lapsed without being run`),
      el("span", "sub", "Kept 30 days, then never run. Capture it again to do it.")), button("Open inbox", "link", () => showInbox())));
  }
  body.append(needs);

  // ---- in progress: what is running now, and longer work; each with what can be done to it
  const going = el("section", "today-block");
  add(going, el("h3", null, "In progress"));
  const waitingOn = new Set(questions.map((q) => q.rid));
  for (const r of (t.running || []).filter((x) => !waitingOn.has(x.rid))) { // a waiting one is above
    const stop = button("Stop after this step", "link", async (event) => {
      event.target.disabled = true;
      const reply = await call("/api/request/stop", { rid: r.rid });
      event.target.textContent = reply.ok ? "Stop asked: the step in flight may still finish" : (reply.body.error || "Not stopped");
    });
    going.append(add(el("div", "today-row running"), add(el("div", "today-what"),
      el("span", "today-title", r.text), el("span", "sub", `Started ${plainAge(r.age_s)}`)), stop));
  }
  for (const j of t.jobs || []) {
    const cancel = button("Cancel", "link", async () => { await call("/api/jobs/cancel", { job: j.id }); showToday(); });
    going.append(add(el("div", "today-row running"), add(el("div", "today-what"),
      el("span", "today-title", `${j.capability}: ${j.state}`),
      el("span", "sub", [j.note, typeof j.age_s === "number" ? `queued ${plainAge(j.age_s)}` : null].filter(Boolean).join("; ") || "Longer work, in the background")),
    cancel));
  }
  // A capture from the phone after Run (memory/inbox.py's states): running with the rest.
  if (t.inbox && t.inbox.running) {
    going.append(add(el("div", "today-row running"), add(el("div", "today-what"),
      el("span", "today-title", `${t.inbox.running} capture${t.inbox.running === 1 ? "" : "s"} from your phone, running`),
      el("span", "sub", "You pressed Run; each went through the gate as a request.")), button("Open inbox", "link", () => showInbox())));
  }
  if (!going.querySelector(".today-row")) add(going, el("p", "sub", "Nothing is running."));
  body.append(going);

  // ---- due: reminders overdue or due today
  const due = el("section", "today-block");
  add(due, el("h3", null, "Due"));
  const today = localDate();
  const dueNow = reminders.ok ? reminders.body.reminders.filter((r) => r.status === "open"
    && (r.overdue || (r.due_iso || "").startsWith(today))) : [];
  if (!reminders.ok) add(due, el("p", "detail", "Reminders could not be read."));
  else if (!dueNow.length) add(due, el("p", "sub", "Nothing due today."));
  for (const r of dueNow) {
    const done = button("Done", "secondary small", async () => {
      const reply = await call("/api/reminders/status", { number: r.id, status: "done" });
      toast("Reminder", reply.ok ? `${r.id} is done: ${r.text}` : reply.body.error);
      showToday();
    });
    due.append(add(el("div", r.overdue ? "today-row overdue" : "today-row"), add(el("div", "today-what"),
      el("span", "today-title", r.text), el("span", "sub", r.overdue ? `${r.due}, overdue` : r.due)), done));
  }
  body.append(due);

  // ---- recent outcomes: folded away, opened on a press
  const done = el("section", "today-block outcomes");
  if (away.ok) {
    const a = away.body;
    const summary = a.ended ? `${a.ended} ended since midnight${a.failed ? `, ${a.failed} of them failed or blocked` : ""}` : "Nothing has ended yet today.";
    const list = el("ul", "today-outcomes");
    list.hidden = true;
    for (const item of a.items || []) {
      const row = add(el("li"), el("span", "when", clock(item.at)), el("span", `outcome outcome-${item.outcome}`, item.outcome),
        el("span", "what", item.what));
      row.append(button("receipt", "link", () => receipt(item.trace)));
      list.append(row);
    }
    const toggle = button("Show", "link", () => {
      list.hidden = !list.hidden;
      toggle.textContent = list.hidden ? "Show" : "Hide";
      toggle.setAttribute("aria-expanded", String(!list.hidden));
    });
    toggle.setAttribute("aria-expanded", "false");
    add(done, add(el("div", "today-head"), el("h3", null, "Recent outcomes"), a.items && a.items.length ? toggle : null),
      el("p", "sub", summary), list);
  } else {
    add(done, el("h3", null, "Recent outcomes"), el("p", "detail", away.body.error || "Not available here."));
  }
  body.append(done);

  add(body, add(el("p", "note"), document.createTextNode("Today's briefing is not opened from here, because reading it marks it as given: "),
    button("Open the briefing", "link", () => VIEWS.briefing.open())));
}

// The question itself, on screen: the one already showing stays; one this page holds comes to the
// front; one it never saw (asked while it was closed) is asked here. Answering is the question's.
function bringQuestion(q) {
  if (state.showing && state.showing.id === q.id) return;
  const held = state.asked.find((a) => a.id === q.id);
  if (held) {
    state.asked = [held, ...state.asked.filter((a) => a.id !== q.id)];
    if (!state.showing) nextQuestion();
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
  const tasks = await get("/api/tasks");
  if (tasks.ok && (tasks.body.questions || []).length) return showToday();
  return openingBriefing();
}
