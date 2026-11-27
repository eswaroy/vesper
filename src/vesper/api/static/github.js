"use strict";
// vesper ui: the GitHub tab (2026-11-27, documents/github-tab.md). The owner chose the "Vesper
// GitHub tab" canvas's board A, the command centre, shown on the paired phone too (the phone
// board), with the activity calendar.
//
// GET /api/github: the owner's account in one read (api/githubview.py), at most once a minute
// unless Refresh; GET /api/github/actions when the Actions tab opens. Nothing here changes
// anything by itself: every button is the words of a request ("merge pr 7 on ada/tool") sent
// through the request path, where the gate asks with the exact change, as typing them does; its
// question is shown over this page (app.js placeSheet), its answer lands in the conversation.
// A token is typed at a terminal and a switch is a command to copy, never a button here.
// Loaded after spaces.js (views.js names showGitHub) and before menu.js.

const GH = { tab: "overview", prTab: "review", issueTab: "assigned", data: null, actions: null,
  filter: "", pending: new Map(), loading: false, picked: {} };
const GH_TABS = [ // the laptop's (board A); a phone shows GH_PHONE_TABS (the phone board)
  ["overview", "Overview"], ["prs", "Pull requests"], ["issues", "Issues"], ["actions", "Actions"],
  ["repos", "Repositories"], ["machine", "This machine"], ["settings", "Settings"],
];
const GH_PHONE_TABS = [["overview", "Needs you"], ["prs", "PRs"], ["actions", "Checks"],
  ["issues", "Issues"], ["repos", "Repos"], ["settings", "Settings"]];
const GH_MARKS = { good: "✓", bad: "✕", warn: "!", cool: "›", muted: "·" };

// The phone board on the paired phone and in any window as narrow as one (menu.js's NARROW)
function ghPhone() {
  return document.body.classList.contains("tabbed") || onPhone() || matchMedia("(max-width: 720px)").matches;
}
// Crossing that width redraws the tab in the other board, keeping what it read
matchMedia("(max-width: 720px)").addEventListener("change", () => {
  if (state.drawer === "GitHub" && GH.data) ghRender($("drawer").querySelector(".drawer-body"));
});

async function showGitHub(fresh) {
  const body = state.drawer === "GitHub" ? $("drawer").querySelector(".drawer-body") : drawer("GitHub");
  body.classList.add("gh-page");
  if (!GH.data || fresh) {
    if (!GH.data) body.replaceChildren(ghLoading());
    GH.loading = true;
    ghHead(body);
    const reply = await get(`/api/github${fresh ? "?fresh=1" : ""}`);
    GH.loading = false;
    if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "GitHub is not available"));
    GH.data = reply.body;
  }
  ghRender(body);
}

function ghLoading() {
  const box = add(el("section", "gh-card gh-loading"), el("h2", null, "Reading GitHub…"),
    el("p", "gh-sub", "Your pull requests, checks, issues and repositories, in one request to GitHub."));
  for (const width of [70, 92, 55]) { const bar = el("div", "gh-bar"); bar.style.width = `${width}%`; box.append(bar); }
  return box;
}

function ghRender(body) {
  const d = GH.data;
  body.replaceChildren();
  ghHead(body);
  if (d.state === "no_token") return body.append(ghConnect());
  if (d.state === "refused") return body.append(ghRefused());
  if (d.state === "error") return body.append(add(el("section", "gh-card gh-state-bad"), el("h2", null, "GitHub did not answer"),
    el("p", "gh-sub", d.error || "Try Refresh in a moment.")));
  body.append(ghTabs());
  const panel = el("div", "gh-panel");
  panel.id = "gh-panel";
  panel.setAttribute("role", "tabpanel");
  body.append(panel);
  ghPanel(panel);
}

// ------------------------------------------------------------------ the head: who, tokens, when
function ghHead(body) {
  const old = body.querySelector(".gh-head");
  const d = GH.data || {};
  const head = el("div", "gh-head");
  const who = el("div", "gh-who");
  if (d.login) who.append(el("span", "gh-login", `@${d.login}`));
  const tokens = d.tokens || {};
  if (tokens.read === "works") who.append(ghChip("✓ Reading with your token", "good"));
  else if (tokens.read === "refused") who.append(ghChip("✕ GitHub refused your read token", "bad"));
  else if (tokens.read === "missing") who.append(ghChip("! No read token", "warn"));
  if (d.tokens) who.append(tokens.write ? ghChip("✓ Changing: write token stored", "good") : ghChip("! Changing: write token not stored", "warn"));
  if (d.commits_as && !ghPhone()) who.append(ghChip(`Commits as ${d.commits_as}`, "muted"));
  const when = el("span", "gh-when", GH.loading ? "Reading GitHub…" : d.read_ago !== undefined ? `Read from GitHub ${ghAgo(d.read_ago)}` : "");
  when.setAttribute("aria-live", "polite");
  const refresh = button(GH.loading ? "Reading…" : "Refresh", "secondary gh-refresh", () => showGitHub(true), "Read GitHub again now");
  refresh.disabled = GH.loading;
  add(head, who, add(el("div", "gh-right"), when, refresh));
  if (old) old.replaceWith(head); else body.prepend(head);
}

