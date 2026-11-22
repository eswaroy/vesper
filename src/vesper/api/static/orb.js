"use strict";
// vesper ui: the orb (2026-10-19, decision 15 of documents/ui-frontend-decision.md; the owner's
// pick, version 1: the galaxy glass with the four dots). A glass sphere after the owner's own
// picture: a small violet galaxy turning in a window at its heart, a tilted ring of light passing
// in front of its lower half, and the four dots in the window saying what vesper is doing. It
// takes the place of the microphone character in the box (38 px) and grows above the box while a
// microphone is live or vesper speaks (96 px).
//
// Drawn on a canvas: the galaxy and the shell once per size, then a frame only while something
// moves (30 a second, 15 while the window is not in front; none at all while every orb is still
// or the page is hidden); under reduced motion, colour only. What it moves with is the server's
// `voice_level` and `speaking` events: numbers, never sound.

const ORB_TAU = Math.PI * 2;
const ORB_COSI = 0.28; // the ring is seen nearly edge on, as in the picture
const ORB_ROLL = -0.3; // and its right side is raised
const ORB_FRAME_MS = 1000 / 30; // as the sky
const ORB_LIGHT_FRAME_MS = 1000 / 20; // on a phone or a narrow window, as the light sky (spiral.js)
const ORB_AWAY_MS = 1000 / 15;
const ORB_LIGHT = location.hostname !== "127.0.0.1"
  || Boolean(window.matchMedia && matchMedia("(max-width: 640px), (pointer: coarse)").matches);
const ORB_REDUCED = Boolean(window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches);
const ORB_TEX = new Map();
const ORBS = new Set();
const ORB_LOOP = { handle: 0, drawnAt: 0, lastT: 0 };
const ORB_LABEL = {
  ready: "ready", standby: "listening for “vesper”", loading: "starting the microphone",
  listening: "listening", working: "working", speaking: "speaking",
  question: "a question is waiting", failed: "something did not work",
};
// Each state's look: the glow, how much the galaxy shows and spins, the ring, the dots.
const ORB_LOOK = {
  ready: { glow: "143,134,255", glowA: 0.1, galaxyA: 0.7, spin: 0, ringA: 0.55, ringSpeed: 0, dotsA: 0.6, still: true },
  standby: { glow: "169,139,255", glowA: 0.14, galaxyA: 0.8, spin: 0.06, ringA: 0.7, ringSpeed: 0.22, breathe: true, dotsA: 0.72 },
  loading: { glow: "95,240,230", glowA: 0.2, galaxyA: 0.8, spin: 0.1, ringA: 0.75, ringSpeed: 0.4, sweep: true, dotsA: 0.85 },
  listening: { glow: "95,240,230", glowA: 0.2, galaxyA: 0.9, spin: 0.12, ringA: 0.85, ringSpeed: 0.5, level: "in", dotsA: 0.96 },
  working: { glow: "143,184,255", glowA: 0.24, galaxyA: 1, spin: 1.1, ringA: 0.9, ringSpeed: 1.9, hud: 1.7, wave: true, dotsA: 0.96 },
  speaking: { glow: "255,194,122", glowA: 0.2, galaxyA: 0.95, spin: 0.2, ringA: 0.9, ringSpeed: 0.8, level: "out", dotsA: 0.96 },
  question: { glow: "255,122,122", glowA: 0.3, galaxyA: 0.7, spin: 0.06, ringA: 0.65, ringSpeed: 0.2, pulse: true, rim: "255,128,128", ringTint: "255,190,190", dotColor: "255,226,226", dotsA: 0.96 },
  failed: { glow: "255,178,122", glowA: 0.2, galaxyA: 0.42, spin: 0, ringA: 0.4, ringSpeed: 0, rim: "255,178,122", ringTint: "255,214,180", still: true, dim: true, dotColor: "255,230,204", dotsA: 0.82 },
};
// How the four dots share a level: a person's voice (in) is uneven, vesper's (out) steadier.
const ORB_WEIGHTS = { in: [0.55, 1, 0.8, 0.62], out: [0.78, 1, 1, 0.78] };

const orbFrac = (x) => x - Math.floor(x);
const orbNoise = (x) => orbFrac(Math.sin(x * 12.9898) * 43758.5453);
const orbRgba = (rgb, a) => `rgba(${rgb},${Math.max(0, Math.min(1, a)).toFixed(3)})`;

