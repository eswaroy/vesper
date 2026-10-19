"use strict";
// The sky behind vesper ui (2026-10-04; colours, sizes and motion redone 2026-10-08 against the
// owner's reference picture; made a 3D object on 2026-10-09): a two-armed spiral of light on a
// near-black sky. Each arm is a strand of small blue and orange stars with a few glowing beads
// (blue-white with white centres, a quarter of them peach); a warm-white core whose bulge is a
// ball; a background of stars and faint clouds drifting slowly past, as if the galaxy travelled
// through space. WebGL point sprites in one draw call; a 2D canvas when WebGL is not there; a
// still picture when the person asks for reduced motion; paused while the tab is hidden
// (requestAnimationFrame stops by itself). It sends nothing and stores nothing: pure drawing. The
// one thing it reads is how far the conversation is scrolled.
//
// The arms turn as one shape and the stars shimmer and drift in place on it. The first version
// turned each star at its own speed (inner ones faster), which wound the arms into an even disc
// within half a minute (measured, handover 4.11): a spiral that lasts has to turn together.
//
// The roll (2026-10-09, the owner's idea): the galaxy is a 3D disc, and scrolling the conversation
// rolls it about the screen's horizontal axis like a ball under the page, one radian for every
// galaxy radius scrolled; scrolling back rolls it back to exactly where it was (handover 4.12).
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
  // How many of each, for WebGL and for the 2D canvas. Few large beads (the owner, 2026-10-09:
  // "too many fat dots"); the specks carry the arms.
  const COUNTS = { beads: 180, large: 10, specks: 4200, bulge: 350, dust: 700, field: 700, haze: 200,
    clouds: 4 };
  const COUNTS_2D = { beads: 80, large: 4, specks: 560, bulge: 50, dust: 100, field: 120, haze: 0,
    clouds: 3 };
  // A phone, or a window 640 px wide or less (2026-10-19): about two fifths of the stars and 20
  // frames a second. Decided here, as the script loads, because the sky is built before the page
  // knows anything else; the owner's paired phone is any address but 127.0.0.1.
  const LIGHT = location.hostname !== "127.0.0.1"
    || Boolean(window.matchMedia && matchMedia("(max-width: 640px), (pointer: coarse)").matches);
  const COUNTS_LIGHT = { beads: 90, large: 6, specks: 1600, bulge: 160, dust: 260, field: 260, haze: 80,
    clouds: 3 };
  // The palette, read off the reference: small stars blue, a minority orange, the bright ones
  // blue-white, the core warm white; and the background's clouds, deep blue and violet.
  const PALETTE = [
    [0.35, 0.68, 1.0], // 0 blue: most of the small stars
    [0.45, 0.72, 1.0], // 1 blue-white: the bigger stars' glow, around a white centre
    [1.0, 0.47, 0.18], // 2 orange: two in five specks, a quarter of the beads (white-centred: peach)
    [1.0, 0.94, 0.86], // 3 warm white: the core
    [0.12, 0.22, 0.55], // 4 deep blue: a cloud
    [0.32, 0.18, 0.5], // 5 violet: a cloud
  ];
  const SPIN = (2 * Math.PI) / 160; // radians a second: the whole spiral turns once in 160 s
  const CAMERA = 4.0; // the eye's distance from the galaxy's centre, in galaxy radii
  const SCROLL_EASE_S = 0.12; // the drawn roll glides to the scroll position in about 0.3 s
  // The background drifts down and to the left, as if the galaxy moved up and to the right:
  // the nearest stars cross the screen in about four minutes, the farthest in about sixteen.
  const DRIFT = [-0.0078, -0.0032]; // screen units (the screen is 2 across) a second, nearest layer
  const PARALLAX = 0.0003; // screen units per scrolled pixel, nearest layer
  const DPR_CAP = 1.5; // a sharper sky is not worth the fill rate
  // The motion is slow, so 30 frames a second look as smooth as 60; while the window is not the
  // one in use, 15 still move. Measured: handover 4.3, 4.11 and 4.12.
  const FRAME_MS = 1000 / 30;
  const LIGHT_FRAME_MS = 1000 / 20;
  const AWAY_FRAME_MS = 1000 / 15;
  const interval = () => (document.hasFocus() ? (LIGHT ? LIGHT_FRAME_MS : FRAME_MS) : AWAY_FRAME_MS);
  const reduced = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  // A seeded generator: the same sky every time the page opens. Each population has its own
  // stream, so changing how many of one there are never moves the others.
  function generator(seed) {
    return function () {
      seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // Each point, 11 numbers: radius (0..1 of the reach), angle at time zero and height above the
  // disc (for a background star or cloud: its place on the screen, -1..1, and its depth, 0 far ..
  // 1 near), size in px (a haze: in reaches; a cloud: in screen heights), a twinkle seed, a drift
  // seed, kind (0 a star of the galaxy, 1 a background star, 2 a haze on the galaxy: the core's
  // glow or the arms' bloom, 3 a background cloud), colour (PALETTE index), brightness, glow
  // (0 a plain dot .. 1 a small disc in a wide glow), and how white its centre turns.
  const FIELDS = 11;
  function points(counts) {
    const data = [];
    const put = (...values) => data.push(...values);
    const winding = (r) => Math.log(Math.max(r, R0) / R0) / PITCH;
    // An arm's angle at radius r: trailing behind the turn (the turn is anticlockwise).
    const armAngle = (arm, r) => (arm * 2 * Math.PI) / ARMS - winding(r);
    const stream = (n) => {
      const random = generator(20261008 + 7919 * n);
      return [random, () => (random() + random() + random() + random() - 2) * 1.732];
    };
    // Each arm is a strand of small blue and orange stars with a few glowing beads on its middle
    // line; the arms fade towards their tips; the disc is thin.
    const fade = (r) => 1 - 0.25 * r;
    const onArm = (gauss, arm, along, spread) => {
      const width = (0.012 + 0.02 * along) * spread;
      const r = Math.max(R0 * 0.7, along + gauss() * width);
      return [r, armAngle(arm, along) + (gauss() * width * 0.6) / along];
    };
    let [random, gauss] = stream(1);
    for (let i = 0; i < counts.beads; i += 1) {
      const along = R0 * 1.3 + (1 - R0 * 1.3) * Math.pow(random(), 0.9);
      const [r, angle] = onArm(gauss, i % ARMS, along, 0.5);
      const large = i < counts.large;
      const peach = random() < 0.26;
      put(r, angle, gauss() * 0.012, large ? 26 + 8 * random() : 11 + 6 * random(), random(), random(), 0,
        peach ? 2 : 1, (large ? 1.0 : 0.8) * fade(along), large ? 1.0 : 0.75, large ? 0.9 : 0.55);
    }
    [random, gauss] = stream(2);
    for (let i = 0; i < counts.specks; i += 1) {
      const along = R0 + (1 - R0) * Math.pow(random(), 0.85);
      const [r, angle] = onArm(gauss, i % ARMS, along, 1.6);
      const orange = random() < 0.42;
      put(r, angle, gauss() * 0.025, (orange ? 5 : 4.5) + 2 * random(), random(), random(), 0,
        orange ? 2 : 0, fade(along), 0.15, orange ? 0.12 : 0.35);
    }
    // A faint bloom along the arms, where their light runs together.
    [random, gauss] = stream(3);
    for (let i = 0; i < counts.haze; i += 1) {
      const along = R0 * 2 + (1 - R0 * 2) * random();
      put(along, armAngle(i % ARMS, along), 0, 0.1 + 0.25 * along, random(), random(), 2, 0, 0.24, 0, 0);
    }
    // The crowded middle, warm white and blue-white: a ball, not a disc, so it stays round when
    // the galaxy is rolled edge-on.
    [random, gauss] = stream(4);
    for (let i = 0; i < counts.bulge; i += 1) {
      const glow = random() < 0.15;
      const reach = 0.03 + 0.14 * Math.pow(random(), 1.4);
      const lift = (2 * random() - 1) * 0.85; // up and down, a little flattened
      const flat = Math.sqrt(1 - lift * lift);
      put(reach * flat, random() * 2 * Math.PI, reach * lift, glow ? 5 + 3 * random() : 2 + 2 * random(),
        random(), random(), 0, random() < 0.6 ? 3 : 1, 0.35 + 0.4 * random(), glow ? 0.6 : 0,
        glow ? 0.7 : 0);
    }
    // Faint dust between the arms.
    [random, gauss] = stream(5);
    for (let i = 0; i < counts.dust; i += 1) {
      put(R0 + 0.95 * (1 - R0) * Math.pow(random(), 0.9), random() * 2 * Math.PI, gauss() * 0.03,
        1.6 + 1.0 * random(), random(), random(), 0, random() < 0.18 ? 2 : random() < 0.82 ? 0 : 1,
        0.25 + 0.25 * random(), 0, 0);
    }
    // The background's stars, in three depths: most far (small, dim, slow), some near (larger,
    // brighter, faster); a few of the near ones glow.
    [random, gauss] = stream(6);
    for (let i = 0; i < counts.field; i += 1) {
      const pick = random();
      const depth = pick < 0.6 ? 0.33 * random() : pick < 0.9 ? 0.33 + 0.33 * random() : 0.67 + 0.33 * random();
      const big = depth > 0.67 && random() < 0.3;
      put(random() * 2 - 1, random() * 2 - 1, depth,
        big ? 4 + 3 * random() : (1.5 + 1.2 * random()) * (0.8 + 0.5 * depth), random(), random(), 1,
        random() < 0.1 ? 2 : random() < 0.7 ? 1 : 0, big ? 0.95 : 0.4 + 0.35 * depth + 0.2 * random(),
        big ? 0.6 : 0, big ? 0.8 : 0);
    }
    // The background's clouds: a few very faint wide hazes, as far as the farthest stars.
    [random, gauss] = stream(7);
    for (let i = 0; i < counts.clouds; i += 1) {
      put(random() * 2 - 1, random() * 1.6 - 0.8, 0.02, 0.8 + 0.5 * random(), 0.5, 0, 3, i % 2 ? 5 : 4,
        0.45 + 0.15 * random(), 0, 0);
    }
    // The core, sized by the reach: a bright warm-white centre, its glow, and two wide faint hazes
    // over the galaxy (the widest blue-white).
    put(0, 0, 0, 0.12, 0.5, 0, 2, 3, 1.0, 0, 1.0);
    put(0, 0, 0, 0.5, 0.5, 0, 2, 3, 0.8, 0, 0.6);
    put(0, 0, 0, 1.8, 0.5, 0, 2, 3, 0.3, 0, 0);
    put(0, 0, 0, 2.6, 0.5, 0, 2, 1, 0.34, 0, 0);
    return new Float32Array(data);
  }

  // ------------------------------------------------------------------ measuring, turning, rolling
  const frames = new Float32Array(240);
  let frameCount = 0;
  let last = 0;
  let drawnAt = 0;
  let energy = 0; // eased towards `wanted`: brighter and turning faster while vesper works
  let wanted = 0;
  let spin = 0; // the spiral's angle: integrated, so a change of speed never jumps it
  let scrollTarget = 0; // how far the conversation is scrolled, in CSS pixels
  let scrolled = 0; // the same, eased: what the roll and the parallax are drawn from
  let roll = 0; // the galaxy's roll about the screen's horizontal axis, in radians
  let renderer = "none";
  let pointCount = 0;

  // The conversation's own scroll position, read when it changes (passive: it never slows a scroll).
  const transcript = document.getElementById("transcript");
  if (transcript && !reduced) {
    scrollTarget = transcript.scrollTop;
    transcript.addEventListener("scroll", () => { scrollTarget = transcript.scrollTop; },
      { passive: true });
  }

  function tick(now, radiusCss) {
    if (last) {
      const dt = Math.min(0.1, (now - last) / 1000);
      frames[frameCount % frames.length] = now - last;
      if (!reduced) {
        spin += dt * SPIN * (1 + 1.5 * energy);
        scrolled += (scrollTarget - scrolled) * (1 - Math.exp(-dt / SCROLL_EASE_S));
        if (Math.abs(scrollTarget - scrolled) < 0.05) scrolled = scrollTarget;
      }
    }
    // Like a ball under the page: one radian for every galaxy radius the conversation moves.
    roll = scrolled / Math.max(1, radiusCss);
    frameCount += 1;
    last = now;
    energy += (wanted - energy) * 0.03;
  }

  function stats() {
    const n = Math.min(frameCount - 1, frames.length);
    const where = { roll: Math.round(roll * 10000) / 10000, scroll: Math.round(scrolled * 10) / 10,
      scroll_target: scrollTarget };
    if (n < 10) return { fps: 0, p95_ms: 0, frames: n, renderer, ...where };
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
      ...where,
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
    attribute vec4 a_place;   // radius, angle at time zero, height above the disc, size
                              // (the background: x, y, depth, size)
    attribute vec3 a_motion;  // twinkle seed, drift seed, kind
    attribute vec4 a_look;    // colour index, brightness, glow, white centre
    uniform float u_time;
    uniform float u_spin;
    uniform float u_roll;
    uniform float u_scroll;
    uniform float u_energy;
    uniform vec2 u_scale;
    uniform float u_cy;
    uniform float u_grow;
    uniform float u_reach;
    uniform float u_height;
    uniform float u_max_size;
    uniform vec2 u_drift;
    uniform float u_parallax;
    uniform vec3 u_palette[6];
    varying vec3 v_colour;
    varying vec4 v_look;      // brightness now, glow, white centre, haze
    const float CAMERA = ${CAMERA.toFixed(1)};
    void main() {
      float kind = a_motion.z;
      float twinkle = 0.5 + 0.5 * sin(u_time * (0.5 + 1.7 * a_motion.x) + a_motion.x * 40.0);
      vec2 p;
      float size;
      float light = 1.0;
      if ((kind > 0.5 && kind < 1.5) || kind > 2.5) {
        // The background: drifting past, the nearer the faster, nudged by the scroll; it wraps
        // round a box a little larger than the screen, so nothing appears or vanishes in view.
        float depth = a_place.z;
        float margin = kind > 2.5 ? 1.0 : 0.05;
        vec2 moved = a_place.xy + u_drift * (0.25 + 0.75 * depth) * u_time
          + vec2(0.0, u_scroll * u_parallax * depth);
        p = mod(moved + 1.0 + margin, 2.0 + 2.0 * margin) - 1.0 - margin;
        size = kind > 2.5 ? a_place.w * u_height : a_place.w * u_grow;
      } else {
        // The galaxy: each star turned in the disc's own plane (the spin, as one shape), then the
        // whole disc rolled about the screen's horizontal axis (the scroll), then seen in
        // perspective: the near side larger and brighter than the far one.
        float phase = a_motion.y * 6.2831;
        float rate = 0.25 + 0.45 * fract(a_motion.y * 7.13);
        float drift = step(kind, 0.5);           // the hazes do not drift
        float r = a_place.x + drift * 0.006 * sin(u_time * rate + phase);
        float theta = a_place.y + u_spin + drift * 0.012 * cos(u_time * rate + phase);
        vec3 q = vec3(cos(theta) * r, sin(theta) * r, a_place.z);
        float c = cos(u_roll);
        float s = sin(u_roll);
        q = vec3(q.x, q.y * c + q.z * s, q.z * c - q.y * s); // the near edge comes up and forward
        float near = CAMERA / (CAMERA - q.z);
        p = q.xy * near * u_scale + vec2(0.0, u_cy);
        size = (kind > 1.5 ? a_place.w * u_reach : a_place.w * u_grow) * near;
        // Edge-on, every star of the disc stacks on one line: dimmed a little there, so the line
        // stays a line of light and does not burn to a white bar.
        float edge = sin(u_roll);
        light = kind > 1.5 ? 1.0 : (1.0 + 0.2 * min(q.z, 0.0)) * (1.0 - 0.5 * edge * edge);
      }
      gl_Position = vec4(p, 0.0, 1.0);
      // Plain dots twinkle; the glowing ones only breathe; hazes and clouds hold still.
      float shimmer = mix(0.45 + 0.55 * twinkle, 0.85 + 0.15 * twinkle, a_look.z);
      shimmer = kind > 1.5 ? 1.0 : shimmer;
      v_colour = u_palette[int(a_look.x + 0.5)];
      v_look = vec4(a_look.y * shimmer * light * (1.0 + 0.35 * u_energy), a_look.z, a_look.w,
        step(1.5, kind));
      gl_PointSize = min(u_max_size, size * (0.92 + 0.16 * twinkle * step(kind, 1.5)));
    }`;

  const FRAGMENT = `
    precision mediump float;
    varying vec3 v_colour;
    varying vec4 v_look;      // brightness now, glow, white centre, haze (1: the core, the bloom, a cloud)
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

    const data = points(LIGHT ? COUNTS_LIGHT : COUNTS);
    const count = data.length / FIELDS;
    pointCount = count;
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    const stride = FIELDS * 4;
    for (const [name, size, offset] of [["a_place", 4, 0], ["a_motion", 3, 16], ["a_look", 4, 28]]) {
      const at = gl.getAttribLocation(program, name);
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, size, gl.FLOAT, false, stride, offset);
    }
    const u = (name) => gl.getUniformLocation(program, name);
    gl.uniform3fv(u("u_palette"), PALETTE.flat());
    gl.uniform1f(u("u_max_size"), gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE)[1]);
    gl.uniform2f(u("u_drift"), DRIFT[0], DRIFT[1]);
    gl.uniform1f(u("u_parallax"), PARALLAX);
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
      const size = fit();
      tick(now, size.reach / size.dpr);
      gl.viewport(0, 0, size.width, size.height);
      gl.uniform1f(u("u_time"), reduced ? 30 : (now - started) / 1000);
      gl.uniform1f(u("u_spin"), spin);
      gl.uniform1f(u("u_roll"), roll);
      gl.uniform1f(u("u_scroll"), scrolled);
      gl.uniform1f(u("u_energy"), energy);
      gl.uniform2f(u("u_scale"), size.sx, size.sy);
      gl.uniform1f(u("u_cy"), size.cy);
      gl.uniform1f(u("u_grow"), size.grow);
      gl.uniform1f(u("u_reach"), size.reach);
      gl.uniform1f(u("u_height"), size.height);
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
    const wrap = (value, margin) => {
      const span = 2 + 2 * margin;
      return ((((value + 1 + margin) % span) + span) % span) - 1 - margin;
    };
    const started = performance.now();
    function draw(now) {
      if (!reduced && now - drawnAt < interval() - 4) {
        requestAnimationFrame(draw);
        return;
      }
      drawnAt = now;
      const size = fit();
      tick(now, size.reach / size.dpr);
      const time = reduced ? 30 : (now - started) / 1000;
      const c = Math.cos(roll);
      const s = Math.sin(roll);
      context.globalAlpha = 1;
      context.globalCompositeOperation = "source-over";
      context.clearRect(0, 0, size.width, size.height);
      context.globalCompositeOperation = "lighter";
      const cx = size.width / 2;
      const cy = size.height / 2 - (size.cy * size.height) / 2;
      for (let i = 0; i < count; i += 1) {
        const at = i * FIELDS;
        const kind = data[at + 6];
        const twinkle = 0.5 + 0.5 * Math.sin(time * (0.5 + 1.7 * data[at + 4]) + data[at + 4] * 40);
        let x;
        let y;
        let near = 1;
        let light = 1;
        if (kind === 1 || kind === 3) {
          const depth = data[at + 2];
          const margin = kind === 3 ? 1 : 0.05;
          const speed = 0.25 + 0.75 * depth;
          x = cx + (wrap(data[at] + DRIFT[0] * speed * time, margin) * size.width) / 2;
          y = size.height / 2 - (wrap(data[at + 1] + DRIFT[1] * speed * time + scrolled * PARALLAX * depth,
            margin) * size.height) / 2;
        } else {
          const theta = data[at + 1] + spin;
          const qx = Math.cos(theta) * data[at];
          const qy0 = Math.sin(theta) * data[at];
          const qy = qy0 * c + data[at + 2] * s;
          const qz = data[at + 2] * c - qy0 * s;
          near = CAMERA / (CAMERA - qz);
          x = cx + qx * near * size.reach;
          y = cy - qy * near * size.reach;
          if (kind === 0) light = (1 + 0.2 * Math.min(qz, 0)) * (1 - 0.5 * s * s);
        }
        const glow = data[at + 9];
        const s2 = (kind === 2 ? data[at + 3] * size.reach : kind === 3 ? data[at + 3] * size.height
          : data[at + 3] * size.grow) * near;
        context.globalAlpha = Math.min(1, data[at + 8] * light * (glow || kind >= 2 ? 0.85 + 0.15 * twinkle
          : 0.45 + 0.55 * twinkle));
        if (kind >= 2) {
          context.drawImage(hazes[data[at + 7]], x - s2 / 2, y - s2 / 2, s2, s2);
        } else if (glow || s2 > 3.5) {
          context.drawImage(sprites[data[at + 7]], x - s2 / 2, y - s2 / 2, s2, s2);
        } else {
          context.fillStyle = colours[data[at + 7]];
          context.fillRect(x - s2 / 3, y - s2 / 3, (s2 * 2) / 3, (s2 * 2) / 3);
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