function ghAgo(seconds) {
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  return `${Math.round(seconds / 3600)} h ago`;
}

function ghChip(text, tone) { return el("span", `gh-chip tone-${tone || "muted"}`, text); }

function ghTabs() {
  const d = GH.data;
  const c = d.counts || {};
  const counts = { prs: [c.prs, c.review ? "warn" : "muted"], issues: [c.assigned, "muted"],
    actions: [c.failing ? `${c.failing} failing` : "", "bad"], repos: [c.repos, "muted"],
    machine: [(d.local || []).length, "muted"], overview: [ghPhone() ? (d.needs || []).length : "", "warn"] };
  const tabs = el("div", "gh-tabs");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "GitHub");
  const list = ghPhone() ? GH_PHONE_TABS : GH_TABS;
  if (!list.some(([key]) => key === GH.tab)) GH.tab = "overview";
  for (const [key, label] of list) {
    if (key === "machine" && !(d.local || []).length) continue;
    const tab = button("", "gh-tab", () => { GH.tab = key; ghRender($("drawer").querySelector(".drawer-body")); });
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-selected", String(GH.tab === key));
    tab.setAttribute("aria-controls", "gh-panel");
    tab.append(el("span", null, label));
    const [count, tone] = counts[key] || [];
    if (count) tab.append(ghChip(String(count), tone));
    tabs.append(tab);
  }
  // arrow keys move between tabs, as a tab list does
  tabs.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    const all = [...tabs.querySelectorAll(".gh-tab")];
    const at = all.indexOf(document.activeElement);
    if (at < 0) return;
    const next = all[(at + (event.key === "ArrowRight" ? 1 : all.length - 1)) % all.length];
    next.focus();
    next.click();
  });
  return tabs;
}

function ghPanel(panel) {
  const render = { overview: ghOverview, prs: ghPullRequests, issues: ghIssues, actions: ghActions,
    repos: ghRepos, machine: ghMachine, settings: ghSettings }[GH.tab] || ghOverview;
  render(panel);
}

// ------------------------------------------------------------------ buttons: words, through the gate
function ghButton(act) {
  const cls = act.primary ? "gh-btn gh-primary" : "gh-btn";
  const b = button(act.label, cls, (event) => ghAct(act, event.currentTarget), `Asks as: “${act.words.trim()}”`);
  if (act.disabled) { // a merge GitHub would refuse now: greyed, and why (also for a screen reader)
    b.disabled = true;
    b.title = act.disabled;
    b.setAttribute("aria-label", `${act.label.replace(/…$/, "")}: ${act.disabled}`);
  }
  return b;
}

function ghButtons(actions) {
  const box = el("div", "gh-actions");
  for (const act of actions || []) box.append(ghButton(act));
  return box;
}

async function ghAct(act, from) {
  if (act.kind === "review") return ghReviewMenu(act, from);
  if (act.kind === "fill") return ghFill(act.words);
  await ghSend(act.words, act.label);
}

// Words for the owner to finish (a comment, a commit message): the box takes them, the page closes.
function ghFill(words) {
  closeDrawer();
  const box = $("words");
  box.value = words;
  autosize();
  box.focus();
  const quote = words.lastIndexOf("''");
  const at = quote >= 0 ? quote + 1 : words.length;
  box.setSelectionRange(at, at);
}

// The request path itself (app.js's submit, without its per-request switches): the gate asks with
// the exact change over this page; the turn is in the conversation with its receipt.
async function ghSend(words, label) {
  const body = { text: words, dry_run: false, fresh: false, offline: false, out: null,
    model: state.model || "automatic", client_id: onPhone() ? crypto.randomUUID() : undefined, pasted: [] };
  const reply = await call("/api/request", body);
  if (!reply.ok) return toast("Not sent", reply.body.error || `status ${reply.status}`);
  fillSaid(turnFor(reply.body.rid), words, "ui", {}, []);
  GH.pending.set(reply.body.rid, { label, words });
  toast("Asked", `“${words}”. vesper asks before anything changes; the answer is in your conversation.`);
}

