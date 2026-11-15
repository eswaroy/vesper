// The capture page (W13; laid out as the phone's Capture board, 2026-11-15): keep a note, a photo
// or a file, or a voice note, whether or not the laptop can be reached. Everything goes through
// queue.js, which seals it on this phone and sends it when it can. What the laptop has received
// is listed with its own state, and nothing runs until you press Run.
"use strict";

const $ = (id) => document.getElementById(id);
const STATE = { reachable: null, lostAt: null, received: [], sending: false, limits: null };

function say(words) {
  $("said").textContent = words;
  $("said").hidden = !words;
}

function clockAt(ms) {
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function sizeWords(bytes) {
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

// One capture, as the board draws it: what it is and when, its state in words, what that means,
// and Dismiss / Run only for one the laptop has received and that is waiting.
function captureCard({ text, when, state, tone, detail, run }) {
  const item = el("li", `capture tone-${tone}`);
  const top = el("div", "capture-top");
  top.append(el("span", "capture-what", text), el("span", "capture-when", when));
  item.append(top, el("div", "capture-state", state), el("div", "capture-detail", detail));
  if (run) {
    const actions = el("div", "capture-actions");
    const dismiss = el("button", "secondary", "Dismiss");
    dismiss.type = "button";
    dismiss.addEventListener("click", () => act("/api/inbox/dismiss", run));
    const go = el("button", "primary", "Run");
    go.type = "button";
    go.addEventListener("click", () => act("/api/inbox/run", run));
    actions.append(dismiss, go);
    item.append(actions);
  }
  return item;
}

async function act(path, id) {
  const token = await VQ.getToken();
  try {
    const reply = await fetch(path, { method: "POST", headers: { "X-Vesper-Token": token || "", "Content-Type": "application/json" },
      body: JSON.stringify({ id, words: "" }) });
    const data = await reply.json().catch(() => ({}));
    say(reply.ok ? (path.endsWith("/run") ? "Started on the laptop: it asks you there, as usual." : "Dismissed.") : (data.error || "The laptop refused that."));
  } catch (_) {
    say("The laptop isn't reachable now.");
  }
  send();
}

async function showCaptures() {
  const held = (await VQ.list()).sort((a, b) => b.at - a.at);
  const about = await Promise.all(held.map((item) => VQ.details(item)));
  const rows = held.map((item, i) => {
    const shown = item.kind === "voice" ? "Voice note" : about[i].shown;
    const name = about[i].name ? `${about[i].name}, ${sizeWords(item.size)}, sealed here.` : "Sealed here.";
    if (item.status === "expired") {
      return captureCard({ text: shown, when: clockAt(item.at), state: "Too old to send", tone: "bad",
        detail: "Kept 14 days and never sent. Say it again if you still want it." });
    }
    if (item.status === "failed") {
      return captureCard({ text: shown, when: clockAt(item.at), state: "Refused by the laptop", tone: "bad",
        detail: item.why || "The laptop refused this." });
    }
    if (STATE.sending) {
      return captureCard({ text: shown, when: clockAt(item.at), state: "Sending", tone: "cool",
        detail: `Started at ${clockAt(Date.now())}; it stays here until the laptop has it.` });
    }
    return captureCard({ text: shown, when: clockAt(item.at), state: "Saved on this phone", tone: "muted",
      detail: `Sends when the laptop wakes. ${name}` });
  });
  for (const item of STATE.received) {
    const when = clockAt(Date.now() - item.age_s * 1000);
    const text = item.words || (item.file ? `File: ${item.file}` : item.kind === "voice" ? "Voice note" : "(shared)");
    if (item.expired) {
      rows.push(captureCard({ text, when, state: "Lapsed", tone: "bad", detail: "Kept 30 days on the laptop and never run." }));
    } else if (item.state === "new") {
      rows.push(captureCard({ text, when, state: "Received, waiting for Run", tone: "warm",
        detail: `On the laptop since ${when}. Nothing has run.`, run: item.id }));
    } else if (item.state === "running") {
      rows.push(captureCard({ text, when, state: "Running", tone: "cool", detail: "You pressed Run; it goes through the gate as a request." }));
    } else if (item.state === "done") {
      rows.push(captureCard({ text, when, state: "Ran after your Run", tone: "good",
        detail: item.run_trace ? `Its receipt is on the laptop: trace ${item.run_trace}.` : "Its receipt is on the laptop." }));
    } else if (item.state === "dismissed") {
      rows.push(captureCard({ text, when, state: "Dismissed", tone: "muted", detail: "Never run. Bring it back from the laptop's Inbox." }));
    }
  }
  $("captures").replaceChildren(...rows);
  const limits = STATE.limits;
  $("limits").textContent = limits
    ? `Up to ${limits.file / 1_000_000} MB a file and ${limits.voice / 1_000_000} MB a voice note, ${VQ.MAX_BYTES / 1_000_000} MB waiting in all; kept ${VQ.EXPIRES_MS / 86_400_000} days. Read from the laptop's settings.`
    : `${VQ.MAX_BYTES / 1_000_000} MB waiting in all; kept ${VQ.EXPIRES_MS / 86_400_000} days on this phone.`;
}

// Is the laptop there? An answer of any kind from vesper counts; only a failed fetch does not.
async function reachable(token) {
  try {
    const reply = await fetch("/api/remote/level", { headers: { "X-Vesper-Token": token || "" }, cache: "no-store" });
    const data = await reply.json().catch(() => ({}));
    if (data.limits) STATE.limits = data.limits;
    return true;
  } catch (_) {
    return false;
  }
}

async function received(token) {
  try {
    const reply = await fetch("/api/inbox?all=1", { headers: { "X-Vesper-Token": token || "" }, cache: "no-store" });
    if (!reply.ok) return []; // a capture-only phone may hand in, not read back
    return ((await reply.json()).items || []).slice(0, 20);
  } catch (_) {
    return [];
  }
}

let sendingNow = false;
async function send() {
  if (sendingNow) return;
  sendingNow = true;
  try {
    const token = await VQ.getToken();
    $("unpaired").hidden = Boolean(token);
    const there = await reachable(token);
    STATE.reachable = there;
    $("dot").classList.toggle("on", there);
    if (there) {
      STATE.lostAt = null;
      STATE.sending = (await VQ.list()).length > 0;
      if (STATE.sending) showCaptures();
      const said = await VQ.flush();
      STATE.sending = false;
      if (said.sent) say(`Your laptop has ${said.sent === 1 ? "it" : `all ${said.sent}`}.`);
      if (said.why === "unpaired") $("unpaired").hidden = false;
      if (said.why === "full") say("The laptop's inbox is full: dismiss some there first.");
      $("state").textContent = "Laptop reachable";
      STATE.received = await received(token);
    } else {
      STATE.lostAt = STATE.lostAt || Date.now();
      $("state").textContent = `Laptop not reachable since ${clockAt(STATE.lostAt)}`;
    }
  } finally {
    sendingNow = false;
    STATE.sending = false;
    showCaptures();
  }
}

// ------------------------------------------------------------------ a note
$("way-note").addEventListener("click", () => {
  const box = $("box");
  box.hidden = !box.hidden;
  $("way-note").setAttribute("aria-expanded", String(!box.hidden));
  if (!box.hidden) $("words").focus();
});

$("box").addEventListener("submit", async (event) => {
  event.preventDefault();
  const words = $("words").value.trim();
  if (!words) return;
  const kind = document.querySelector('input[name="kind"]:checked').value;
  try {
    await VQ.keep(kind, { words, wait_for: $("wait").value }, words.slice(0, 80));
    $("words").value = "";
    $("box").hidden = true;
    $("way-note").setAttribute("aria-expanded", "false");
    say("Kept.");
    send();
  } catch (error) {
    say(error.message);
  }
});

// ------------------------------------------------------------------ a photo or a file
$("way-file").addEventListener("click", () => $("file-input").click());
$("file-input").addEventListener("change", async () => {
  const file = $("file-input").files[0];
  $("file-input").value = "";
  if (!file) return;
  if (STATE.limits && file.size > STATE.limits.file) {
    return say(`${file.name} is over ${STATE.limits.file / 1_000_000} MB: the laptop takes up to that.`);
  }
  try {
    await VQ.keep("file", await file.arrayBuffer(), file.name, { name: file.name });
    say(`Kept ${file.name}, sealed here until your laptop has it.`);
    send();
  } catch (error) {
    say(error.message);
  }
});

// ------------------------------------------------------------------ a voice note
const MAX_SECONDS = 600;
let recorder = null;
let stopAt = 0;

function stopped() {
  $("record").textContent = "Voice note";
  $("record").setAttribute("aria-pressed", "false");
  recorder = null;
  clearTimeout(stopAt);
}

async function record() {
  if (recorder) return recorder.stop();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (_) {
    return say("This phone's browser would not give vesper the microphone.");
  }
  const pieces = [];
  recorder = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
  recorder.ondataavailable = (event) => { if (event.data.size) pieces.push(event.data); };
  recorder.onstop = async () => {
    stream.getTracks().forEach((track) => track.stop());
    stopped();
    try {
      const bytes = await new Blob(pieces, { type: "audio/webm" }).arrayBuffer();
      await VQ.keep("voice", bytes, "A voice note");
      say("Kept on this phone until your laptop has heard it.");
      send();
    } catch (error) {
      say(error.message);
    }
  };
  recorder.start();
  $("record").textContent = "Stop recording";
  $("record").setAttribute("aria-pressed", "true");
  stopAt = setTimeout(() => recorder && recorder.stop(), MAX_SECONDS * 1000);
}

$("record").addEventListener("click", record);

// ------------------------------------------------------------------ starting
if ("serviceWorker" in navigator && location.hostname !== "127.0.0.1") {
  navigator.serviceWorker.register("/sw.js").catch(() => {}); // the phone's, never the laptop's
}
const shared = new URLSearchParams(location.search).get("shared");
if (shared === "1") say("Kept what you shared. Say what to do with it when you open vesper.");
if (shared === "0") say("That could not be kept here.");
if (shared) history.replaceState(null, "", "/capture");
addEventListener("online", send);
addEventListener("focus", send);
document.addEventListener("visibilitychange", () => { if (!document.hidden) send(); });
send();