function orbRng(seed) {
  let s = seed % 2147483647;
  if (s <= 0) s += 2147483646;
  return () => { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; };
}

// ------------------------------------------------------------------ drawn once per size
// The galaxy: a two-armed logarithmic spiral of violet, blue and pink points round a bright core.
function orbGalaxy(px) {
  const key = `g${px}`;
  if (ORB_TEX.has(key)) return ORB_TEX.get(key);
  const c = document.createElement("canvas");
  c.width = c.height = px;
  const g = c.getContext("2d");
  const R = px / 2;
  const rnd = orbRng(1234567);
  g.translate(R, R);
  const core = g.createRadialGradient(0, 0, 0, 0, 0, R);
  core.addColorStop(0, "rgba(255, 248, 255, 1)");
  core.addColorStop(0.07, "rgba(246, 200, 255, 0.95)");
  core.addColorStop(0.22, "rgba(186, 120, 255, 0.55)");
  core.addColorStop(0.5, "rgba(110, 90, 240, 0.2)");
  core.addColorStop(1, "rgba(70, 70, 210, 0)");
  g.fillStyle = core;
  g.beginPath();
  g.arc(0, 0, R, 0, ORB_TAU);
  g.fill();
  g.globalCompositeOperation = "lighter";
  const n = Math.min(6000, Math.round((px * px) / 30));
  const dot = Math.max(1, px / 220);
  for (let i = 0; i < n; i += 1) {
    const u = Math.pow(rnd(), 0.7);
    const r = R * (0.04 + 0.94 * u);
    const th = Math.log(r / (0.04 * R)) / 0.36 + (i % 2) * Math.PI + (rnd() - 0.5) * 0.55;
    const off = (rnd() - 0.5) * R * (0.03 + 0.16 * u);
    const x = Math.cos(th) * r - Math.sin(th) * off;
    const y = Math.sin(th) * r + Math.cos(th) * off;
    const p = rnd();
    const col = p < 0.45 ? "186,128,255" : p < 0.78 ? "120,160,255" : p < 0.92 ? "255,156,232" : "255,255,255";
    g.fillStyle = orbRgba(col, (0.25 + rnd() * 0.65) * (1 - u * 0.5));
    const s = rnd() < 0.05 ? dot * 2.2 : dot;
    g.fillRect(x - s / 2, y - s / 2, s, s);
  }
  ORB_TEX.set(key, c);
  return c;
}