// Called by app.js showResult when any request ends: ours are said, and the tab read again.
function githubEnded(rid, view) {
  const asked = GH.pending.get(rid);
  if (!asked) return;
  GH.pending.delete(rid);
  const key = stateOfView(view);
  const known = TASK_STATES[key];
  toast(`${asked.label.replace(/…$/, "")}: ${known ? known.name : "ended"}`, view.headline || view.text || asked.words);
  if (state.drawer === "GitHub" && ["checked", "done", "partly"].includes(key)) showGitHub(true);
}

function ghReviewMenu(act, from) {
  const on = act.words.replace(/^review\s+/, "");
  const menu = el("div", "gh-menu");
  menu.setAttribute("role", "menu");
  const close = () => { menu.remove(); document.removeEventListener("keydown", escape); };
  const escape = (event) => { if (event.key === "Escape") { close(); from.focus(); } };
  const item = (label, fn) => { const b = button(label, "gh-menu-item", () => { close(); fn(); }); b.setAttribute("role", "menuitem"); return b; };
  add(menu, item("Approve…", () => ghSend(`approve ${on}`, "Approve")),
    item("Request changes…", () => ghFill(`request changes on ${on}: `)),
    item("Comment…", () => ghFill(`comment on ${on}: `)),
    item("Summarize it first", () => ghSend(`summarize ${on}`, "Summarize")));
  from.parentNode.append(menu);
  document.addEventListener("keydown", escape);
  menu.querySelector("button").focus();
}

// ------------------------------------------------------------------ Overview
function ghOverview(panel) {
  const d = GH.data;
  if (ghPhone()) return ghNeedsList(panel, true);
  const c = d.counts || {};
  const tiles = el("div", "gh-tiles");
  const tile = (n, label, note, mark, tone, go) => {
    const t = button("", `gh-tile tone-${tone}`, go);
    add(t, add(el("span", "gh-tile-top"), el("span", `gh-mark tone-${tone}${n ? " solid" : ""}`, mark), el("span", "gh-tile-n", n === null || n === undefined ? "–" : String(n))),
      el("span", "gh-tile-label", label), el("span", "gh-tile-note", note));
    return t;
  };
  const failing = (d.ci || []).filter((r) => r.checks_tone === "bad");
  add(tiles,
    tile(c.review, "Reviews asked of you", c.review ? "waiting on you" : "none waiting", "!", "warn", () => ghGo("prs", "review")),
    tile(c.ready, "Ready to merge", "checks pass, nothing asked", "✓", "good", () => ghGo("prs", "ready")),
    tile(c.failing, "Checks failing", failing.length ? `on ${failing.map((r) => r.repo.split("/")[1]).join(", ")}` : "on your default branches", "✕", "bad", () => ghGo("actions")),
    tile(c.assigned, "Issues assigned", c.assigned ? "to you" : "nothing assigned", "○", "cool", () => ghGo("issues", null, "assigned")),
    tile(c.alerts, "Security alerts", c.alerts === null ? "not readable with this token" : "Dependabot, open", "✓", c.alerts ? "bad" : "good", () => ghGo("repos")));
  const columns = el("div", "gh-columns");
  const needs = el("section", "gh-card gh-needs");
  add(needs, add(el("div", "gh-card-head"), el("h2", null, "Needs you"), el("span", "gh-sub", "most urgent first · every button asks before anything changes")));
  ghNeedsList(needs, false);
  const side = el("div", "gh-side");
  add(side, ghChecksCard(), ghActivityCard());
  add(columns, needs, side);
  add(panel, tiles, columns, ghAskCard());
}

function ghGo(tab, prTab, issueTab) {
  GH.tab = tab;
  if (prTab) { GH.prTab = prTab; GH.picked.prs = true; }
  if (issueTab) { GH.issueTab = issueTab; GH.picked.issues = true; }
  ghRender($("drawer").querySelector(".drawer-body"));
}

