"use strict";
// Voices (2026-11-21, the owner's request; documents/voices-gallery.md): every voice on this
// laptop as a planet of an orrery around vesper's core. The rings are what you hear in a voice:
// American, British and Indian English, and apart, in gold, the voice Telugu words are said in.
// The core is the voice vesper speaks with now. A planet plays a sample made on this laptop
// (POST /api/voices/sample: a WAV made in memory, nothing kept), drawn as it sounds; "Speak as"
// flies the planet into the core and saves the choice (POST /api/voices/use), which outlasts
// closing the page and restarting vesper. Nothing here downloads a voice.

const LAB = {
  root: null, data: null, selected: null, ctx: null, sources: [], analyser: null, bins: null,
  playing: null, raf: 0, tour: false, asking: 0,
};

// Each ring: the voices on it, its radius (a share of the orrery's width) and one turn's seconds.
const LAB_RINGS = [
  { key: "American", r: 0.185, turn: 150 },
  { key: "British", r: 0.275, turn: 210 },
  { key: "Indian", r: 0.365, turn: 260 },
  { key: "Telugu", r: 0.46, turn: 340 },
];

function labCalm() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

async function showVoices() {
  labStop();
  LAB.tour = false;
  const body = drawer("Voices");
  const reply = await get("/api/voices");
  if (!reply.ok) return body.replaceChildren(el("p", "detail", reply.body.error || "The voices could not be read."));
  LAB.data = reply.body;
  body.replaceChildren();
  const lab = el("div", "voicelab");
  const sky = el("div", "orrery");
  sky.setAttribute("role", "group");
  sky.setAttribute("aria-label", "The voices on this laptop");
  const side = el("aside", "voice-side");
  add(lab, sky, side);
  add(body, el("p", "sub voicelab-lead", "Every voice here lives on this laptop. Pick a planet to hear it; the one in the middle is how vesper sounds now."), lab);
  LAB.root = lab;
  labDraw(sky);
  const first = LAB.data.voices.find((v) => v.chosen && v.slot === "speaker") || LAB.data.voices[0];
  labSelect(first, { play: false });
  labLoop();
}

// ------------------------------------------------------------------ the orrery
function labDraw(sky) {
  sky.replaceChildren();
  const canvas = el("canvas", "orrery-sound");
  canvas.setAttribute("aria-hidden", "true");
  sky.append(canvas);
  const voices = LAB.data.voices;
  LAB_RINGS.forEach((ring, index) => {
    const on = voices.filter((v) => (v.slot === "telugu" ? "Telugu" : v.accent) === ring.key);
    if (!on.length) return;
    const orbit = el("div", `orbit${ring.key === "Telugu" ? " orbit-telugu" : ""}`);
    orbit.style.setProperty("--d", `${ring.r * 200}%`);
    orbit.style.setProperty("--turn", `${ring.turn}s`);
    orbit.style.setProperty("--way", index % 2 ? "reverse" : "normal");
    orbit.style.setProperty("--back", index % 2 ? "normal" : "reverse");
    // The ring's name stays still at the upper left, under the planets passing over it.
    const label = el("span", `orbit-name${ring.key === "Telugu" ? " orbit-name-telugu" : ""}`,
      ring.key === "Telugu" ? "Telugu, for Telugu words" : `${ring.key} English`);
    const turn = (148 * Math.PI) / 180;
    label.style.left = `${50 + Math.cos(turn) * ring.r * 100}%`;
    label.style.top = `${50 - Math.sin(turn) * ring.r * 100}%`;
    sky.append(label);
    on.forEach((voice, n) => {
      const angle = (360 / on.length) * n + index * 37 + 20;
      const arm = el("div", "arm");
      arm.style.setProperty("--a", `${angle}deg`);
      const planet = el("button", "planet");
      planet.type = "button";
      planet.dataset.voice = voice.id;
      planet.style.setProperty("--h", voice.hue);
      planet.classList.toggle("chosen", voice.chosen);
      planet.classList.toggle("missing", !voice.here);
      planet.setAttribute("aria-label", labDescribe(voice));
      const upright = el("span", "upright");
      const face = el("span", "face");
      add(face, el("span", "globe"), el("span", "pname", voice.name));
      upright.append(face);
      planet.append(upright);
      planet.addEventListener("click", () => labSelect(voice, { play: voice.here }));
      arm.append(planet);
      orbit.append(arm);
    });
    sky.append(orbit);
  });
  const core = el("button", "core");
  core.type = "button";
  core.addEventListener("click", () => {
    const now = voices.find((v) => v.chosen && v.slot === "speaker");
    if (now) labSelect(now, { play: now.here });
  });
  sky.append(core);
  labCore();
  sky.addEventListener("pointerenter", () => sky.classList.add("held"));
  sky.addEventListener("pointerleave", () => { if (!LAB.playing) sky.classList.remove("held"); });
  sky.addEventListener("keydown", labKeys);
}

