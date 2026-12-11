// What the phone sees beyond the conversation (W13, documents/phone-continuity.md): the tasks going
// now, what was handed in, a coding agent's work, and setting up its fingerprint and notifications.
// Loaded after views.js, whose helpers it uses. Everything here reads and presses: what runs goes
// through the normal gate, and a capture runs only on its own press.
"use strict";

function plainAge(seconds) {
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}

// ------------------------------------------------------------------ now
async function showNow() {
  const body = state.drawer === "Now" ? $("drawer").querySelector(".drawer-body") : drawer("Now");
  const reply = await get("/api/tasks");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const t = reply.body;
  body.replaceChildren();
  const laptop = t.laptop || {};
  add(body, el("p", "sub", [laptop.plugged_in ? "Your laptop is plugged in" : "Your laptop is on battery",
    laptop.reachable_mode ? "stays awake while plugged in" : "sleeps when its lid closes",
    laptop.temperature ? `${Math.round(laptop.temperature)} °C` : null].filter(Boolean).join(" · ")));
  if (t.questions.length) {
    add(body, el("h3", null, "Waiting for you"));
    for (const q of t.questions) {
      const plan = q.gate ? (q.gate.plan || q.gate.capability || "A step needs your answer") : "A question is waiting";
      add(body, el("p", "what", plan));
    }
    add(body, el("p", "note", "The question itself is in the conversation."));
  }
  if (t.running.length) {
    add(body, el("h3", null, "Going now"));
    for (const r of t.running) {
      add(body, add(el("div", "row-line"), el("span", "what", r.text),
        button("Stop after this step", "link", async () => { await call("/api/request/stop", { rid: r.rid }); showNow(); })));
    }
  }
  if (t.jobs.length) {
    add(body, el("h3", null, "Longer work"));
    for (const j of t.jobs) {
      add(body, add(el("div", "row-line"), el("span", "what", `${j.capability}: ${j.state}${j.note ? `, ${j.note}` : ""}`),
        button("Cancel", "link", async () => { await call("/api/jobs/cancel", { job: j.id }); showNow(); })));
    }
  }
  if (!t.questions.length && !t.running.length && !t.jobs.length) {
    add(body, el("p", "sub", "Nothing is going on right now."));
  }
  const waiting = t.inbox.new + t.inbox.expired;
  add(body, button(waiting ? `Inbox (${waiting})` : "Inbox", "secondary", showInbox));
  if (onPhone()) await settingsRows(body, t);
}

// ------------------------------------------------------------------ the inbox
const WAIT_WORDS = { plugged_in: "when the laptop is plugged in", at_desk: "when you're back at your desk" };

async function showInbox(every) {
  const all = every === true;
  const body = state.drawer === "Inbox" ? $("drawer").querySelector(".drawer-body") : drawer("Inbox");
  const reply = await get(`/api/inbox${all ? "?all=1" : ""}`);
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  body.replaceChildren();
  const items = reply.body.items;
  if (!items.length) add(body, el("p", "sub", all ? "Nothing was ever handed in." : "Nothing is waiting. Keep something from your phone's capture box."));
  for (const item of items) add(body, inboxCard(item, all));
  add(body, button(all ? "Waiting ones only" : "Show finished and dismissed too", "secondary small", () => showInbox(!all)));
  if (onPhone()) add(body, add(el("a", "button secondary"), document.createTextNode("Open the capture box")));
  const link = body.querySelector("a.button");
  if (link) link.href = "/capture";
}

function inboxCard(item, all) {
  const card = el("div", "card");
  const said = item.words || "(shared)";
  add(card, el("p", "what", said));
  if (item.shared) add(card, el("p", "note", `Shared: ${item.shared}${item.shared_more ? "…" : ""}`));
  if (item.file) add(card, el("p", "note", `File: ${item.file}`));
  const kind = item.voice_note ? "noted from what you said" : item.kind; // S12
  const facts = [kind, plainAge(item.age_s), item.project ? `for ${item.project}` : null,
    item.wait_for ? WAIT_WORDS[item.wait_for] : null, item.state !== "new" ? item.state : null];
  add(card, el("p", "sub", facts.filter(Boolean).join(" · ")));
  if (item.expired) {
    add(card, el("p", "warn", "Too old to run. Say it again if you still want it."));
  } else if (item.state === "new") {
    const needs = !item.words && item.shared;
    const box = needs ? el("input", "inline-words") : null;
    if (box) {
      box.placeholder = "What should vesper do with this?";
      box.setAttribute("aria-label", "What vesper should do with what was shared");
      add(card, box);
    }
    const run = async (path) => {
      const words = box ? box.value.trim() : "";
      if (needs && !words) return toast("Inbox", "Say what to do with it first.");
      const r = await call(path, { id: item.id, words });
      if (!r.ok) toast("Inbox", r.body.error || "That could not start.");
      closeDrawer();
    };
    add(card, add(el("div", "row-line"), button("Run", "primary small", () => run("/api/inbox/run")),
      button("See the plan first", "secondary small", () => run("/api/inbox/preview")),
      button("Dismiss", "link", async () => { await call("/api/inbox/dismiss", { id: item.id }); showInbox(all); })));
  } else if (item.state === "dismissed") {
    add(card, button("Bring back", "link", async () => { await call("/api/inbox/dismiss", { id: item.id, again: true }); showInbox(all); }));
  }
  return card;
}