function ghNeedsList(box, phone) {
  const needs = GH.data.needs || [];
  if (!needs.length) {
    box.append(add(el("div", "gh-empty"), el("span", "gh-mark tone-good solid", "✓"),
      add(el("div"), el("strong", null, "Nothing needs you on GitHub"),
        el("p", "gh-sub", "No review asked of you, no failing checks, nothing to merge, nothing assigned."))));
    return;
  }
  const list = el("div", phone ? "gh-cards" : "gh-rows");
  for (const n of needs) {
    const row = el(phone ? "article" : "div", phone ? "gh-card gh-need-card" : "gh-row");
    const mark = el("span", `gh-mark tone-${n.tone} solid`, n.mark);
    mark.setAttribute("aria-hidden", "true");
    const text = el("div", "gh-row-text");
    add(text, el("span", `gh-kind tone-${n.tone}`, n.kind), ghTitle(n.title, n.url),
      add(el("span", "gh-sub"), el("span", "gh-mono", n.ref), ` · ${n.detail}`));
    if (phone) add(row, add(el("div", "gh-need-top"), mark, el("span", `gh-kind tone-${n.tone}`, n.kind)), ghTitle(n.title, n.url),
      el("span", "gh-sub gh-mono", n.ref), ghButtons(n.actions.slice(0, 2)));
    else add(row, mark, text, ghButtons(n.actions));
    list.append(row);
  }
  box.append(list);
  if (phone && onPhone()) box.append(el("p", "gh-sub gh-foot", "From the phone, vesper asks before every change, and anything that cannot be taken back (a merge, a push, a comment) is confirmed on the laptop."));
}

function ghTitle(title, url) {
  if (!url) return el("span", "gh-title", title);
  const a = el("a", "gh-title", title);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  a.title = "Open on GitHub";
  return a;
}

// GitHub's own page, in a new tab: a link, never a request (nothing is asked or changed)
function ghOnGitHub(url) {
  const a = el("a", "gh-btn gh-link", "On GitHub ↗");
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function ghHistory(marks, label) {
  const row = el("div", "gh-history");
  row.setAttribute("role", "img");
  row.setAttribute("aria-label", label);
  for (const m of marks) row.append(el("span", `gh-dot dot-${m}`, { y: "✓", n: "✕", r: "›", "-": "" }[m]));
  return row;
}

function ghChecksCard() {
  const card = el("section", "gh-card gh-checks");
  add(card, add(el("div", "gh-card-head"), el("h2", null, "Checks on your default branches"), el("span", "gh-sub", "last 30 days")));
  const repos = GH.data.ci || [];
  if (!repos.length) card.append(el("p", "gh-sub gh-pad", "None of your repositories was pushed to in the last 30 days."));
  for (const r of repos) {
    const row = el("div", "gh-check-row");
    add(row, add(el("div", "gh-check-top"), el("span", "gh-mono", r.repo), ghChip(r.checks, r.checks_tone)),
      add(el("div", "gh-check-bottom"), ghHistory(r.history, r.passed), el("span", "gh-sub", `${r.branch || "default"} · pushed ${r.pushed_ago}`)));
    card.append(row);
  }
  return card;
}

function ghActivityCard() {
  const a = GH.data.activity || {};
  const card = el("section", "gh-card gh-activity");
  add(card, add(el("div", "gh-card-head"), el("h2", null, "Your activity"), el("span", "gh-sub", "contributions, last 26 weeks")));
  const holder = el("div", "gh-calendar-holder");
  holder.append(ghCalendar(a.weeks || []));
  const stat = (n, label) => add(el("div", "gh-stat"), el("span", "gh-stat-n", String(n)), el("span", "gh-sub", label));
  add(card, holder, add(el("div", "gh-legend"), el("span", "gh-sub", "Less"),
    ...[0, 1, 2, 3, 4].map((l) => el("span", `gh-cell gh-lv-${l}`)), el("span", "gh-sub", "More")),
  add(el("div", "gh-stats"), stat(a.this_week || 0, "this week"), stat(`${a.streak || 0} ${a.streak === 1 ? "day" : "days"}`, "current streak"),
    stat(a.merged_30 || 0, "pull requests merged, 30 days")));
  return card;
}

// The calendar (2026-11-27, the owner: "when i keep my cursor on a day, i want to see how many
// commits i did that day, just like GitHub"): weeks as columns, Sunday on top, fitted to the card
// (no scrollbar); a day's commits (GET /api/github/commits, GitHub's commit search: private
// repositories too) and contributions shown in a tip on hover, on tap, and with the arrow keys.
function ghCalendar(weeks) {
  const grid = el("div", "gh-calendar");
  grid.style.gridTemplateColumns = `repeat(${weeks.length || 1}, minmax(0, 1fr))`;
  grid.tabIndex = 0;
  grid.setAttribute("role", "grid");
  grid.setAttribute("aria-label", "Your contributions, day by day: use the arrow keys");
  const cells = [];
  weeks.forEach((week, w) => week.forEach((day, d) => {
    const cell = el("span", `gh-cell gh-lv-${day ? day.level : "none"}`);
    cell.style.gridColumn = String(w + 1);
    cell.style.gridRow = String(d + 1);
    if (day) {
      cell.dataset.date = day.date;
      cell.dataset.count = String(day.count);
      cells.push(cell);
    }
    grid.append(cell);
  }));
  const tip = el("div", "gh-tip");
  tip.hidden = true;
  tip.setAttribute("role", "status");
  let active = -1;
  const show = (cell) => {
    if (!cell || !cell.dataset.date) return;
    active = cells.indexOf(cell);
    for (const c of cells) c.classList.toggle("gh-active", c === cell);
    tip.replaceChildren(...ghDayWords(cell.dataset.date, Number(cell.dataset.count)));
    tip.hidden = false;
    const box = grid.getBoundingClientRect();
    const at = cell.getBoundingClientRect();
    const left = Math.min(Math.max(at.left - box.left + at.width / 2, 70), box.width - 70);
    tip.style.left = `${left}px`;
    tip.style.top = `${at.top - box.top - 8}px`;
  };
  const hide = () => { tip.hidden = true; for (const c of cells) c.classList.remove("gh-active"); };
  grid.addEventListener("mouseover", (event) => show(event.target.closest(".gh-cell")));
  grid.addEventListener("mouseleave", hide);
  grid.addEventListener("click", (event) => show(event.target.closest(".gh-cell"))); // a phone's tap
  grid.addEventListener("blur", hide);
  grid.addEventListener("keydown", (event) => {
    const step = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -7, ArrowRight: 7 }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const next = active < 0 ? cells.length - 1 : Math.min(Math.max(active + step, 0), cells.length - 1);
    show(cells[next]);
  });
  grid.addEventListener("focus", () => { if (active < 0) show(cells[cells.length - 1]); });
  const wrap = add(el("div", "gh-calendar-wrap"), grid, tip);
  ghCommitDays().then(() => { if (!tip.hidden && cells[active]) show(cells[active]); });
  return wrap;
}