function labDescribe(voice) {
  const kind = voice.slot === "telugu" ? "Telugu" : `${voice.accent} English`;
  let words = `${voice.name}, ${kind}, ${voice.gender}`;
  if (voice.chosen) words += voice.slot === "telugu" ? ", the Telugu voice now" : ", vesper speaks as this voice now";
  if (!voice.here) words += ", not on this laptop";
  return words;
}

function labCore() {
  const core = LAB.root && LAB.root.querySelector(".core");
  if (!core) return;
  const now = LAB.data.voices.find((v) => v.chosen && v.slot === "speaker");
  core.style.setProperty("--core-h", now ? now.hue : 220);
  core.replaceChildren(el("span", "core-small", "vesper speaks as"), el("span", "core-name", now ? now.name : "Windows' default"));
  core.setAttribute("aria-label", `vesper speaks as ${now ? now.name : "Windows' default voice"}. Hear it.`);
}

function labKeys(event) {
  const planets = [...LAB.root.querySelectorAll(".planet")];
  const at = planets.indexOf(document.activeElement);
  if (at < 0 || !["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"].includes(event.key)) return;
  event.preventDefault();
  const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1;
  planets[(at + step + planets.length) % planets.length].focus();
}

// ------------------------------------------------------------------ one voice, up close
function labSelect(voice, { play }) {
  LAB.selected = voice;
  for (const planet of LAB.root.querySelectorAll(".planet")) planet.classList.toggle("selected", planet.dataset.voice === voice.id);
  const side = LAB.root.querySelector(".voice-side");
  side.style.setProperty("--h", voice.hue);
  const telugu = voice.slot === "telugu";
  const what = telugu ? "Telugu" : `${voice.accent} English`;
  const made = voice.kind === "neural" ? `a neural voice (${voice.engine}) running on this laptop` : "one of Windows' own voices";
  const name = el("h2", "voice-name", voice.name);
  side.replaceChildren(name, el("p", "voice-what", `${what}, ${voice.gender}. ${made[0].toUpperCase()}${made.slice(1)}.`));
  if (!voice.here) {
    add(side, el("p", "warn", `Not on this laptop: ${voice.why}.`));
    return;
  }
  const hear = el("button", "voice-hear", `Hear ${voice.name}`);
  hear.type = "button";
  hear.addEventListener("click", () => labPlay(voice));
  const actions = add(el("div", "voice-actions"), hear);
  if (voice.chosen) {
    add(actions, el("span", "voice-chosen", telugu ? `${voice.name} says the Telugu words` : `vesper speaks as ${voice.name}`));
  } else {
    const use = el("button", "voice-use", telugu ? `Use ${voice.name} for Telugu` : `Speak as ${voice.name}`);
    use.type = "button";
    use.addEventListener("click", () => labUse(voice, use));
    actions.append(use);
  }
  side.append(actions);
  if (telugu && !LAB.data.telugu_on) {
    const command = "vesper voice language on te";
    add(side, el("p", "note", "Telugu is off, so vesper says nothing in Telugu yet. It is switched on at a terminal:"),
      add(el("p", "command-line"), el("code", "command", command), copyButton(command)));
  }
  const form = el("form", "voice-words");
  const words = el("input");
  words.type = "text";
  words.maxLength = LAB.data.max_words;
  words.placeholder = telugu ? "Type something in Telugu to hear it" : "Type anything to hear it in this voice";
  words.setAttribute("aria-label", `Words for ${voice.name} to say`);
  const say = el("button", null, "Say it");
  say.type = "submit";
  add(form, words, say);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (words.value.trim()) labPlay(voice, words.value.trim());
  });
  const tour = el("button", "voice-tour", LAB.tour ? "Stop the tour" : "Hear them all");
  tour.type = "button";
  tour.addEventListener("click", () => (LAB.tour ? labEndTour() : labTour()));
  add(side, form, el("p", "sub", "Your words are turned into sound on this laptop and not kept."), tour);
  if (play) labPlay(voice);
}

