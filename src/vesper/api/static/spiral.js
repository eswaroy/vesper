"use strict";
// The sky behind vesper ui (2026-10-04; colours, sizes and motion redone 2026-10-08 against the
// owner's reference picture): a two-armed spiral of light on a near-black sky. Each arm is a
// strand of glowing beads, blue-white with white centres and a quarter of them peach, with small
// blue and orange stars scattered around it; a warm-white core; a few fixed stars fill the rest
// of the screen. WebGL point sprites in one draw call; a 2D canvas when WebGL is not
// there; a still picture when the person asks for reduced motion; paused while the tab is hidden
// (requestAnimationFrame stops by itself). It reads nothing and sends nothing: pure drawing.
//
// The arms turn as one shape and the stars shimmer and drift in place on it. The first version
// turned each star at its own speed (inner ones faster), which wound the arms into an even disc
// within half a minute (measured, handover 4.11): a spiral that lasts has to turn together.
//
// The frame rate is measured, not assumed (invariant 8): window.vesperSky.stats() gives frames
// per second and the 95th-percentile frame time over the last few seconds.

(function () {
  const canvas = document.getElementById("sky");
  if (!canvas) return;

  // The shape: r = R0 * e^(PITCH * winding), a logarithmic spiral of about 12 degrees' pitch, so
  // each arm winds about two and a quarter turns from the core to the rim (radius 1).
  const ARMS = 2;
  const PITCH = 0.21;
  const R0 = 0.055;
  // How many of each, for WebGL and for the 2D canvas.
  const COUNTS = { beads: 560, specks: 3600, bulge: 350, dust: 700, field: 520, haze: 200 };
  const COUNTS_2D = { beads: 200, specks: 500, bulge: 50, dust: 100, field: 120, haze: 0 };
  // The palette, read off the reference: small stars blue, a minority orange, the bright ones
  // blue-white, the core warm white.
  const PALETTE = [
    [0.35, 0.68, 1.0], // 0 blue: most of the small stars
    [0.45, 0.72, 1.0], // 1 blue-white: the bigger stars' glow, around a white centre
    [1.0, 0.47, 0.18], // 2 orange: two in five specks, a quarter of the beads (white-centred: peach)
    [1.0, 0.94, 0.86], // 3 warm white: the core
  ];
  const SPIN = (2 * Math.PI) / 160; // radians a second: the whole spiral turns once in 160 s
  const DPR_CAP = 1.5; // a sharper sky is not worth the fill rate
  // The motion is slow, so 30 frames a second look as smooth as 60; while the window is not the
  // one in use, 15 still move. Measured: handover 4.3 and 4.11.
  const FRAME_MS = 1000 / 30;
  const AWAY_FRAME_MS = 1000 / 15;
  const interval = () => (document.hasFocus() ? FRAME_MS : AWAY_FRAME_MS);
  const reduced = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // A seeded generator: the same sky every time the page opens.
  function generator(seed) {
    return function () {
      seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // Each point, 10 numbers: radius (0..1 of the reach) and angle at time zero (for a fixed star,
  // its place on the screen, -1..1), size in px, a twinkle seed, a drift seed, kind (0 a star of
  // the galaxy, 1 a fixed star, 2 a haze: the core's glow or the arms' bloom, sized by the reach),
  // colour (PALETTE index), brightness, glow (0 a plain dot .. 1 a small disc in a wide glow), and
  // how white its centre turns.
  const FIELDS = 10;
  function points(counts) {
    const random = generator(20261008);
    const gauss = () => (random() + random() + random() + random() - 2) * 1.732;
    const data = [];
    const put = (...values) => data.push(...values);
    const winding = (r) => Math.log(Math.max(r, R0) / R0) / PITCH;
    // An arm's angle at radius r: trailing behind the turn (the turn is anticlockwise).
    const armAngle = (arm, r) => (arm * 2 * Math.PI) / ARMS - winding(r);
    const tone = (orange) => (random() < orange ? 2 : random() < 0.82 ? 0 : 1);
    // Each arm is a strand of glowing beads (blue-white, a quarter peach), a few of them large,
    // with small blue and orange stars scattered loosely around it; the arms fade towards their
    // tips. (The reference: a strand, not a wide band of dust.)
    const fade = (r) => 1 - 0.25 * r;
    const onArm = (arm, along, spread) => {
      const width = (0.012 + 0.02 * along) * spread;
      const r = Math.max(R0 * 0.7, along + gauss() * width);
      return [r, armAngle(arm, along) + (gauss() * width * 0.6) / along];
    };
    for (let i = 0; i < counts.beads; i += 1) {
      const along = R0 * 1.3 + (1 - R0 * 1.3) * Math.pow(random(), 0.9);
      const [r, angle] = onArm(i % ARMS, along, 0.5);
      const large = random() < 0.08;
      const peach = random() < 0.26;
      put(r, angle, large ? 32 + 12 * random() : 14 + 8 * random(), random(), random(), 0, peach ? 2 : 1,
        (large ? 1.0 : 0.8) * fade(along), large ? 1.0 : 0.75, large ? 0.95 : 0.7);
    }
    for (let i = 0; i < counts.specks; i += 1) {
      const along = R0 + (1 - R0) * Math.pow(random(), 0.85);
      const [r, angle] = onArm(i % ARMS, along, 1.6);
      const orange = random() < 0.42;
      put(r, angle, (orange ? 5 : 4.5) + 2 * random(), random(), random(), 0, orange ? 2 : 0,
        fade(along), 0.15, orange ? 0.12 : 0.35);
    }
    // A faint bloom along the arms, where their light runs together.
    for (let i = 0; i < counts.haze; i += 1) {
      const along = R0 * 2 + (1 - R0 * 2) * random();
      put(along, armAngle(i % ARMS, along), 0.1 + 0.25 * along, random(), random(), 2, 0, 0.24, 0, 0);
    }
    // The crowded middle: warm white and blue-white.
    for (let i = 0; i < counts.bulge; i += 1) {
      const glow = random() < 0.15;
      put(0.03 + 0.14 * Math.pow(random(), 1.4), random() * 2 * Math.PI,
        glow ? 5 + 3 * random() : 2 + 2 * random(), random(), random(), 0, random() < 0.6 ? 3 : 1,
        0.35 + 0.4 * random(), glow ? 0.6 : 0, glow ? 0.7 : 0);
    }
    // Faint dust between the arms.
    for (let i = 0; i < counts.dust; i += 1) {
      put(R0 + 0.95 * (1 - R0) * Math.pow(random(), 0.9), random() * 2 * Math.PI, 1.6 + 1.0 * random(),
        random(), random(), 0, tone(0.18), 0.25 + 0.25 * random(), 0, 0);
    }
    // Fixed stars over the whole screen; a few larger ones.
    for (let i = 0; i < counts.field; i += 1) {
      const big = random() < 0.04;
      put(random() * 2 - 1, random() * 2 - 1, big ? 4 + 3 * random() : 1.8 + 1.2 * random(), random(),
        random(), 1, random() < 0.1 ? 2 : random() < 0.7 ? 1 : 0, big ? 0.95 : 0.35 + 0.45 * random(),
        big ? 0.6 : 0, big ? 0.8 : 0);
    }
    // The core, sized by the reach: a bright warm-white centre, its glow, and two wide faint hazes
    // over the galaxy (the widest blue-white).
    put(0, 0, 0.12, 0.5, 0, 2, 3, 1.0, 0, 1.0);
    put(0, 0, 0.5, 0.5, 0, 2, 3, 0.8, 0, 0.6);
    put(0, 0, 1.8, 0.5, 0, 2, 3, 0.3, 0, 0);
    put(0, 0, 2.6, 0.5, 0, 2, 1, 0.34, 0, 0);
    return new Float32Array(data);
  }

  // ------------------------------------------------------------------ measuring and turning
  const frames = new Float32Array(240);
  let frameCount = 0;
  let last = 0;
  let drawnAt = 0;
  let energy = 0; // eased towards `wanted`: brighter and turning faster while vesper works
  let wanted = 0;
  let spin = 0; // the spiral's angle: integrated, so a change of speed never jumps it
  let renderer = "none";
  let pointCount = 0;

  function tick(now) {
    if (last) {
      frames[frameCount % frames.length] = now - last;
      if (!reduced) spin += Math.min(0.1, (now - last) / 1000) * SPIN * (1 + 1.5 * energy);
    }
    frameCount += 1;
    last = now;
    energy += (wanted - energy) * 0.03;
  }

  function stats() {
    const n = Math.min(frameCount - 1, frames.length);
    if (n < 10) return { fps: 0, p95_ms: 0, frames: n, renderer };
    const sorted = Array.from(frames.slice(0, n)).sort((a, b) => a - b);
    const mean = sorted.reduce((sum, value) => sum + value, 0) / n;
    return {
      fps: Math.round(1000 / mean),
      p95_ms: Math.round(sorted[Math.min(n - 1, Math.floor(0.95 * n))] * 10) / 10,
      frames: n,
      renderer,
      points: pointCount,
      width: canvas.width,
      height: canvas.height,
    };
  }

  // ------------------------------------------------------------------ the size of things
  function fit() {
    const dpr = Math.min(window.devicePixelRatio || 1, DPR_CAP);
    const width = Math.max(1, Math.floor(window.innerWidth * dpr));
    const height = Math.max(1, Math.floor(window.innerHeight * dpr));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    // A round galaxy in the middle, a little above centre, filling most of the height.
    const reach = 0.5 * Math.min(height, width * 0.9);
    // Stars grow a little with a larger galaxy, so a big screen is not a sparse one.
    const grow = dpr * Math.min(1.6, Math.max(0.8, reach / dpr / 360));
    return { dpr, width, height, reach, grow, sx: (2 * reach) / width, sy: (2 * reach) / height, cy: 0.08 };
  }

  // ------------------------------------------------------------------ WebGL
  const VERTEX = `
    attribute vec3 a_place;   // radius, angle at time zero (a fixed star: x, y), size
    attribute vec3 a_motion;  // twinkle seed, drift seed, kind
    attribute vec4 a_look;    // colour index, brightness, glow, white centre
    uniform float u_time;
    uniform float u_spin;
    uniform float u_energy;
    uniform vec2 u_scale;
    uniform float u_cy;
    uniform float u_grow;
    uniform float u_reach;
    uniform float u_max_size;
    uniform vec3 u_palette[4];
    varying vec3 v_colour;
    varying vec4 v_look;      // brightness now, glow, white centre, haze
    void main() {
      float kind = a_motion.z;
      float twinkle = 0.5 + 0.5 * sin(u_time * (0.5 + 1.7 * a_motion.x) + a_motion.x * 40.0);
      vec2 p;
      float size;
      if (kind > 0.5 && kind < 1.5) {          // a fixed star
        p = a_place.xy;
        size = a_place.z * u_grow;
      } else {
        float phase = a_motion.y * 6.2831;
        float rate = 0.25 + 0.45 * fract(a_motion.y * 7.13);
        float drift = step(kind, 0.5);           // the hazes do not drift
        float r = a_place.x + drift * 0.006 * sin(u_time * rate + phase);
        float theta = a_place.y + u_spin + drift * 0.012 * cos(u_time * rate + phase);
        p = vec2(cos(theta), sin(theta)) * r * u_scale + vec2(0.0, u_cy);
        size = kind > 1.5 ? a_place.z * u_reach : a_place.z * u_grow;
      }
      gl_Position = vec4(p, 0.0, 1.0);
      // Plain dots twinkle; the glowing ones only breathe.
      float shimmer = mix(0.45 + 0.55 * twinkle, 0.85 + 0.15 * twinkle, a_look.z);
      shimmer = kind > 1.5 ? 1.0 : shimmer;
      v_colour = u_palette[int(a_look.x + 0.5)];
      v_look = vec4(a_look.y * shimmer * (1.0 + 0.35 * u_energy), a_look.z, a_look.w, step(1.5, kind));
      gl_PointSize = min(u_max_size, size * (0.92 + 0.16 * twinkle * step(kind, 1.5)));
    }`;

  const FRAGMENT = `
    precision mediump float;
    varying vec3 v_colour;
    varying vec4 v_look;      // brightness now, glow, white centre, haze (1: the core and the bloom)
    void main() {
      vec2 at = (gl_PointCoord - 0.5) * 2.0;
      float d2 = dot(at, at);                         // 0 at the centre, 1 at the edge
      if (d2 > 1.0) discard;
      float d = sqrt(d2);
      // A star: a round disc of its colour, soft at the rim, white at the centre when it is bright,
      // inside a glow. A plain dot fills most of its sprite; a glowing one a third, the rest glow.
      float radius = mix(0.8, 0.34, v_look.y);
      float disc = 1.0 - smoothstep(radius * 0.5, radius, d);
      float glow = v_look.y * 0.7 * exp(-d2 * 3.5) * (1.0 - d2);
      float centre = 1.0 - smoothstep(0.0, radius * 0.75, d);
      // A haze: only a soft fall-off.
      float haze = exp(-d2 * 4.5) * (1.0 - d2);
      float alpha = mix(disc + glow, haze, v_look.w);
      float white = mix(centre, haze, v_look.w) * v_look.z;
      gl_FragColor = vec4(mix(v_colour, vec3(1.0), clamp(white, 0.0, 1.0)), alpha * v_look.x);
    }`;

  function startWebGL() {
    const gl = canvas.getContext("webgl", { alpha: true, antialias: false, premultipliedAlpha: false,
      powerPreference: "low-power" });
    if (!gl) return false;
    function shader(type, source) {
      const s = gl.createShader(type);
      gl.shaderSource(s, source);
      gl.compileShader(s);
      return gl.getShaderParameter(s, gl.COMPILE_STATUS) ? s : null;
    }
    const vs = shader(gl.VERTEX_SHADER, VERTEX);
    const fs = shader(gl.FRAGMENT_SHADER, FRAGMENT);
    if (!vs || !fs) return false;
    const program = gl.createProgram();
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return false;
    gl.useProgram(program);

    const data = points(COUNTS);
    const count = data.length / FIELDS;
    pointCount = count;
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    const stride = FIELDS * 4;
    for (const [name, size, offset] of [["a_place", 3, 0], ["a_motion", 3, 12], ["a_look", 4, 24]]) {
      const at = gl.getAttribLocation(program, name);
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, size, gl.FLOAT, false, stride, offset);
    }
    const u = (name) => gl.getUniformLocation(program, name);
    gl.uniform3fv(u("u_palette"), PALETTE.flat());
    gl.uniform1f(u("u_max_size"), gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE)[1]);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE); // light adds up, as light does
    gl.clearColor(0, 0, 0, 0);
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    renderer = "webgl" + (info ? `: ${gl.getParameter(info.UNMASKED_RENDERER_WEBGL)}` : "");

    const started = performance.now();
    function draw(now) {
      if (!reduced && now - drawnAt < interval() - 4) {
        requestAnimationFrame(draw);
        return;
      }
      drawnAt = now;
      tick(now);
      const size = fit();
      gl.viewport(0, 0, size.width, size.height);
      gl.uniform1f(u("u_time"), reduced ? 30 : (now - started) / 1000);
      gl.uniform1f(u("u_spin"), spin);
      gl.uniform1f(u("u_energy"), energy);
      gl.uniform2f(u("u_scale"), size.sx, size.sy);
      gl.uniform1f(u("u_cy"), size.cy);
      gl.uniform1f(u("u_grow"), size.grow);
      gl.uniform1f(u("u_reach"), size.reach);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.POINTS, 0, count);
      if (!reduced) requestAnimationFrame(draw);
    }
    requestAnimationFrame(draw);
    if (reduced) window.addEventListener("resize", () => requestAnimationFrame(draw));
    return true;
  }

  // ------------------------------------------------------------------ the 2D canvas
  function start2D() {
    const context = canvas.getContext("2d");
    if (!context) return;
    renderer = "2d";
    const data = points(COUNTS_2D);
    const count = data.length / FIELDS;
    pointCount = count;
    // One soft sprite per colour, drawn once: building gradients per point per frame would cost
    // the 2D sky most of its time (measured, handover 4.3).
    // A star: a white centre in a disc of its colour, then its glow. A haze: its colour, fading.
    const sprite = (rgb, stops) => {
      const canvas2 = document.createElement("canvas");
      canvas2.width = canvas2.height = 64;
      const g = canvas2.getContext("2d");
      const fill = g.createRadialGradient(32, 32, 0, 32, 32, 32);
      const c = rgb.map((v) => Math.round(255 * v)).join(",");
      for (const [at, colour, alpha] of stops) fill.addColorStop(at, `rgba(${colour || c},${alpha})`);
      g.fillStyle = fill;
      g.fillRect(0, 0, 64, 64);
      return canvas2;
    };
    const sprites = PALETTE.map((rgb) => sprite(rgb,
      [[0, "255,255,255", 1], [0.2, null, 0.95], [0.34, null, 0.45], [0.6, null, 0.12], [1, null, 0]]));
    const hazes = PALETTE.map((rgb) => sprite(rgb, [[0, null, 1], [0.3, null, 0.3], [0.7, null, 0.04], [1, null, 0]]));
    const colours = PALETTE.map((rgb) => `rgb(${rgb.map((v) => Math.round(255 * v)).join(",")})`);
    const started = performance.now();
    function draw(now) {
      if (!reduced && now - drawnAt < interval() - 4) {
        requestAnimationFrame(draw);
        return;
      }
      drawnAt = now;
      tick(now);
      const size = fit();
      const time = reduced ? 30 : (now - started) / 1000;
      context.globalAlpha = 1;
      context.globalCompositeOperation = "source-over";
      context.clearRect(0, 0, size.width, size.height);
      context.globalCompositeOperation = "lighter";
      const cx = size.width / 2;
      const cy = size.height / 2 - (size.cy * size.height) / 2;
      for (let i = 0; i < count; i += 1) {
        const at = i * FIELDS;
        const kind = data[at + 5];
        const twinkle = 0.5 + 0.5 * Math.sin(time * (0.5 + 1.7 * data[at + 3]) + data[at + 3] * 40);
        let x;
        let y;
        if (kind === 1) {
          x = cx + (data[at] * size.width) / 2;
          y = size.height / 2 - (data[at + 1] * size.height) / 2;
        } else {
          const theta = data[at + 1] + spin;
          x = cx + Math.cos(theta) * data[at] * size.reach;
          y = cy - Math.sin(theta) * data[at] * size.reach;
        }
        const glow = data[at + 8];
        const s = kind === 2 ? data[at + 2] * size.reach : data[at + 2] * size.grow;
        context.globalAlpha = Math.min(1, data[at + 7] * (glow || kind === 2 ? 0.85 + 0.15 * twinkle
          : 0.45 + 0.55 * twinkle));
        if (kind === 2) {
          context.drawImage(hazes[data[at + 6]], x - s / 2, y - s / 2, s, s);
        } else if (glow || s > 3.5) {
          context.drawImage(sprites[data[at + 6]], x - s / 2, y - s / 2, s, s);
        } else {
          context.fillStyle = colours[data[at + 6]];
          context.fillRect(x - s / 3, y - s / 3, (s * 2) / 3, (s * 2) / 3);
        }
      }
      if (!reduced) requestAnimationFrame(draw);
    }
    requestAnimationFrame(draw);
  }

  if (!startWebGL()) start2D();

  // Measuring mode: "&perf=1" in the address the page was opened with (read before the page's
  // script tidies the address). The figures go to the browser's own console, nowhere else.
  if (/(^|[#&])perf=1(&|$)/.test(location.hash)) {
    setInterval(() => console.log(`vesper-sky ${JSON.stringify(stats())}`), 2000);
  }

  window.vesperSky = {
    stats,
    energy(level) { wanted = Math.max(0, Math.min(1, Number(level) || 0)); },
  };
})();