// What one day says: commits (when read), then contributions, then the date in words
function ghDayWords(date, contributions) {
  const day = new Date(`${date}T12:00:00`);
  const said = day.toLocaleDateString([], { weekday: "short", day: "numeric", month: "long", year: "numeric" });
  const commits = GH.commitDays ? GH.commitDays.days[date] || 0 : null;
  const plural = (n, word) => (n ? `${n} ${word}${n === 1 ? "" : "s"}` : `No ${word}s`);
  const top = commits === null ? (GH.commitDays === undefined ? "Reading commits…" : plural(contributions, "contribution"))
    : plural(commits, "commit");
  const lines = [el("strong", null, top)];
  if (commits !== null) lines.push(el("span", null, plural(contributions, "contribution")));
  lines.push(el("span", "gh-tip-date", said));
  return lines;
}

// The owner's commits per day, read once (the server keeps them ten minutes)
async function ghCommitDays() {
  if (GH.commitDays !== undefined) return GH.commitDays;
  if (!GH.commitsAsked) {
    GH.commitsAsked = get("/api/github/commits").then((reply) => {
      GH.commitDays = reply.ok && reply.body.state === "ok" ? reply.body : null;
      return GH.commitDays;
    });
  }
  return GH.commitsAsked;
}

function ghAskCard() {
  const card = el("section", "gh-card gh-ask");
  const form = el("form", "gh-ask-row");
  const label = el("label", "gh-ask-label", "Ask about GitHub");
  const input = el("input", "gh-input");
  input.id = "gh-ask";
  label.htmlFor = "gh-ask";
  input.placeholder = "e.g. why did ci fail on my last push · open a pr titled 'Risk limits' · my review queue";
  input.autocomplete = "off";
  const send = button("Ask", "gh-btn gh-primary", () => form.requestSubmit());
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const words = input.value.trim();
    if (words) { input.value = ""; ghSend(words, "Asked"); }
  });
  add(form, label, input, send);
  const chips = el("div", "gh-phrases");
  for (const phrase of GH.data.phrases || []) chips.append(button(phrase, "gh-phrase", () => ghSend(phrase, phrase)));
  const every = el("div", "gh-every");
  every.hidden = true;
  for (const [group, phrases] of GH.data.all_phrases || []) {
    add(every, el("h3", null, group), add(el("div", "gh-phrases"), ...phrases.map((p) => button(p, "gh-phrase", () => ghFill(p)))));
  }
  const toggle = button("Everything vesper understands", "link", () => {
    every.hidden = !every.hidden;
    toggle.setAttribute("aria-expanded", String(!every.hidden));
  });
  toggle.setAttribute("aria-expanded", "false");
  chips.append(toggle);
  add(card, form, chips, every);
  return card;
}

