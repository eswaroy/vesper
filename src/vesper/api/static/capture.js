// The capture box (W13): keep an idea, a note, something to do or a voice note, whether or not the
// laptop can be reached. Everything goes through queue.js, which sends it when it can.
"use strict";

const $ = (id) => document.getElementById(id);

function say(words) {
  $("said").textContent = words;
  $("said").hidden = !words;
}

function ago(at) {
  const minutes = Math.round((Date.now() - at) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

async function showHeld() {
  const items = (await VQ.list()).sort((a, b) => b.at - a.at);
  $("held-title").hidden = !items.length;
  const shown = await Promise.all(items.map((item) => VQ.details(item).then((about) => about.shown)));
  const rows = items.map((item, number) => {
    const row = document.createElement("li");
    const text = document.createElement("div");
    const what = document.createElement("span");
    what.className = "what";
    what.textContent = item.kind === "voice" ? "A voice note" : shown[number];
    const when = document.createElement("span");
    when.className = "when";
    when.textContent = ago(item.at);
    text.append(what, when);
    if (item.status !== "waiting") {
      const bad = document.createElement("span");
      bad.className = "bad";
      bad.textContent = item.status === "expired"
        ? "Too old to send now. Say it again if you still want it."
        : item.why || "The laptop refused this.";
      text.append(bad);
    }
    row.append(text);
    const drop = document.createElement("button");
    drop.type = "button";
    drop.className = "secondary small";
    drop.textContent = "Delete";
    drop.addEventListener("click", async () => { await VQ.remove(item.client_id); showHeld(); });
    row.append(drop);
    return row;
  });
  $("held").replaceChildren(...rows);
}

// Is the laptop there? An answer of any kind from vesper counts; only a failed fetch does not.
async function reachable() {
  try {
    await fetch("/api/remote/level", { headers: { "X-Vesper-Token": (await VQ.getToken()) || "" }, cache: "no-store" });
    return true;
  } catch (_) {
    return false;
  }
}

let sendingNow = false;
async function send() {
  if (sendingNow) return;
  sendingNow = true;
  try {
    const token = await VQ.getToken();
    $("unpaired").hidden = Boolean(token);
    const there = await reachable();
    $("dot").classList.toggle("on", there);
    $("open").hidden = !there;
    const held = await VQ.list();
    if (there) {
      const said = await VQ.flush();
      if (said.sent) say(`Your laptop has ${said.sent === 1 ? "it" : `all ${said.sent}`}.`);
      if (said.why === "unpaired") $("unpaired").hidden = false;
      if (said.why === "full") say("The laptop's inbox is full: dismiss some there first.");
      $("state").textContent = "Your laptop is reachable.";
    } else {
      $("state").textContent = held.length
        ? "Your laptop isn't reachable. What you keep stays here and goes when it's back."
        : "Your laptop isn't reachable. You can still keep things here.";
    }
  } finally {
    sendingNow = false;
    showHeld();
  }
}

$("box").addEventListener("submit", async (event) => {
  event.preventDefault();
  const words = $("words").value.trim();
  if (!words) return;
  const kind = document.querySelector('input[name="kind"]:checked').value;
  try {
    await VQ.keep(kind, { words, wait_for: $("wait").value }, words.slice(0, 80));
    $("words").value = "";
    say("Kept.");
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
  $("record").textContent = "Record a voice note";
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
