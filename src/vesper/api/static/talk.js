"use strict";
// vesper ui on the paired phone: push-to-talk (2026-10-19, decision 13; api/talk.py on the
// laptop). Off until the owner types `vesper remote voice on` at the laptop: the button shows
// only while it is on, read again whenever the page comes back into view. The microphone is
// live between two taps, or while the button is held, at most 30 s a press, and only then: no
// wake word on a phone. The sound becomes 16 kHz 16-bit blocks in the page's worklet (a phone
// may not run audio at 16 kHz) and is posted to the laptop's calls for the phone (/api/talk/),
// over the owner's own tailnet, and nowhere else; there it is heard by the same local
// speech-to-text as the laptop's microphone and never kept. The browser's own speech recognition
// and speech synthesis are never used. Every request heard is shown on the phone with the words
// heard and asked about before it runs. On the laptop's page this only shows that the phone's
// microphone is on (both screens say so).

const TALK = {
  press: 0, starting: false, live: false, endOnUp: false, downAt: 0, timer: null,
  stream: null, context: null, node: null, pending: [], sending: Promise.resolve(),
};
const TALK_MAX_MS = 30000; // api/talk.MAX_PRESS_S: the press ends here and is heard
const TAP_MS = 350; // released sooner: a tap, and the microphone stays on until the next tap
const TALK_POST_EVERY = 2; // blocks of 80 ms per post, as on the laptop
const TALK_TITLE = "Talk to vesper: tap, speak, tap again (or hold while you speak). Heard on your laptop, never kept";

function wireTalk() {
  const mic = $("mic");
  const allowed = Boolean(state.info.talk) && Boolean(state.info.voice);
  mic.hidden = !allowed;
  if (!allowed) {
    if (TALK.live || TALK.starting) talkEnd(true);
    return;
  }
  mic.title = TALK_TITLE;
  mic.setAttribute("aria-label", "Talk to vesper");
  if (mic.dataset.talk) return;
  mic.dataset.talk = "1";
  mic.classList.add("talk");
  mic.addEventListener("pointerdown", talkDown);
  mic.addEventListener("pointerup", talkUp);
  mic.addEventListener("contextmenu", (event) => event.preventDefault()); // a long press opens no menu
  mic.addEventListener("keydown", (event) => {
    if ((event.key === "Enter" || event.key === " ") && !event.repeat) {
      event.preventDefault();
      if (TALK.live || TALK.starting) talkEnd(false);
      else talkBegin(); // a key is a tap: on until pressed again
    }
  });
  // Switched on or off at the laptop's terminal while this page was away: read it again.
  document.addEventListener("visibilitychange", async () => {
    if (document.visibilityState !== "visible") {
      if (TALK.live || TALK.starting) talkEnd(true); // the page went away mid-press: not sent
      return;
    }
    const reply = await get("/api/state");
    if (reply.ok) {
      state.info.talk = Boolean(reply.body.talk);
      wireTalk();
    }
  });
}

function talkDown(event) {
  if (event.button > 0) return;
  event.preventDefault();
  try { event.currentTarget.setPointerCapture(event.pointerId); } catch (_) { /* not needed */ }
  TALK.downAt = performance.now();
  if (TALK.live || TALK.starting) {
    TALK.endOnUp = true; // the second tap: sent when it lifts
    return;
  }
  TALK.endOnUp = false;
  talkBegin();
}

function talkUp() {
  // Some phones start sound only when a finger lifts (iOS): the press's sound starts here then.
  if (TALK.context && TALK.context.state === "suspended") TALK.context.resume().catch(() => {});
  if (TALK.endOnUp) {
    TALK.endOnUp = false;
    talkEnd(false);
    return;
  }
  // Held, and already listening when it lifted: the release sends it. A tap leaves it on.
  if (TALK.live && performance.now() - TALK.downAt >= TAP_MS) talkEnd(false);
}