// The glass's inside: soft violet, blue and teal clouds and pin-point stars; at the larger size,
// constellations and the shell's panel seams too (too small to see in the box).
function orbShell(px, detail) {
  const key = `s${px}${detail ? "d" : ""}`;
  if (ORB_TEX.has(key)) return ORB_TEX.get(key);
  const c = document.createElement("canvas");
  c.width = c.height = px;
  const g = c.getContext("2d");
  const R = px / 2;
  const rnd = orbRng(424242);
  const unit = px / 200;
  g.translate(R, R);
  const clouds = [[-0.35, 0.25, 0.75, "130,95,255", 0.42], [0.3, -0.25, 0.7, "70,115,255", 0.44],
    [-0.1, -0.5, 0.5, "60,210,235", 0.24], [0.45, 0.45, 0.55, "215,110,255", 0.3],
    [-0.62, -0.1, 0.45, "90,175,255", 0.26], [0.1, 0.2, 0.35, "255,140,220", 0.12]];
  for (const [x, y, r, col, a] of clouds) {
    const gr = g.createRadialGradient(x * R, y * R, 0, x * R, y * R, r * R);
    gr.addColorStop(0, orbRgba(col, a));
    gr.addColorStop(1, orbRgba(col, 0));
    g.fillStyle = gr;
    g.beginPath();
    g.arc(x * R, y * R, r * R, 0, ORB_TAU);
    g.fill();
  }
  g.globalCompositeOperation = "lighter";
  const stars = detail ? 260 : 30;
  for (let i = 0; i < stars; i += 1) {
    const r = R * 0.96 * Math.sqrt(rnd());
    const a = rnd() * ORB_TAU;
    g.fillStyle = orbRgba("225,238,255", 0.25 + rnd() * 0.65);
    const s = Math.max(0.8, unit * (rnd() < 0.12 ? 2.1 : 1));
    g.fillRect(Math.cos(a) * r, Math.sin(a) * r, s, s);
  }
  g.globalCompositeOperation = "source-over";
  if (detail) {
    g.lineWidth = Math.max(0.7, unit * 0.9);
    for (const [sx, sy] of [[-0.62, 0.12], [-0.3, 0.52], [0.18, 0.66]]) {
      const pts = [];
      let x = sx * R;
      let y = sy * R;
      for (let j = 0; j < 5; j += 1) {
        pts.push([x, y]);
        x += (rnd() - 0.4) * 0.3 * R;
        y += (rnd() - 0.5) * 0.3 * R;
      }
      g.strokeStyle = "rgba(170, 215, 255, 0.42)";
      g.beginPath();
      pts.forEach(([x1, y1], j) => (j ? g.lineTo(x1, y1) : g.moveTo(x1, y1)));
      g.stroke();
      g.fillStyle = "rgba(240, 248, 255, 0.95)";
      for (const [x1, y1] of pts) {
        g.beginPath();
        g.arc(x1, y1, Math.max(0.8, unit * 1.7), 0, ORB_TAU);
        g.fill();
      }
    }
    g.lineWidth = Math.max(0.8, unit * 1.2);
    g.strokeStyle = "rgba(180, 215, 255, 0.3)";
    g.beginPath();
    g.ellipse(-0.1 * R, 0.12 * R, 0.98 * R, 0.6 * R, -0.42, -1.25, 1.75);
    g.stroke();
    g.beginPath();
    g.ellipse(-0.42 * R, 0, 0.5 * R, 0.98 * R, 0, 1.6, 4.7);
    g.stroke();
  }
  ORB_TEX.set(key, c);
  return c;
}

// The ring: particles in lanes, a few bright bands, and dust scattered off its far end.
function orbRing(R, detail) {
  const rnd = orbRng(97531 + Math.round(R * 10));
  const inner = detail ? 1.15 : 1.1;
  const outer = detail ? 1.78 : 1.34;
  const grain = detail ? Math.max(1, R / 70) : 0.9;
  const parts = [];
  for (let i = 0, n = detail ? 520 : 70; i < n; i += 1) {
    const lane = rnd();
    const u = lane < 0.42 ? 0.1 + 0.28 * rnd() : lane < 0.84 ? 0.5 + 0.32 * rnd() : rnd();
    const r = R * (inner + (outer - inner) * u);
    const pick = rnd();
    parts.push({
      r, phi: rnd() * ORB_TAU, speed: 0.85 / Math.pow(r / R, 1.5),
      s: Math.max(0.8, (rnd() < 0.08 ? 2.2 : 1.1) * grain),
      col: pick < 0.5 ? "255,246,240" : pick < 0.74 ? "214,198,255" : pick < 0.9 ? "255,212,160" : "150,238,235",
      a: 0.3 + rnd() * 0.65,
    });
  }
  if (detail) {
    for (let i = 0; i < 90; i += 1) {
      const k = rnd();
      parts.push({ r: R * (outer + 0.02 + 0.32 * k), phi: -0.5 + 0.9 * rnd(), speed: 0,
        s: Math.max(0.8, 1.1 * grain), col: "255,240,236", a: (0.2 + 0.5 * rnd()) * (1 - k) });
    }
  }
  const lanes = detail ? [0.08, 0.16, 0.24, 0.33, 0.55, 0.63, 0.72, 0.86] : [0.25, 0.7];
  const bands = lanes.map((u, k) => ({
    r: R * (inner + (outer - inner) * u),
    w: Math.max(0.6, R * (detail ? 0.012 : 0.03) * (k % 3 === 1 ? 1.8 : 1)),
    a: 0.22 + 0.1 * (k % 3),
    col: ["255,236,240", "214,198,255", "255,220,180"][k % 3],
  }));
  return { parts, bands, inner: inner * R, outer: outer * R };
}