// ------------------------------------------------------------------ hearing
// One part (a sentence) at a time: the first plays while the next is made on the laptop, and
// each is queued to start the moment the one before it ends, so the line is heard as one.
async function labSample(voice, text, part) {
  const reply = await fetch("/api/voices/sample", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Vesper-Token": state.token },
    body: JSON.stringify({ voice: voice.id, text: text || "", part }),
  });
  if (!reply.ok) {
    const data = await reply.json().catch(() => ({}));
    throw new Error(data.error || `status ${reply.status}`);
  }
  return { bytes: await reply.arrayBuffer(), parts: Number(reply.headers.get("X-Voice-Parts") || 1) };
}

function labPlanet(voice) {
  return LAB.root && LAB.root.querySelector(`.planet[data-voice="${CSS.escape(voice.id)}"]`);
}

function labOpen() {
  return Boolean(LAB.root && document.body.contains(LAB.root));
}

async function labPlay(voice, text) {
  labStop();
  const asking = ++LAB.asking;
  const planet = labPlanet(voice);
  if (planet) planet.classList.add("thinking");
  LAB.root.querySelector(".orrery").classList.add("held");
  // A neural voice is loaded on this laptop the first time it speaks: said, never a silent wait.
  const side = LAB.root.querySelector(".voice-side");
  const status = el("p", "voice-status", `${voice.name} is getting ready…`);
  status.setAttribute("role", "status");
  if (LAB.selected && LAB.selected.id === voice.id) side.append(status);
  const slow = setTimeout(() => {
    status.textContent = `${voice.name} is waking up on this laptop: a few seconds more.`;
  }, 2500);
  let first;
  try {
    first = await labSample(voice, text, 0);
    LAB.ctx = LAB.ctx || new AudioContext();
    if (LAB.ctx.state === "suspended") await LAB.ctx.resume();
    first.buffer = await LAB.ctx.decodeAudioData(first.bytes);
  } catch (error) {
    if (asking === LAB.asking) toast(`${voice.name} could not speak`, String(error.message || error));
    return false;
  } finally {
    clearTimeout(slow);
    status.remove();
    if (planet) planet.classList.remove("thinking");
  }
  if (asking !== LAB.asking || !labOpen()) return false;
  const ctx = LAB.ctx;
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 256;
  analyser.smoothingTimeConstant = 0.72;
  analyser.connect(ctx.destination);
  LAB.analyser = analyser;
  LAB.bins = new Uint8Array(analyser.frequencyBinCount);
  LAB.sources = [];
  LAB.playing = voice;
  if (planet) planet.classList.add("speaking");
  let at = ctx.currentTime + 0.04;
  const queue = (buffer) => {
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(analyser);
    if (at < ctx.currentTime) at = ctx.currentTime + 0.02; // the next part came late: no overlap
    source.start(at);
    at += buffer.duration;
    LAB.sources.push(source);
    return source;
  };
  let last = queue(first.buffer);
  for (let part = 1; part < first.parts; part++) {
    let buffer;
    try {
      buffer = await ctx.decodeAudioData((await labSample(voice, text, part)).bytes);
    } catch (error) {
      break; // what was made is heard; the rest is left
    }
    if (asking !== LAB.asking || !labOpen()) return false;
    last = queue(buffer);
  }
  await new Promise((resolve) => { last.onended = resolve; });
  if (asking !== LAB.asking) return false;
  LAB.sources = [];
  LAB.playing = null;
  if (planet) planet.classList.remove("speaking");
  const sky = LAB.root && LAB.root.querySelector(".orrery");
  if (sky && !sky.matches(":hover")) sky.classList.remove("held");
  return true;
}