// ------------------------------------------------------------------ a coding agent's work
async function showAgents() {
  const body = drawer("Coding work");
  const reply = await get("/api/agent-runs");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  body.replaceChildren();
  if (!reply.body.runs.length) add(body, el("p", "sub", "No coding agent has worked for you yet."));
  for (const run of reply.body.runs) {
    add(body, add(el("div", "card"), el("p", "what", run.task),
      el("p", "sub", `${run.repo} · ${run.state} · ${run.files.length} file${run.files.length === 1 ? "" : "s"}`),
      button("Review", "secondary small", () => showAgentRun(run.id))));
  }
}

async function showAgentRun(id) {
  const body = drawer("Coding work");
  const reply = await get(`/api/agent-run?id=${encodeURIComponent(id)}`);
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "not available"));
  const run = reply.body;
  body.replaceChildren();
  add(body, el("p", "what", run.task), el("p", "sub", `${run.repo} · ${run.state}`));
  if (run.summary) add(body, el("h3", null, "What it says it did"), el("p", "detail", run.summary));
  const checked = run.acceptance && Object.keys(run.acceptance).length ? run.acceptance : run.validation;
  add(body, el("h3", null, "What was checked"));
  add(body, checked && Object.keys(checked).length
    ? el("pre", "detail", JSON.stringify(checked, null, 1))
    : el("p", "warn", "No tests have been run on this yet."));
  add(body, el("h3", null, `Changes (${run.files.length} file${run.files.length === 1 ? "" : "s"})`));
  for (const f of run.files) add(body, el("p", "note", `${f.path}: +${f.added ?? "?"} −${f.removed ?? "?"}`));
  const diff = el("pre", "patch");
  for (const line of (run.patch || "No changes were recorded.").split("\n")) {
    const kind = line.startsWith("+") && !line.startsWith("+++") ? "add" : line.startsWith("-") && !line.startsWith("---") ? "del" : null;
    add(diff, el("span", kind, `${line}\n`));
  }
  add(body, diff);
  if (run.cut) add(body, el("p", "note", "Longer than a phone should carry: the rest is on the laptop."));
  if (run.can_apply) {
    add(body, button("Apply these changes", "primary", () => {
      closeDrawer();
      $("words").value = "apply claude's changes";
      $("prompt").requestSubmit();
    }), el("p", "note", "It asks you first, with exactly what changes."));
  }
}

// ------------------------------------------------------------------ fingerprint, notifications
const b64 = {
  bytes: (text) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((text.length + 3) % 4)), (c) => c.charCodeAt(0)),
  text: (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""),
};

async function fingerprint(purpose, question) {
  const begun = await call("/api/remote/passkey/begin", { purpose, question });
  if (!begun.ok) return { ok: false, why: begun.body.error, none: begun.body.no_passkey };
  const options = begun.body.options;
  options.challenge = b64.bytes(options.challenge);
  let credential;
  let answer;
  try {
    if (purpose === "enroll") {
      options.user.id = b64.bytes(options.user.id);
      credential = await navigator.credentials.create({ publicKey: options });
      answer = { clientDataJSON: b64.text(credential.response.clientDataJSON),
                 attestationObject: b64.text(credential.response.attestationObject) };
    } else {
      options.allowCredentials = options.allowCredentials.map((c) => ({ ...c, id: b64.bytes(c.id) }));
      credential = await navigator.credentials.get({ publicKey: options });
      answer = { credentialId: b64.text(credential.rawId),
                 clientDataJSON: b64.text(credential.response.clientDataJSON),
                 authenticatorData: b64.text(credential.response.authenticatorData),
                 signature: b64.text(credential.response.signature) };
    }
  } catch (_) {
    return { ok: false, why: "The fingerprint check did not finish." };
  }
  const done = await call("/api/remote/passkey/finish", { purpose, question, credential: answer });
  return { ok: done.ok, why: done.body.error };
}

async function settingsRows(body, tasks) {
  add(body, el("h3", null, "This phone"));
  const level = await get("/api/remote/level");
  if (level.ok && !level.body.fingerprint) {
    add(body, el("p", "note", "A fingerprint lets this phone unlock itself after your laptop restarts, and keeps anyone else from approving anything on it."),
      button("Use my fingerprint", "secondary", async () => {
        const r = await fingerprint("enroll");
        toast("Fingerprint", r.ok ? "Set up. Approvals on this phone now ask for it." : r.why);
        if (r.ok) showNow();
      }));
  } else if (level.ok) {
    add(body, el("p", "note", "Approvals on this phone ask for your fingerprint."));
  }
  if ("PushManager" in window && "serviceWorker" in navigator) {
    const worker = await navigator.serviceWorker.ready;
    const held = await worker.pushManager.getSubscription();
    add(body, el("p", "note", "Notifications come through Google and say only “vesper needs you”. What for is shown here, once you open it."));
    if (held) {
      add(body, button("Stop notifying this phone", "secondary small", async () => {
        await held.unsubscribe();
        await call("/api/remote/push/unsubscribe", {});
        showNow();
      }));
    } else {
      add(body, button("Notify this phone", "secondary", () => turnOnNotifications()));
    }
  }
  if (/Android/i.test(navigator.userAgent)) {
    // E6: the Android app, built on the laptop for this tailnet name (vesper remote app build).
    add(body, el("h3", null, "Android app"));
    add(body, el("p", "note", "A capture tile in quick settings and your phone's assistant gesture, opening this page. It asks for no permission. Android asks you before installing it."),
      button("Install the Android app", "secondary", installAndroidApp));
  }
}