// ------------------------------------------------------------------ one orb
// An orb in `host`, `size` CSS px across (its ring reaches beyond: the canvas is larger and
// centred on the host). set(state), level(value) for the voice it moves with, destroy().
function makeOrb(host, size) {
  const detail = size >= 64;
  const R = size / 2;
  const W = Math.ceil(size * (detail ? 1.9 : 1.45));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const canvas = document.createElement("canvas");
  canvas.className = "orb-canvas";
  canvas.width = canvas.height = Math.round(W * dpr);
  canvas.style.width = canvas.style.height = `${W}px`;
  canvas.style.left = canvas.style.top = `${(size - W) / 2}px`;
  canvas.setAttribute("aria-hidden", "true");
  host.append(canvas);
  const o = {
    host, canvas, ctx: canvas.getContext("2d"), size, R, W, dpr, detail,
    state: "ready", lv: 0, lvs: [0, 0, 0, 0], target: 0, levelAt: 0, measured: false,
    seed: Math.random() * 1000, spin: Math.random() * ORB_TAU, phase: Math.random() * 10, hud: Math.random() * ORB_TAU,
    galaxy: orbGalaxy(Math.max(24, Math.round(R * (detail ? 0.95 : 1.1) * dpr))),
    shell: orbShell(Math.round(size * dpr), detail),
    ring: orbRing(R, detail),
  };
  o.set = (state) => {
    if (!ORB_LOOK[state] || state === o.state) return;
    o.state = state;
    if (!ORB_LOOK[state].level) { o.lv = 0; o.lvs.fill(0); o.target = 0; }
    orbDraw(o, performance.now() / 1000, 0);
    orbWake();
  };
  o.level = (value, measured) => {
    o.target = Math.max(0, Math.min(1, Number(value) || 0));
    o.levelAt = performance.now();
    o.measured = measured !== false;
  };
  o.destroy = () => { ORBS.delete(o); canvas.remove(); };
  ORBS.add(o);
  orbDraw(o, performance.now() / 1000, 0);
  return o;
}

function orbMoving(o) {
  return !ORB_REDUCED && !ORB_LOOK[o.state].still && o.canvas.isConnected && o.host.offsetParent !== null;
}

// The levels ease towards what was last heard; with no new number for a moment they fall away.
// Speaking in a voice the server cannot measure (Windows' own) pulses steadily instead.
function orbStep(o, t) {
  const look = ORB_LOOK[o.state];
  if (!look.level) return;
  let target = o.target;
  const quiet = performance.now() - o.levelAt;
  if (look.level === "out" && (!o.measured || quiet > 600)) target = 0.45 + 0.3 * Math.sin(t * 5.2 + o.seed);
  else if (quiet > 300) target *= Math.max(0, 1 - (quiet - 300) / 500);
  o.lv += (target - o.lv) * 0.45;
  const weights = ORB_WEIGHTS[look.level];
  for (let i = 0; i < 4; i += 1) {
    const jitter = look.level === "out" ? 1 : 0.65 + 0.7 * orbNoise(Math.floor(t * 12) + i * 7.1 + o.seed);
    o.lvs[i] += (Math.min(1, o.lv * weights[i] * jitter) - o.lvs[i]) * 0.55;
  }
}

function orbWake() {
  if (ORB_LOOP.handle || ORB_REDUCED || document.hidden) return;
  if (![...ORBS].some(orbMoving)) return;
  ORB_LOOP.lastT = 0;
  ORB_LOOP.handle = requestAnimationFrame(orbFrame);
}

function orbFrame(now) {
  ORB_LOOP.handle = 0;
  const moving = [...ORBS].filter(orbMoving);
  if (!moving.length || document.hidden) return; // still again: no more frames until a change
  ORB_LOOP.handle = requestAnimationFrame(orbFrame);
  const every = !document.hasFocus() ? ORB_AWAY_MS : ORB_LIGHT ? ORB_LIGHT_FRAME_MS : ORB_FRAME_MS;
  if (now - ORB_LOOP.drawnAt < every) return;
  const t = now / 1000;
  const dt = ORB_LOOP.lastT ? Math.min(0.1, t - ORB_LOOP.lastT) : 0;
  ORB_LOOP.drawnAt = now;
  ORB_LOOP.lastT = t;
  for (const o of moving) {
    orbStep(o, t);
    orbDraw(o, t, dt);
  }
}

document.addEventListener("visibilitychange", orbWake);