function labStop() {
  LAB.asking++; // a line still being made is dropped when it arrives
  for (const source of LAB.sources || []) {
    try { source.stop(); } catch (error) { /* not started or already ended */ }
  }
  LAB.sources = [];
  if (LAB.playing) {
    const planet = labPlanet(LAB.playing);
    if (planet) planet.classList.remove("speaking");
  }
  LAB.playing = null;
}

async function labTour() {
  LAB.tour = true;
  const order = LAB.data.voices.filter((v) => v.here);
  for (const voice of order) {
    if (!LAB.tour || !LAB.root || !document.body.contains(LAB.root)) break;
    labSelect(voice, { play: false });
    const planet = labPlanet(voice);
    if (planet) planet.focus({ preventScroll: true });
    const heard = await labPlay(voice);
    if (!heard || !LAB.tour) break;
    await new Promise((resolve) => setTimeout(resolve, 450));
  }
  labEndTour();
}

function labEndTour() {
  LAB.tour = false;
  labStop();
  if (LAB.selected && LAB.root && document.body.contains(LAB.root)) labSelect(LAB.selected, { play: false });
}

// ------------------------------------------------------------------ choosing
async function labUse(voice, button) {
  button.disabled = true;
  button.textContent = `Loading ${voice.name}…`;
  const reply = await call("/api/voices/use", { voice: voice.id });
  if (!reply.ok) {
    button.disabled = false;
    button.textContent = voice.slot === "telugu" ? `Use ${voice.name} for Telugu` : `Speak as ${voice.name}`;
    toast(`${voice.name} was not chosen`, reply.body.error || `status ${reply.status}`);
    return;
  }
  await labFly(voice);
  for (const other of LAB.data.voices) if (other.slot === voice.slot) other.chosen = other.id === voice.id;
  for (const planet of LAB.root.querySelectorAll(".planet")) {
    const found = LAB.data.voices.find((v) => v.id === planet.dataset.voice);
    planet.classList.toggle("chosen", Boolean(found && found.chosen));
    if (found) planet.setAttribute("aria-label", labDescribe(found));
  }
  if (voice.slot === "speaker") labCore();
  labSelect(voice, { play: false });
  toast(voice.slot === "telugu" ? `${voice.name} says the Telugu words now` : `vesper speaks as ${voice.name} now`,
    "Saved on this laptop: it stays after you close the page or restart vesper. The page's spoken replies and reminders use it at once; vesper voice and the tray on their next start.");
}

function labFly(voice) {
  const planet = labPlanet(voice);
  const core = LAB.root.querySelector(".core");
  if (!planet || !core || labCalm()) return Promise.resolve();
  const from = planet.querySelector(".globe").getBoundingClientRect();
  const to = core.getBoundingClientRect();
  const comet = el("div", "comet");
  comet.style.setProperty("--h", voice.hue);
  Object.assign(comet.style, { left: `${from.left}px`, top: `${from.top}px`, width: `${from.width}px`, height: `${from.height}px` });
  document.body.append(comet);
  const dx = to.left + to.width / 2 - (from.left + from.width / 2);
  const dy = to.top + to.height / 2 - (from.top + from.height / 2);
  const bend = Math.hypot(dx, dy) * 0.35;
  const flight = comet.animate([
    { transform: "translate(0, 0) scale(1)", opacity: 1 },
    { transform: `translate(${dx * 0.45 - dy / Math.hypot(dx, dy || 1) * bend}px, ${dy * 0.45 + dx / Math.hypot(dx, dy || 1) * bend}px) scale(1.5)`, opacity: 1, offset: 0.5 },
    { transform: `translate(${dx}px, ${dy}px) scale(2.6)`, opacity: 0 },
  ], { duration: 950, easing: "cubic-bezier(0.55, 0, 0.25, 1)" });
  return flight.finished.then(() => {
    comet.remove();
    core.classList.remove("absorb");
    void core.offsetWidth; // the shockwave starts again for each choice
    core.classList.add("absorb");
  }).catch(() => comet.remove());
}