async function installAndroidApp() {
  try {
    const reply = await fetch("/api/phone/app", { headers: { "X-Vesper-Token": state.token }, cache: "no-store" });
    if (!reply.ok) return toast("Android app", (await reply.text()) || "Not available.");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await reply.blob());
    link.download = "vesper.apk";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    toast("Android app", "Downloaded. Open it from your notifications to install it.");
  } catch (_) {
    toast("Android app", "The download did not finish.");
  }
}

async function turnOnNotifications() {
  if ((await Notification.requestPermission()) !== "granted") {
    return toast("Notifications", "This phone's browser said no. It can be changed in the browser's settings.");
  }
  const key = await get("/api/remote/push/key");
  if (!key.ok) return toast("Notifications", key.body.error || "Not available.");
  try {
    const worker = await navigator.serviceWorker.ready;
    const made = await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64.bytes(key.body.key) });
    const reply = await call("/api/remote/push/subscribe", { endpoint: made.endpoint });
    toast("Notifications", reply.ok ? "This phone will be told when vesper needs you." : reply.body.error);
  } catch (_) {
    toast("Notifications", "This phone's browser could not set that up.");
  }
  showNow();
}

// ------------------------------------------------------------------ what happened while away
async function sayWhileAway() {
  let since = 0;
  try { since = Number(localStorage.getItem("vesper-last-seen")) || 0; } catch (_) { /* none */ }
  const now = Math.floor(Date.now() / 1000);
  try { localStorage.setItem("vesper-last-seen", String(now)); } catch (_) { /* none */ }
  if (!since || now - since < 900) return;
  const reply = await get(`/api/away?since=${since}`);
  if (!reply.ok) return;
  const a = reply.body;
  const parts = [];
  if (a.ended) parts.push(`${a.ended} finished${a.failed ? `, ${a.failed} of them failed` : ""}`);
  if (a.waiting) parts.push(`${a.waiting} waiting for your answer`);
  if (a.inbox && a.inbox.new) parts.push(`${a.inbox.new} in your inbox`);
  if (parts.length) toast("While you were away", `${parts.join("; ")}. The menu's Now shows it all.`);
}

// ------------------------------------------------------------------ installing on the phone
// ------------------------------------------------------------------ the four tabs (2026-11-15)
// The owner's answer for the phone: Chat, Capture, Today, More at the thumb. Chat is the
// conversation; Capture is the capture box (/capture, which keeps what you hand in sealed on the
// phone while the laptop is away); Today is today.js's list; More is the menu. A question always
// has the screen: the tabs step aside while one is asked (style.css), so they never cover it.
function wirePhoneTabs() {
  const tabs = $("tabs");
  tabs.hidden = false;
  document.body.classList.add("tabbed");
  const go = {
    chat: () => { closeDrawer(); closeMenu(false); closePalette(false); $("words").focus(); },
    today: () => { closeMenu(false); showToday(); },
    more: () => { closeDrawer(); if (!MENU.open) openMenu(); },
  };
  for (const tab of tabs.querySelectorAll("button[data-tab]")) {
    tab.addEventListener("click", () => { go[tab.dataset.tab](); markTab(); });
  }
  const mark = () => markTab();
  for (const id of ["drawer", "settings", "menu"]) {
    new MutationObserver(mark).observe($(id), { attributes: true, attributeFilter: ["hidden"] });
  }
  markTab();
}

// Which tab the screen is on, from what is open: Today's view, the menu or a view from it, or the
// conversation.
function markTab() {
  const tabs = $("tabs");
  if (!tabs || tabs.hidden) return;
  const viewOpen = !$("drawer").hidden || !$("settings").hidden;
  const current = state.drawer === "Today" && viewOpen ? "today" : (MENU.open || viewOpen) ? "more" : "chat";
  for (const tab of tabs.querySelectorAll("[data-tab]")) {
    if (tab.dataset.tab === current) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
}

function wirePhoneApp() {
  if (onPhone()) wirePhoneTabs();
  if (!onPhone() || !("serviceWorker" in navigator)) return;
  if (!document.querySelector('link[rel="manifest"]')) {
    const link = document.createElement("link");
    link.rel = "manifest";
    link.href = "/manifest.webmanifest";
    document.head.append(link);
  }
  navigator.serviceWorker.register("/sw.js").catch(() => {});
  sayWhileAway();
  VQ.flush().catch(() => {});
}