// ------------------------------------------------------------------ Pull requests
function ghPullRequests(panel) {
  const prs = GH.data.prs || [];
  const filters = [["review", "Your review asked", (p) => p.group === "review"], ["mine", "Yours", (p) => p.group === "mine"],
    ["ready", "Ready to merge", (p) => p.ready && p.group !== "review"], ["drafts", "Drafts", (p) => p.draft],
    ["theirs", "Others' on your repositories", (p) => p.group === "theirs"]];
  if (!GH.picked.prs) { // the first filter with something in it, unless the owner picked one
    const first = filters.find(([, , keep]) => prs.some(keep));
    if (first) GH.prTab = first[0];
  }
  const bar = el("div", "gh-segs");
  for (const [key, label, keep] of filters) {
    const n = prs.filter(keep).length;
    if (key === "theirs" && !n) continue;
    const seg = button(`${label} · ${n}`, "gh-seg", () => { GH.prTab = key; GH.picked.prs = true; ghRender($("drawer").querySelector(".drawer-body")); });
    seg.setAttribute("aria-pressed", String(GH.prTab === key));
    bar.append(seg);
  }
  bar.append(add(el("span", "gh-spacer")), ghButton({ label: "Open a pull request…", words: "open a pull request titled ''", kind: "fill" }));
  const keep = (filters.find(([key]) => key === GH.prTab) || filters[0])[2];
  const shown = prs.filter(keep);
  const card = el("section", "gh-card gh-list");
  if (!shown.length) card.append(el("p", "gh-sub gh-pad", { review: "No review is asked of you.", mine: "You have no pull request open.",
    ready: "Nothing is ready to merge.", drafts: "No drafts.", theirs: "None." }[GH.prTab] || "None."));
  for (const p of shown) {
    const row = el("div", "gh-row gh-pr");
    const text = add(el("div", "gh-row-text"), ghTitle(p.title, p.url),
      add(el("span", "gh-sub"), el("span", "gh-mono", p.ref), ` · by ${p.by} · ${p.updated} · `, el("span", "gh-mono", p.diff)));
    const chips = add(el("div", "gh-chips"), ghChip(p.review, p.review_tone), ghChip(p.checks, p.checks_tone), ghChip(p.merge, p.merge_tone));
    const buttons = ghButtons(p.actions);
    if (p.url) buttons.append(ghOnGitHub(p.url));
    add(row, text, chips, buttons);
    card.append(row);
  }
  add(panel, bar, card, el("p", "gh-sub gh-foot", "Ready to merge means: checks passing, no change requested, no conflict, GitHub says it can merge. Merging sends the head commit vesper read, so a later push makes GitHub refuse instead of merging something you did not see."));
}

// ------------------------------------------------------------------ Issues
function ghIssues(panel) {
  const issues = GH.data.issues || {};
  if (!GH.picked.issues) {
    const first = ["assigned", "created", "mentioned"].find((key) => (issues[key] || []).length);
    if (first) GH.issueTab = first;
  }
  const bar = el("div", "gh-segs");
  for (const [key, label] of [["assigned", "Assigned to you"], ["created", "You opened"], ["mentioned", "Mention you"]]) {
    const seg = button(`${label} · ${(issues[key] || []).length}`, "gh-seg", () => { GH.issueTab = key; GH.picked.issues = true; ghRender($("drawer").querySelector(".drawer-body")); });
    seg.setAttribute("aria-pressed", String(GH.issueTab === key));
    bar.append(seg);
  }
  const first = (GH.data.repos || [])[0];
  bar.append(el("span", "gh-spacer"), ghButton({ label: "New issue…", kind: "fill",
    words: first ? `open an issue titled '' on ${first.repo}` : "open an issue titled '' on " }));
  const card = el("section", "gh-card gh-list");
  const shown = issues[GH.issueTab] || [];
  if (!shown.length) card.append(el("p", "gh-sub gh-pad", "None open."));
  for (const i of shown) {
    const row = el("div", "gh-row");
    const mark = el("span", "gh-mark tone-good", "○");
    mark.setAttribute("aria-hidden", "true");
    const text = add(el("div", "gh-row-text"), ghTitle(i.title, i.url), add(el("span", "gh-sub"), el("span", "gh-mono", i.ref), ` · ${i.detail}`));
    add(row, mark, text, add(el("div", "gh-chips"), ...i.labels.map((l) => ghChip(l, "warn"))), ghButtons(i.actions));
    card.append(row);
  }
  add(panel, bar, card);
}

