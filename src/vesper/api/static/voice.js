"use strict";
// vesper ui: voice through the page (2026-10-04; api/voice.py on the server).
//
// The microphone is captured here and posted, in small blocks of 16 kHz 16-bit samples, to
// vesper on 127.0.0.1 and nowhere else, where the same local speech-to-text as `vesper voice`
// hears it. The browser's own speech recognition and speech synthesis are never used: both can
// send what they hear or say to a cloud service. The microphone is on only while the button is
// on, or while "Listen for hey vesper" is ticked (2026-10-10, decision 11: the same wake word as
// `vesper voice`, heard by the pinned models on the server; the switch is never remembered, so
// every page load starts with the microphone off). Without the switch, the conversation turns
// the microphone off when it goes to sleep; with it, it goes back to listening for the wake
// word. Every request heard is shown with what was heard and asked about before it runs.

const VOICE = { stream: null, context: null, node: null, pending: [], sending: Promise.resolve() };
const POST_EVERY = 2; // blocks of 80 ms per post: 160 ms, a few posts a second on 127.0.0.1
const MIC_TITLE = "Talk to vesper (local speech-to-text; the audio never leaves this machine)";

function wireVoice() {
  const mic = $("mic");
  if (!state.info.voice) {
    mic.hidden = true;
    return;
  }
  mic.hidden = false;
  mic.title = MIC_TITLE;
  if (mic.dataset.wired) return;
  mic.dataset.wired = "1";
  mic.addEventListener("click", async () => {
    if (state.voice === "listening" || state.voice === "loading") {
      // The microphone off here first, and its last post sent, so nothing arrives after the stop
      // (a 409 in the console otherwise: found by the orb's browser check, 2026-10-19).
      const sending = VOICE.sending;
      stopCapture();
      await sending;
      await call("/api/voice/stop", {}); // the conversation off, the switch with it
      return;
    }
    // Off: a conversation, awake at once. Listening for the wake word: wake it now.
    const reply = await call("/api/voice/start", {});
    if (!reply.ok) toast("Voice", reply.body.error || `status ${reply.status}`);
  });
  // Speak replies (2026-10-19, the owner: back under ⋯ by the box, as before, after testing the
  // page and hearing nothing back); Settings shows the same switch. Off whenever the page opens.
  const speak = $("opt-speak");
  const speakAlso = $("opt-speak-also");
  $("opt-speak-row").hidden = false;
  const setSpeak = (on) => {
    speak.checked = on;
    speakAlso.checked = on;
    call("/api/voice/speak", { on });
  };
  speak.addEventListener("change", () => setSpeak(speak.checked));
  speakAlso.addEventListener("change", () => setSpeak(speakAlso.checked));
  const wake = $("opt-wake");
  $("opt-wake-row").hidden = !state.info.wake;
  wake.checked = false; // never remembered: every load starts with the microphone off
  wake.addEventListener("change", async () => {
    const reply = await call("/api/voice/wake", { on: wake.checked });
    if (!reply.ok) {
      wake.checked = false;
      toast("Wake word", reply.body.error || `status ${reply.status}`);
    }
    if (!wake.checked) stopCapture();
  });
}

HANDLERS.voice = (event) => {
  state.voice = event.state;
  const mic = $("mic");
  mic.setAttribute("aria-pressed", String(event.state === "listening"));
  mic.classList.toggle("loading", event.state === "loading");
  mic.classList.toggle("standby", event.state === "standby");
  mic.title = event.state === "standby" ? "Listening for “vesper” or “hey vesper” (click to wake it now)" : MIC_TITLE;
  if (event.state === "listening" || event.state === "standby") capture();
  if (event.state === "off") {
    stopCapture();
    $("opt-wake").checked = false;
    if (event.detail) toast("Voice stopped", event.detail);
  }
  if (window.vesperSky) window.vesperSky.energy(event.state === "listening" ? 0.5 : event.state === "standby" ? 0.15 : 0);
};

// Which microphone a line came from, when this page is not that device (every page gets every
// event): the paired phone's push-to-talk marks its own (api/talk.py, 2026-10-19).
function heardWhere(event) {
  if (event.from === "phone") return state.remote ? "" : " on your phone";
  return state.remote ? " on the laptop" : "";
}

HANDLERS.heard = (event) => {
  const line = add(el("div", "heard-line"), el("span", "who", `heard${heardWhere(event)}`), el("span", "words", event.text),
    el("span", "score", event.confidence.toFixed(2)));
  $("transcript").append(line);
  scrollDown();
};

// A wake that did not happen, in numbers only (the words are never sent here): the wake-word
// sound without "vesper" at the start of what was said, or "vesper" in a voice that is not the
// enrolled owner's.
HANDLERS.wake_miss = (event) => {
  const why = event.why === "voice"
    ? `heard “vesper”, but not in your enrolled voice (${event.owner.toFixed(2)} under ${event.threshold.toFixed(2)}): run “vesper voice enroll” again from where you sit, or “vesper voice owner off”`
    : "heard something like the wake word, but what was said did not start with “vesper”: say it again, on its own";
  $("transcript").append(add(el("div", "said-line"), el("span", "who", "not woken"), el("span", null, why)));
  scrollDown();
};

HANDLERS.said = (event) => {
  const who = event.from === "phone" && !state.remote ? "vesper, to your phone" : "vesper";
  $("transcript").append(add(el("div", "said-line"), el("span", "who", who), el("span", null, event.text)));
  scrollDown();
};

// The spoken tasks still going: the laptop's microphone's, and the paired phone's (api/talk.py),
// each paused or cancelled through its own calls. The phone may not reach the laptop's voice.
const SPOKEN_TASKS = { laptop: [], phone: [] };

HANDLERS.tasks = (event) => {
  SPOKEN_TASKS[event.from === "phone" ? "phone" : "laptop"] = event.tasks;
  const strip = $("tasks");
  strip.replaceChildren();
  for (const [from, tasks] of Object.entries(SPOKEN_TASKS)) {
    const control = from === "phone" ? "/api/talk/control" : "/api/voice/control";
    for (const task of tasks) {
      const row = add(el("div", "task"), el("span", "words", task.now), el("span", "chip", task.held ? "on hold" : task.state));
      if (from === "phone" && !state.remote) row.append(el("span", "chip", "your phone"));
      if (from === "laptop" && state.remote) {
        row.append(el("span", "chip", "the laptop"));
      } else {
        row.append(button(task.held ? "Continue" : "Wait", "secondary small", () => call(control, { action: task.held ? "resume" : "pause" })));
        row.append(button("Cancel", "secondary small", () => call(control, { action: "cancel" })));
      }
      strip.append(row);
    }
  }
  strip.hidden = !strip.childElementCount;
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
