"use strict";
// vesper ui: the prompt's colon commands as views (2026-10-04; api/views.py on the server).
// Each one shows what the terminal's own command prints or returns. Loaded after app.js and
// uses its helpers (el, add, list, call, get, toast, state, $).

const VIEWS = {
  undo: { title: "Undo", open: showUndo },
  jobs: { title: "Jobs", open: showJobs },
  triggers: { title: "Triggers", open: showTriggers },
  briefing: { title: "Briefing", open: () => showText("/api/briefing", "Briefing") },
  models: { title: "Models", open: () => showText("/api/models", "Models") },
  gaps: { title: "Wish list", open: () => showText("/api/gaps", "Wish list") },
  reports: { title: "Reports", open: showReports },
  help: { title: "Help", open: showHelp },
};

// ------------------------------------------------------------------ the drawer
function drawer(title) {
  const box = $("drawer");
  box.replaceChildren();
  const close = el("button", "close", "×");
  close.type = "button";
  close.title = "Close (Esc)";
  close.addEventListener("click", closeDrawer);
  add(box, add(el("header"), el("h2", null, title), close));
  const body = el("div", "drawer-body");
  box.append(body);
  box.hidden = false;
  state.drawer = title;
  for (const b of document.querySelectorAll("#tools button")) b.setAttribute("aria-pressed", String(b.textContent === title));
  return body;
}

function closeDrawer() {
  $("drawer").hidden = true;
  state.drawer = null;
  clearTimeout(state.drawerTimer);
  for (const b of document.querySelectorAll("#tools button")) b.setAttribute("aria-pressed", "false");
}

function wireTools() {
  const nav = $("tools");
  for (const [name, view] of Object.entries(VIEWS)) {
    const b = el("button", null, view.title);
    b.type = "button";
    b.addEventListener("click", () => (state.drawer === view.title ? closeDrawer() : view.open()));
    nav.append(b);
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !event.defaultPrevented && !state.showing && state.drawer) closeDrawer();
  });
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
      [":good / :bad", "rate the last answer or action"],
      [":gaps", "what you asked for that vesper cannot do yet"],
      [":models", "which models vesper can use"],
      [":briefing", "what happened since you were last here"],
      [":jobs, :triggers", "long work, and the ambient triggers"],
      [":ask <question>", "ask a hosted model directly (free tier: nothing private, please)"],
      [":compare <question>", "ask each model the same question, blind, and pick the better answer"],
    ], ([c, d]) => [el("code", null, c), el("span", "desc", `  ${d}`)]),
    el("h3", null, "Keys:"),
    list(["Enter sends; Shift+Enter starts a new line", "Escape answers No to a question, and closes this panel",
      "Click “vesper” in the corner: how smoothly the sky is drawn here"], (s) => el("span", null, s)),
  );
}

// ------------------------------------------------------------------ on each request
function turnActions(turn, view) {
  if (!view.trace) return;
  const actions = el("span", "actions");
  const rate = (verdict) => async () => {
    const r = await call("/api/rate", { trace: view.trace, verdict });
    toast("Rated", r.ok ? r.body.said : r.body.error);
  };
  add(actions,
    button("why", "link", () => why(view.trace)),
    button("good", "link", rate(1)),
    button("bad", "link", rate(-1)));
  if ((view.fields || []).some((f) => f.display === "changes")) add(actions, button("undo", "link", () => undo({ trace: view.trace })));
  turn.meta.append(actions);
  state.lastTrace = view.trace;
}

async function why(trace) {
  const body = drawer("Why");
  const reply = await get(`/api/why?trace=${encodeURIComponent(trace)}`);
  body.replaceChildren(reply.ok ? el("pre", "text", reply.body.text) : el("p", "detail", reply.body.error));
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
    case "good":
    case "bad":
      if (!last) return toast("Nothing to rate yet", "make a request first");
      return call("/api/rate", { trace: last, verdict: name.toLowerCase() === "good" ? 1 : -1 })
        .then((r) => toast("Rated", r.ok ? r.body.said : r.body.error));
    case "gaps": return VIEWS.gaps.open();
    case "models": return VIEWS.models.open();
    case "briefing": return VIEWS.briefing.open();
    case "jobs": return VIEWS.jobs.open();
    case "triggers": return VIEWS.triggers.open();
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