// ------------------------------------------------------------------ Actions (read when opened)
async function ghActions(panel) {
  if (ghPhone()) panel.append(ghChecksCard());
  const holder = el("div", "gh-actions-tab");
  panel.append(holder);
  if (!GH.actions) {
    holder.append(ghLoading());
    const reply = await get("/api/github/actions");
    if (!reply.ok) return holder.replaceChildren(el("p", "detail", reply.body.error || "not available"));
    GH.actions = reply.body;
  }
  const a = GH.actions;
  holder.replaceChildren();
  if (a.failed) {
    const f = a.failed;
    const card = el("section", "gh-card gh-failed");
    add(card, add(el("div", "gh-card-head"), el("span", "gh-mark tone-bad solid", "✕"), ghTitle(`${f.name} failed on ${f.repo} · ${f.branch}`, f.url),
      el("span", "gh-sub", `${(f.jobs || []).length ? `${f.jobs.length} failed · ` : ""}${f.when}`)));
    if ((f.jobs || []).length) card.append(el("p", "gh-sub", f.jobs.join("; ")));
    if ((f.lines || []).length) card.append(el("pre", "gh-log", f.lines.join("\n")));
    card.append(ghButtons(f.actions));
    holder.append(card);
  } else {
    holder.append(add(el("div", "gh-empty gh-card"), el("span", "gh-mark tone-good solid", "✓"),
      add(el("div"), el("strong", null, "No failed run lately"), el("p", "gh-sub", "on your most recently pushed repositories"))));
  }
  const runs = el("section", "gh-card gh-list");
  add(runs, add(el("div", "gh-card-head"), el("h2", null, "Recent runs"), el("span", "gh-sub", "your most recently pushed repositories, newest first")));
  if (!(a.runs || []).length) runs.append(el("p", "gh-sub gh-pad", "No GitHub Actions runs."));
  for (const r of a.runs || []) {
    const row = el("div", "gh-row");
    add(row, el("span", `gh-mark tone-${r.tone} solid`, GH_MARKS[r.tone] || "·"),
      add(el("div", "gh-row-text"), ghTitle(r.name, r.url), add(el("span", "gh-sub"), el("span", "gh-mono", r.repo), ` · ${r.branch} · ${r.when}`)),
      ghChip(r.state, r.tone));
    runs.append(row);
  }
  holder.append(runs);
  if ((a.workflows || []).length) {
    const flows = el("section", "gh-card gh-pad");
    add(flows, add(el("div", "gh-card-head"), el("h2", null, "Workflows you can start"), el("span", "gh-sub", "asked first; only a workflow that allows starting by hand runs")),
      ghButtons(a.workflows.map((w) => w.action)));
    holder.append(flows);
  }
}

// ------------------------------------------------------------------ Repositories
function ghRepos(panel) {
  const repos = GH.data.repos || [];
  const bar = el("div", "gh-segs");
  const input = el("input", "gh-input gh-filter");
  input.placeholder = "Filter your repositories";
  input.setAttribute("aria-label", "Filter your repositories");
  input.value = GH.filter;
  const grid = el("div", "gh-grid");
  const draw = () => {
    grid.replaceChildren();
    const words = GH.filter.toLowerCase();
    const shown = repos.filter((r) => !words || `${r.repo} ${r.about} ${r.language}`.toLowerCase().includes(words));
    if (!shown.length) grid.append(el("p", "gh-sub", "No repository matches."));
    for (const r of shown) {
      const card = el("article", "gh-card gh-repo");
      const [owner, name] = r.repo.split("/");
      const title = ghTitle(owner === GH.data.login ? name : r.repo, r.url); // your own: the name alone
      title.title = r.repo;
      const ran = r.history.some((m) => m !== "-");
      add(card, add(el("div", "gh-repo-top"), title, ghChip(r.private ? "Private" : "Public", "muted")),
        r.about ? el("p", "gh-sub", r.about) : null,
        add(el("div", "gh-facts"), r.language ? el("span", null, r.language) : null, el("span", null, `★ ${r.stars}`),
          el("span", null, `${r.prs} open PR${r.prs === 1 ? "" : "s"}`), el("span", null, `${r.issues} issue${r.issues === 1 ? "" : "s"}`),
          r.alerts ? el("span", "tone-bad", `${r.alerts} alert${r.alerts === 1 ? "" : "s"}`) : null),
        add(el("div", "gh-check-bottom"), ghChip(r.checks, r.checks_tone), ran ? ghHistory(r.history, r.passed) : null,
          el("span", "gh-sub", `pushed ${r.pushed_ago}`)),
        ghButtons(r.actions.filter((a) => a.label !== "Checks").slice(0, ghPhone() ? 2 : 3)));
      grid.append(card);
    }
  };
  input.addEventListener("input", () => { GH.filter = input.value; draw(); });
  add(bar, input, el("span", "gh-spacer"),
    ghButton({ label: "New repository…", words: "create a new private repository called ", kind: "fill" }),
    ghButton({ label: "Fork one…", words: "fork ", kind: "fill" }));
  draw();
  const total = (GH.data.counts || {}).repos || repos.length;
  add(panel, bar, grid, total > repos.length ? el("p", "gh-sub gh-foot", `The ${repos.length} most recently pushed of your ${total} repositories.`) : null);
}