// ------------------------------------------------------------------ drawing a frame
function orbDraw(o, t, dt) {
  const look = ORB_LOOK[o.state];
  const ctx = o.ctx;
  const R = o.R;
  const cx = o.W / 2;
  const cy = o.W / 2;
  const still = ORB_REDUCED;
  const lvl = still ? 0 : o.lv;
  if (!still) {
    o.spin += dt * look.spin * (look.level === "out" ? 1 + lvl : 1);
    o.phase += dt * look.ringSpeed * (1 + (look.level ? 1.4 * lvl : 0));
    o.hud += dt * (look.hud || 0.15);
  }
  const breath = look.breathe && !still ? 0.5 + 0.5 * Math.sin((t * ORB_TAU) / 3.6) : 0;
  ctx.setTransform(o.dpr, 0, 0, o.dpr, 0, 0);
  ctx.clearRect(0, 0, o.W, o.W);
  const ga = look.glowA + (look.level ? 0.3 * lvl : 0) + 0.12 * breath;
  const glow = ctx.createRadialGradient(cx, cy, R * 0.8, cx, cy, R * 1.6);
  glow.addColorStop(0, orbRgba(look.glow, ga));
  glow.addColorStop(1, orbRgba(look.glow, 0));
  ctx.fillStyle = glow;
  ctx.beginPath();
  ctx.arc(cx, cy, R * 1.6, 0, ORB_TAU);
  ctx.fill();
  orbDrawRing(o, cx, cy, false, look, lvl, breath);
  orbDrawSphere(o, cx, cy, look, lvl);
  orbDrawRing(o, cx, cy, true, look, lvl, breath);
  orbDrawDots(o, cx, cy, look, t);
  if (look.sweep && !still) { // the microphone starting: a light sweeps round the rim
    const a = (t * ORB_TAU) / 1.1;
    ctx.save();
    ctx.lineCap = "round";
    ctx.strokeStyle = "rgba(140, 245, 240, 0.95)";
    ctx.lineWidth = Math.max(1.5, R * 0.07);
    ctx.beginPath();
    ctx.arc(cx, cy, R * 0.97, a, a + 1.3);
    ctx.stroke();
    ctx.restore();
  }
  if (look.pulse) { // a question waiting: a red ring goes out from the rim
    const p = still ? 0.35 : (t % 1.3) / 1.3;
    ctx.strokeStyle = orbRgba("255,120,120", 0.9 * (1 - p));
    ctx.lineWidth = Math.max(1.5, R * 0.06);
    ctx.beginPath();
    ctx.arc(cx, cy, R * (1.03 + 0.42 * p), 0, ORB_TAU);
    ctx.stroke();
  }
}

function orbDrawRing(o, cx, cy, front, look, lvl, breath) {
  const ctx = o.ctx;
  const R = o.R;
  const bright = look.ringA * (1 + (look.level ? 0.75 * lvl : 0) + 0.3 * breath) * (front ? 1.15 : 0.85);
  const from = front ? 0 : Math.PI;
  const to = front ? Math.PI : ORB_TAU;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(ORB_ROLL);
  ctx.globalCompositeOperation = "lighter"; // light adds up, as in the picture's bands
  const mid = (o.ring.inner + o.ring.outer) / 2;
  ctx.beginPath();
  ctx.ellipse(0, 0, mid, mid * ORB_COSI, 0, from, to);
  ctx.strokeStyle = orbRgba(look.ringTint || "200,190,255", 0.07 * bright);
  ctx.lineWidth = (o.ring.outer - o.ring.inner) * 0.95;
  ctx.stroke();
  for (const b of o.ring.bands) {
    ctx.beginPath();
    ctx.ellipse(0, 0, b.r, b.r * ORB_COSI, 0, from, to);
    ctx.strokeStyle = orbRgba(look.ringTint || b.col, b.a * 0.3 * bright);
    ctx.lineWidth = b.w * 4;
    ctx.stroke();
    ctx.strokeStyle = orbRgba(look.ringTint || b.col, b.a * 1.5 * bright);
    ctx.lineWidth = b.w;
    ctx.stroke();
  }
  for (const p of o.ring.parts) {
    const phi = p.phi + o.phase * p.speed;
    const s = Math.sin(phi);
    if ((s >= 0) !== front) continue;
    const x = Math.cos(phi) * p.r;
    const y = s * p.r * ORB_COSI;
    if (!front && x * x + y * y < R * R) continue; // behind the sphere
    ctx.fillStyle = orbRgba(look.ringTint || p.col, p.a * bright);
    ctx.fillRect(x - p.s / 2, y - p.s / 2, p.s, p.s);
  }
  ctx.restore();
}

