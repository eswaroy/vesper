"use strict";
// vesper ui: voice through the page (2026-10-04; api/voice.py on the server).
//
// The microphone is captured here and posted, in small blocks of 16 kHz 16-bit samples, to
// vesper on 127.0.0.1 and nowhere else, where the same local speech-to-text as `vesper voice`
// hears it. The browser's own speech recognition and speech synthesis are never used: both can
// send what they hear or say to a cloud service. The microphone is on only while the button is
// on (the click is the wake word); the conversation turns it off when it goes to sleep. Every
// request heard is shown with what was heard and asked about on the page before it runs.

const VOICE = { stream: null, context: null, node: null, pending: [], sending: Promise.resolve() };
const POST_EVERY = 2; // blocks of 80 ms per post: 160 ms, a few posts a second on 127.0.0.1

function wireVoice() {
  const mic = $("mic");
  if (!state.info.voice) {
    mic.hidden = true;
    return;
  }
  mic.hidden = false;
  mic.title = "Talk to vesper (local speech-to-text; the audio never leaves this machine)";
  if (mic.dataset.wired) return;
  mic.dataset.wired = "1";
  mic.addEventListener("click", async () => {
    if (state.voice === "listening" || state.voice === "loading") {
      await call("/api/voice/stop", {});
      stopCapture();
      return;
    }
    const reply = await call("/api/voice/start", {});
    if (!reply.ok) toast("Voice", reply.body.error || `status ${reply.status}`);
  });
  $("opt-speak").addEventListener("change", (event) => {
    call("/api/voice/speak", { on: event.target.checked });
  });
}

HANDLERS.voice = (event) => {
  state.voice = event.state;
  const mic = $("mic");
  mic.setAttribute("aria-pressed", String(event.state === "listening"));
  mic.classList.toggle("loading", event.state === "loading");
  if (event.state === "listening") capture();
  if (event.state === "off") {
    stopCapture();
    if (event.detail) toast("Voice stopped", event.detail);
  }
  if (window.vesperSky) window.vesperSky.energy(event.state === "listening" ? 0.5 : 0);
};

HANDLERS.heard = (event) => {
  const line = add(el("div", "heard-line"), el("span", "who", "heard"), el("span", "words", event.text),
    el("span", "score", event.confidence.toFixed(2)));
  $("transcript").append(line);
  scrollDown();
};

HANDLERS.said = (event) => {
  $("transcript").append(add(el("div", "said-line"), el("span", "who", "vesper"), el("span", null, event.text)));
  scrollDown();
};

HANDLERS.tasks = (event) => {
  const strip = $("tasks");
  strip.replaceChildren();
  strip.hidden = !event.tasks.length;
  for (const task of event.tasks) {
    const row = add(el("div", "task"), el("span", "words", task.now), el("span", "chip", task.held ? "on hold" : task.state));
    row.append(button(task.held ? "Continue" : "Wait", "secondary small", () => call("/api/voice/control", { action: task.held ? "resume" : "pause" })));
    row.append(button("Cancel", "secondary small", () => call("/api/voice/control", { action: "cancel" })));
    strip.append(row);
  }
};

async function capture() {
  if (VOICE.stream) return;
  try {
    // The browser's echo cancellation, noise suppression and gain are off: vesper hears what
    // `vesper voice` was tuned on, and does its own work on it.
    VOICE.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
    VOICE.context = new AudioContext({ sampleRate: 16000 });
    await VOICE.context.audioWorklet.addModule("/static/voice-worklet.js");
    const source = VOICE.context.createMediaStreamSource(VOICE.stream);
    VOICE.node = new AudioWorkletNode(VOICE.context, "vesper-capture");
    VOICE.node.port.onmessage = (event) => queueAudio(event.data);
    const silent = VOICE.context.createGain();
    silent.gain.value = 0; // the graph must reach the output to run; nothing is played
    source.connect(VOICE.node).connect(silent).connect(VOICE.context.destination);
  } catch (error) {
    toast("No microphone", String(error && error.message ? error.message : error));
    stopCapture();
    call("/api/voice/stop", {});
  }
}

function queueAudio(block) {
  VOICE.pending.push(block);
  if (VOICE.pending.length < POST_EVERY) return;
  const body = new Blob(VOICE.pending);
  VOICE.pending = [];
  // One post at a time, in order: the server hears them as one stream.
  VOICE.sending = VOICE.sending.then(async () => {
    try {
      const reply = await fetch("/api/voice/audio", {
        method: "POST", headers: { "X-Vesper-Token": state.token, "Content-Type": "application/octet-stream" }, body,
      });
      if (reply.status === 409) stopCapture(); // the conversation went to sleep
    } catch (_) {
      stopCapture();
    }
  });
}

function stopCapture() {
  if (VOICE.stream) for (const track of VOICE.stream.getTracks()) track.stop();
  if (VOICE.context) VOICE.context.close().catch(() => {});
  VOICE.stream = null;
  VOICE.context = null;
  VOICE.node = null;
  VOICE.pending = [];
}