async function talkBegin() {
  const press = ++TALK.press;
  TALK.starting = true;
  try {
    // Made inside the tap: a phone's browser lets a page start sound only from a press. At the
    // phone's own rate; the worklet turns it into 16 kHz.
    TALK.context = new AudioContext();
  } catch (error) {
    TALK.starting = false;
    toast("No microphone", String(error && error.message ? error.message : error));
    return;
  }
  const reply = await call("/api/talk/start", { model: $("model").value });
  if (press !== TALK.press) {
    if (reply.ok) call("/api/talk/stop", { cancel: true });
    return;
  }
  if (!reply.ok) {
    TALK.starting = false;
    closeTalkAudio();
    toast("Push-to-talk", reply.body.error || `status ${reply.status}`);
    if (reply.status === 403) {
      state.info.talk = false; // switched off at the laptop
      wireTalk();
    }
    return;
  }
  try {
    // The phone keeps its own echo cancellation, noise suppression and gain (its defaults):
    // nothing on the laptop was tuned on a phone's raw sound.
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    if (press !== TALK.press) {
      for (const track of stream.getTracks()) track.stop();
      return;
    }
    TALK.stream = stream;
    const context = TALK.context;
    await context.audioWorklet.addModule("/static/voice-worklet.js");
    if (press !== TALK.press) return;
    const source = context.createMediaStreamSource(stream);
    TALK.node = new AudioWorkletNode(context, "vesper-capture");
    TALK.node.port.onmessage = (event) => queueTalk(press, event.data);
    const silent = context.createGain();
    silent.gain.value = 0; // the graph must reach the output to run; nothing is played
    source.connect(TALK.node).connect(silent).connect(context.destination);
    if (context.state === "suspended") context.resume().catch(() => {});
  } catch (error) {
    if (press === TALK.press) {
      toast("No microphone", String(error && error.message ? error.message : error));
      talkEnd(true);
    }
    return;
  }
  TALK.starting = false;
  TALK.live = true;
  TALK.timer = setTimeout(() => talkEnd(false), TALK_MAX_MS);
}

function queueTalk(press, block) {
  if (press !== TALK.press || !TALK.live) return;
  TALK.pending.push(block);
  if (TALK.pending.length >= TALK_POST_EVERY) sendTalk();
}

function sendTalk() {
  if (!TALK.pending.length) return TALK.sending;
  const body = new Blob(TALK.pending);
  TALK.pending = [];
  // One post at a time, in order: the laptop hears them as one stream.
  TALK.sending = TALK.sending.then(async () => {
    try {
      const reply = await fetch("/api/talk/audio", {
        method: "POST", headers: { "X-Vesper-Token": state.token, "Content-Type": "application/octet-stream" }, body,
      });
      if (reply.status === 409 || reply.status === 403) closeTalkAudio(); // the laptop ended the press
    } catch (_) {
      closeTalkAudio();
    }
  });
  return TALK.sending;
}

// The press ends: the microphone off at once, the last blocks sent, then heard on the laptop
// (or, with `cancel`, dropped there unheard).
async function talkEnd(cancel) {
  const wasLive = TALK.live;
  TALK.press += 1; // a start still on its way is abandoned
  TALK.live = false;
  TALK.starting = false;
  TALK.endOnUp = false;
  clearTimeout(TALK.timer);
  if (TALK.node) TALK.node.port.onmessage = null;
  if (!cancel && wasLive) sendTalk();
  const sending = TALK.sending;
  closeTalkAudio();
  await sending;
  const reply = await call("/api/talk/stop", { cancel: Boolean(cancel) || !wasLive });
  if (!cancel && wasLive && reply.ok && reply.body.state === "off") {
    // Too short to hear, or a phone that starts sound only when the finger lifts (iOS).
    toast("Push-to-talk", "Nothing reached the laptop: tap once, speak, then tap again.");
  }
}

function closeTalkAudio() {
  if (TALK.stream) for (const track of TALK.stream.getTracks()) track.stop();
  if (TALK.context) TALK.context.close().catch(() => {});
  TALK.stream = null;
  TALK.context = null;
  TALK.node = null;
  TALK.pending = [];
}

// Every page hears where a press is (api/talk.py): the phone's button, and on the laptop a line
// in the bar while the phone's microphone is on.
HANDLERS.talk = (event) => {
  if (!state.remote) {
    $("phone-live").hidden = event.state !== "listening";
    return;
  }
  const mic = $("mic");
  mic.classList.toggle("talking", event.state === "listening");
  mic.classList.toggle("hearing", event.state === "hearing");
  mic.setAttribute("aria-pressed", String(event.state === "listening"));
  if (event.state !== "listening" && (TALK.live || TALK.starting)) {
    // Ended on the laptop (thirty seconds, or switched off): the microphone off here too.
    TALK.press += 1;
    TALK.live = false;
    TALK.starting = false;
    clearTimeout(TALK.timer);
    closeTalkAudio();
  }
  // Said above the box, never in the hint under it: a line more or less there would move the
  // button out from under the thumb between the two taps (found in the browser check).
  const said = $("talk-state");
  said.textContent = event.state === "listening" ? "Listening: tap to send" : event.state === "hearing" ? "Hearing it on your laptop…" : "";
  said.classList.toggle("hearing", event.state === "hearing");
  said.hidden = event.state === "off";
  if (event.state === "off" && event.detail) toast("Push-to-talk", event.detail);
  if (window.vesperSky) window.vesperSky.energy(event.state === "listening" ? 0.5 : 0);
};