function orbDrawSphere(o, cx, cy, look, lvl) {
  const ctx = o.ctx;
  const R = o.R;
  const lens = o.detail ? { x: cx + R * 0.14, y: cy - R * 0.16, r: R * 0.58 } : { x: cx + R * 0.04, y: cy - R * 0.04, r: R * 0.6 };
  o.lens = lens;
  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, R, 0, ORB_TAU);
  ctx.clip();
  const body = ctx.createRadialGradient(cx - R * 0.3, cy - R * 0.35, R * 0.05, cx, cy, R * 1.05);
  body.addColorStop(0, "#3b2c92");
  body.addColorStop(0.45, "#1e1f66");
  body.addColorStop(0.8, "#101344");
  body.addColorStop(1, "#080a24");
  ctx.fillStyle = body;
  ctx.fillRect(cx - R, cy - R, 2 * R, 2 * R);
  ctx.globalAlpha = look.dim ? 0.55 : 1;
  ctx.drawImage(o.shell, cx - R, cy - R, 2 * R, 2 * R);
  ctx.globalAlpha = 1;
  if (o.detail) { // the window the galaxy sits in
    const win = ctx.createRadialGradient(lens.x, lens.y, lens.r * 0.2, lens.x, lens.y, lens.r);
    win.addColorStop(0, "rgba(14, 10, 46, 0.1)");
    win.addColorStop(1, "rgba(8, 8, 30, 0.45)");
    ctx.fillStyle = win;
    ctx.beginPath();
    ctx.arc(lens.x, lens.y, lens.r, 0, ORB_TAU);
    ctx.fill();
  }
  const gd = R * (o.detail ? 0.95 : 1.1) * (look.level === "out" ? 1 + 0.12 * lvl : 1);
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.globalAlpha = Math.min(1, look.galaxyA * (look.level === "out" ? 0.8 + 0.4 * lvl : 1));
  ctx.translate(lens.x, lens.y);
  ctx.rotate(o.spin);
  ctx.drawImage(o.galaxy, -gd / 2, -gd / 2, gd, gd);
  ctx.restore();
  if (o.detail) orbDrawDials(o, lens, look);
  const vig = ctx.createRadialGradient(cx - R * 0.12, cy - R * 0.12, R * 0.5, cx, cy, R);
  vig.addColorStop(0, "rgba(3, 5, 18, 0)");
  vig.addColorStop(1, "rgba(3, 5, 18, 0.55)");
  ctx.fillStyle = vig;
  ctx.fillRect(cx - R, cy - R, 2 * R, 2 * R);
  ctx.save(); // the glass: a soft highlight top left
  ctx.translate(cx - R * 0.38, cy - R * 0.46);
  ctx.rotate(-0.6);
  ctx.scale(1, 0.5);
  const spec = ctx.createRadialGradient(0, 0, 0, 0, 0, R * 0.55);
  spec.addColorStop(0, "rgba(255, 255, 255, 0.45)");
  spec.addColorStop(1, "rgba(255, 255, 255, 0)");
  ctx.fillStyle = spec;
  ctx.beginPath();
  ctx.arc(0, 0, R * 0.55, 0, ORB_TAU);
  ctx.fill();
  ctx.restore();
  const lit = ctx.createRadialGradient(cx + R * 0.4, cy + R * 0.55, 0, cx + R * 0.4, cy + R * 0.55, R * 0.75);
  lit.addColorStop(0, "rgba(120, 235, 255, 0.14)");
  lit.addColorStop(1, "rgba(120, 235, 255, 0)");
  ctx.fillStyle = lit;
  ctx.fillRect(cx - R, cy - R, 2 * R, 2 * R);
  const edge = ctx.createRadialGradient(cx, cy, R * 0.78, cx, cy, R); // light caught in the edge
  edge.addColorStop(0, "rgba(140, 230, 255, 0)");
  edge.addColorStop(1, "rgba(150, 225, 255, 0.3)");
  ctx.fillStyle = edge;
  ctx.fillRect(cx - R, cy - R, 2 * R, 2 * R);
  ctx.lineCap = "round"; // a lit crescent along the upper left
  for (let k = 0; k < 3; k += 1) {
    ctx.strokeStyle = `rgba(235, 250, 255, ${(0.32 - k * 0.09).toFixed(2)})`;
    ctx.lineWidth = Math.max(1, R * (0.025 + k * 0.03));
    ctx.beginPath();
    ctx.arc(cx, cy, R * (0.9 - k * 0.012), Math.PI * 1.08, Math.PI * 1.52);
    ctx.stroke();
  }
  ctx.restore();
  ctx.save(); // the iridescent rim
  let stroke = "rgba(170, 200, 255, 0.6)";
  if (look.rim) stroke = orbRgba(look.rim, 0.9);
  else if (ctx.createConicGradient) {
    stroke = ctx.createConicGradient(-0.9, cx, cy);
    stroke.addColorStop(0, "rgba(130, 240, 255, 0.9)");
    stroke.addColorStop(0.3, "rgba(196, 150, 255, 0.6)");
    stroke.addColorStop(0.55, "rgba(255, 170, 225, 0.45)");
    stroke.addColorStop(0.8, "rgba(255, 226, 180, 0.55)");
    stroke.addColorStop(1, "rgba(130, 240, 255, 0.9)");
  }
  ctx.strokeStyle = stroke;
  ctx.lineWidth = Math.max(1, R * 0.055);
  ctx.beginPath();
  ctx.arc(cx, cy, R - ctx.lineWidth / 2, 0, ORB_TAU);
  ctx.stroke();
  ctx.restore();
}