// ------------------------------------------------------------------ This machine
function ghMachine(panel) {
  panel.append(el("p", "gh-sub gh-lead", "Your repositories on this laptop (your projects' folders, and vesper's own). Pushes go only through pull requests: the default branch is never pushed, and a commit on it goes on a new branch."));
  for (const l of GH.data.local || []) {
    const card = el("article", "gh-card gh-local");
    add(card, add(el("div", "gh-local-name"), el("strong", null, l.name), el("span", "gh-sub gh-mono", l.path)),
      add(el("div", "gh-local-state"), add(el("span"), el("span", "gh-sub", "branch "), el("span", "gh-mono", l.branch)),
        el("span", l.dirty ? "gh-sub tone-warn" : "gh-sub", `${l.sync} · ${l.changes}`)),
      ghButtons(l.actions));
    panel.append(card);
  }
}

// ------------------------------------------------------------------ Settings
function ghSettings(panel) {
  const d = GH.data;
  const grid = el("div", "gh-settings");
  const copyLine = (command) => add(el("div", "gh-copy"), el("code", "gh-mono", command), copyButton(command));
  const tokens = d.tokens || {};
  add(grid,
    add(el("section", "gh-card gh-pad"), el("h2", null, "Tokens"),
      add(el("div", "gh-setting"), el("strong", null, "Reading · github_token"),
        el("span", "gh-sub", { works: "✓ stored, GitHub accepts it", refused: "✕ GitHub refused it: make a new one", missing: "not stored", stored: "stored" }[tokens.read] || "")),
      add(el("div", "gh-setting"), el("strong", null, "Changing · github_write_token"),
        el("span", "gh-sub", tokens.write ? "✓ stored: changes still ask you first, every time" : "not stored: nothing can be changed on GitHub until you add it")),
      copyLine("vesper github setup"), el("p", "gh-sub", "A token is typed at a terminal, never on this page.")),
    add(el("section", "gh-card gh-pad"), el("h2", null, "Notices"),
      el("p", "gh-sub", d.notices && d.notices.enabled ? "On: vesper checks every 15 minutes and tells you about a review asked of you, your pull request approved, changes requested or checks failing."
        : "Off. When on, vesper checks every 15 minutes and tells you about a review asked of you, your pull request approved, changes requested or checks failing."),
      copyLine((d.notices || {}).command || "vesper triggers enable attention.github")),
    ghChangedCard(),
    add(el("section", "gh-card gh-pad"), el("h2", null, "Never done by vesper"),
      el("p", "gh-sub", "Force pushes, deleting a repository, branch protection, collaborators, secrets, webhooks, merging without asking, and any change from voice, the phone alone, a trigger or another agent.")));
  panel.append(grid);
}

function ghChangedCard() {
  const card = el("section", "gh-card gh-pad");
  card.append(el("h2", null, "What vesper changed on GitHub"));
  const changed = GH.data.changed || [];
  if (!changed.length) card.append(el("p", "gh-sub", "Nothing yet."));
  for (const c of changed) {
    const row = el("div", "gh-row gh-changed");
    const when = new Date(c.at * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    add(row, add(el("div", "gh-row-text"), el("span", null, c.what), el("span", "gh-sub", `${when} · ${c.undoable ? "can be undone" : "cannot be taken back"}`)),
      add(el("div", "gh-actions"), button("Receipt", "gh-btn", () => openReceipt(c.trace)),
        c.undoable && !ghPhone() ? button("Undo…", "gh-btn", () => undo({ trace: c.trace }), "Shows exactly what it will put back and asks first") : null));
    card.append(row);
  }
  return card;
}

function openReceipt(trace) {
  return receipt(trace); // views.js: `vesper trace ID --receipt`, word for word
}