// ------------------------------------------------------------------ the sound, drawn
function labLoop() {
  cancelAnimationFrame(LAB.raf);
  const frame = () => {
    if (!LAB.root || !document.body.contains(LAB.root) || LAB.root.closest("[hidden]")) {
      labStop();
      LAB.tour = false;
      return; // the view was closed: the sound and the drawing stop with it
    }
    labPaint();
    LAB.raf = requestAnimationFrame(frame);
  };
  LAB.raf = requestAnimationFrame(frame);
}

function labPaint() {
  const canvas = LAB.root.querySelector(".orrery-sound");
  if (!canvas) return;
  const box = canvas.getBoundingClientRect();
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  if (canvas.width !== Math.round(box.width * ratio)) {
    canvas.width = Math.round(box.width * ratio);
    canvas.height = Math.round(box.height * ratio);
  }
  const g = canvas.getContext("2d");
  g.setTransform(ratio, 0, 0, ratio, 0, 0);
  g.clearRect(0, 0, box.width, box.height);
  if (!LAB.playing || !LAB.analyser) return;
  LAB.analyser.getByteFrequencyData(LAB.bins);
  const planet = labPlanet(LAB.playing);
  const globe = planet && planet.querySelector(".globe");
  if (!globe) return;
  const at = globe.getBoundingClientRect();
  const x = at.left + at.width / 2 - box.left;
  const y = at.top + at.height / 2 - box.top;
  const base = at.width / 2 + 5;
  const hue = LAB.playing.hue;
  const bars = 56;
  let total = 0;
  for (let i = 0; i < bars; i++) {
    const value = LAB.bins[Math.floor((i / bars) * LAB.bins.length * 0.75)] / 255;
    total += value;
    const turn = (i / bars) * Math.PI * 2 - Math.PI / 2;
    const length = 4 + value * value * base * 1.9;
    g.strokeStyle = `hsla(${hue}, 90%, ${62 + value * 25}%, ${0.35 + value * 0.6})`;
    g.lineWidth = 2;
    g.lineCap = "round";
    g.beginPath();
    g.moveTo(x + Math.cos(turn) * base, y + Math.sin(turn) * base);
    g.lineTo(x + Math.cos(turn) * (base + length), y + Math.sin(turn) * (base + length));
    g.stroke();
  }
  const loud = total / bars;
  // The voice's echo: a ring that widens with how loud it is, and a thread of light to the core.
  g.strokeStyle = `hsla(${hue}, 90%, 75%, ${0.15 + loud * 0.5})`;
  g.lineWidth = 1.5;
  g.beginPath();
  g.arc(x, y, base * (1.9 + loud * 2.2), 0, Math.PI * 2);
  g.stroke();
  const core = LAB.root.querySelector(".core").getBoundingClientRect();
  const cx = core.left + core.width / 2 - box.left;
  const cy = core.top + core.height / 2 - box.top;
  const thread = g.createLinearGradient(x, y, cx, cy);
  thread.addColorStop(0, `hsla(${hue}, 90%, 75%, ${0.1 + loud * 0.6})`);
  thread.addColorStop(1, "hsla(0, 0%, 100%, 0)");
  g.strokeStyle = thread;
  g.lineWidth = 1 + loud * 3;
  g.beginPath();
  g.moveTo(x, y);
  g.lineTo(cx, cy);
  g.stroke();
}