function orbDrawDials(o, lens, look) {
  const ctx = o.ctx;
  const R = o.R;
  const { x, y, r } = lens;
  ctx.save();
  ctx.lineCap = "round";
  ctx.lineWidth = Math.max(1, R * 0.016);
  ctx.strokeStyle = "rgba(205, 235, 255, 0.55)";
  ctx.beginPath();
  ctx.arc(x, y, r, 0, ORB_TAU);
  ctx.stroke();
  ctx.lineWidth = Math.max(1, R * 0.03);
  ctx.strokeStyle = look.rim ? orbRgba(look.rim, 0.75) : "rgba(110, 240, 240, 0.75)";
  for (let k = 0; k < 5; k += 1) {
    const a = o.hud + (k * ORB_TAU) / 5;
    ctx.beginPath();
    ctx.arc(x, y, r * 0.8, a, a + 0.6);
    ctx.stroke();
  }
  ctx.strokeStyle = look.rim ? orbRgba(look.rim, 0.6) : "rgba(255, 170, 110, 0.7)";
  ctx.beginPath();
  ctx.arc(x, y, r * 0.68, -o.hud * 0.7 + 2.2, -o.hud * 0.7 + 3.1);
  ctx.stroke();
  ctx.lineWidth = Math.max(0.6, R * 0.01);
  ctx.strokeStyle = "rgba(220, 240, 255, 0.35)";
  for (let k = 0; k < 48; k += 1) {
    const a = -o.hud * 0.4 + (k * ORB_TAU) / 48;
    const r1 = r * 0.95;
    const r2 = r * (k % 6 === 0 ? 0.86 : 0.91);
    ctx.beginPath();
    ctx.moveTo(x + Math.cos(a) * r1, y + Math.sin(a) * r1);
    ctx.lineTo(x + Math.cos(a) * r2, y + Math.sin(a) * r2);
    ctx.stroke();
  }
  ctx.restore();
}

// The four dots in the window: still while ready, stretched by a voice, hopping while vesper works.
function orbDrawDots(o, cx, cy, look, t) {
  const ctx = o.ctx;
  const R = o.R;
  const at = o.lens || { x: cx, y: cy };
  const d = Math.max(2.4, R * (o.detail ? 0.15 : 0.2));
  const gap = d * 0.62;
  const total = 4 * d + 3 * gap;
  const back = ctx.createRadialGradient(at.x, at.y, 0, at.x, at.y, total * 0.8);
  back.addColorStop(0, "rgba(6, 6, 24, 0.5)");
  back.addColorStop(1, "rgba(6, 6, 24, 0)");
  ctx.fillStyle = back;
  ctx.beginPath();
  ctx.arc(at.x, at.y, total * 0.8, 0, ORB_TAU);
  ctx.fill();
  ctx.fillStyle = orbRgba(look.dotColor || "247,243,255", look.dotsA);
  for (let i = 0; i < 4; i += 1) {
    let height = d;
    let dy = 0;
    if (look.level && !ORB_REDUCED) height = d * (1 + 2.3 * o.lvs[i]);
    if (look.wave && !ORB_REDUCED) {
      const ph = orbFrac(t / 1.15 - i * 0.1);
      dy = ph < 0.45 ? -d * 1.2 * Math.sin((Math.PI * ph) / 0.45) : 0;
    }
    const x = at.x - total / 2 + i * (d + gap);
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, at.y - height / 2 + dy, d, height, d / 2);
    else ctx.rect(x, at.y - height / 2 + dy, d, height);
    ctx.fill();
  }
}

// ------------------------------------------------------------------ the page's orb
// The orb shows above the box while this page's microphone listens or vesper speaks. Since
// 2026-11-22 (the owner: "instead of orb symbol for voice turn on, use the ... voice symbol") the
// box's own microphone button is a round voice button with five bars, not a small orb: the bars
// move with the same levels the orb does (--lv on the button), and the button's state classes
// stay voice.js's and talk.js's. Each page shows its own microphone: the laptop's (voice.js) or,
// on the paired phone, its push-to-talk (talk.js). Fed by app.js's dispatch.
const ORB_PAGE = { big: null, talk: "off", speaking: false, failedUntil: 0, shown: "ready" };
const ORB_FAILED_MS = 6000; // something did not work: amber this long, then ready again

function wireOrb() {
  if (ORB_PAGE.big || !document.createElement("canvas").getContext) return;
  ORB_PAGE.big = makeOrb($("orb-big"), 96);
  orbRefresh();
}

// What this page's orb says now, most urgent first.
function orbNow() {
  if (document.body.classList.contains("asking")) return "question";
  if (ORB_PAGE.speaking) return "speaking";
  const mic = state.remote ? ORB_PAGE.talk : state.voice || "off";
  if (mic === "listening") return "listening";
  if (mic === "loading") return "loading";
  if (mic === "hearing" || document.querySelector(".turn.busy")) return "working";
  if (mic === "standby") return "standby";
  if (ORB_PAGE.failedUntil > performance.now()) return "failed";
  return "ready";
}

function orbRefresh() {
  if (!ORB_PAGE.big) return;
  const now = orbNow();
  ORB_PAGE.shown = now;
  ORB_PAGE.big.set(now);
  $("orb-big").hidden = now !== "listening" && now !== "speaking";
  $("mic").dataset.orb = now; // the voice button's bars follow the same state (style.css)
  orbWake();
}

// The levels this page's orb and voice button move with: its own microphone's (the phone's press
// is marked as the phone's), and vesper's voice, measured only where vesper plays it.
function orbSeen(event) {
  if (event.type === "voice_level") {
    const mine = event.dir === "out" || (event.from === "phone") === Boolean(state.remote);
    if (mine) {
      $("mic").style.setProperty("--lv", Math.max(0, Math.min(1, Number(event.level) || 0)).toFixed(3));
      if (ORB_PAGE.big) {
        ORB_PAGE.big.level(event.level, true);
        orbWake();
      }
    }
    return;
  }
  if (event.type === "speaking") ORB_PAGE.speaking = Boolean(event.on);
  if (event.type === "talk") ORB_PAGE.talk = event.state;
  const failed = ((event.type === "voice" || event.type === "talk") && event.state === "off" && event.detail)
    || (event.type === "result" && (event.kind === "failed" || event.kind === "blocked" || event.status === "error"));
  if (failed) {
    ORB_PAGE.failedUntil = performance.now() + ORB_FAILED_MS;
    setTimeout(orbRefresh, ORB_FAILED_MS + 50); // amber for a while, then ready again
  }
  orbRefresh();
}

window.vesperOrb = { seen: orbSeen, refresh: orbRefresh, state: () => ORB_PAGE.shown };
wireOrb();
