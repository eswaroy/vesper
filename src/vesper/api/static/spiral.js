"use strict";
// The sky behind vesper ui (2026-10-04): concentric spiral arms of small points of light,
// turning slowly, inner arms faster than outer ones, each point twinkling, warm near the core and
// cool towards the edges. WebGL point sprites in one draw call; a 2D canvas when WebGL is not
// there; a still picture when the person asks for reduced motion; paused while the tab is hidden
// (requestAnimationFrame stops by itself). It reads nothing and sends nothing: pure drawing.
//
// The frame rate is measured, not assumed (invariant 8): window.vesperSky.stats() gives frames
// per second and the 95th-percentile frame time over the last few seconds.

(function () {
  const canvas = document.getElementById("sky");
  if (!canvas) return;

  const ARMS = 4;
  const TWIST = 6.6; // radians an arm winds from the core to the edge
  const STARS = 20000;
  const GLOWS = 420; // large, very faint points along the arms: the haze between the stars
  const STARS_2D = 1000;
  const WARM = [1.0, 0.76, 0.48];
  const COOL = [0.56, 0.72, 1.0];
  const DPR_CAP = 1.5; // a sharper sky is not worth the fill rate
  // The motion is slow (an inner arm turns in about 40 s), so 30 frames a second look as smooth
  // as 60; while the window is not the one in use, 15 still move. Measured: handover 4.3.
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

  // Each point: radius (0..1), its angle at time zero, size in px, a twinkle seed, warmth, a
  // speed jitter. The arms are Archimedean-like curves; points scatter more as they go out.
  function points(stars, glows) {
    const random = generator(20261004);
    const data = new Float32Array((stars + glows) * 6);
    for (let i = 0; i < stars + glows; i += 1) {
      const glow = i >= stars;
      const kind = random();
      const field = !glow && kind < 0.1; // a few stars between the arms
      const bulge = !glow && kind > 0.92; // the bright, crowded core
      const arm = i % ARMS;
      const r = glow
        ? 0.1 + 0.75 * random()
        : bulge
          ? 0.17 * Math.pow(random(), 1.6)
          : 0.012 + 0.988 * Math.pow(random(), 1.15);
      const spread = (0.09 + 0.3 * r) * (glow ? 0.7 : 1);
      const scatter = (random() + random() + random() - 1.5) * spread;
      const angle = field || bulge
        ? random() * Math.PI * 2
        : (arm / ARMS) * Math.PI * 2 + TWIST * r + scatter;
      const big = random() < 0.02;
      const size = glow ? 46 + 80 * random() : big ? 2.8 + 2.2 * random() : 1.1 + 1.6 * random();
      const warmth = Math.min(1, Math.max(0, 1.15 - 1.3 * r + (random() - 0.5) * 0.6));
      const at = i * 6;
      data[at] = r;
      data[at + 1] = angle;
      data[at + 2] = size;
      data[at + 3] = random();
      data[at + 4] = warmth;
      data[at + 5] = random();
    }
    return data;
  }

  // ------------------------------------------------------------------ measuring
  const frames = new Float32Array(240);
  let frameCount = 0;
  let last = 0;
  let drawnAt = 0;
  let energy = 0; // eased towards `wanted`: brighter and a little faster while vesper works
  let wanted = 0;
  let renderer = "none";

  function tick(now) {
    if (last) frames[frameCount % frames.length] = now - last;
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
      points: renderer === "2d" ? STARS_2D : STARS + GLOWS,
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
    // Radius 1 reaches past the corners, so the arms run off the screen rather than stop on it.
    const reach = 0.52 * Math.hypot(width, height);
    return { dpr, width, height, sx: (2 * reach) / width, sy: (2 * reach * 0.82) / height, reach };
  }

  // ------------------------------------------------------------------ WebGL
  const VERTEX = `
    attribute vec3 a_shape;   // radius, angle at time zero, size
    attribute vec3 a_tone;    // twinkle seed, warmth, speed jitter
    uniform float u_time;
    uniform float u_energy;
    uniform vec2 u_scale;
    uniform float u_dpr;
    varying float v_alpha;
    varying float v_warm;
    void main() {
      float r = a_shape.x;
      float omega = (0.034 / (0.16 + r)) * (0.85 + 0.3 * a_tone.z) * (1.0 + 0.6 * u_energy);
      float theta = a_shape.y + omega * u_time;
      float rr = r * (1.0 + 0.012 * sin(u_time * 0.21 + a_tone.x * 6.2831));
      vec2 p = vec2(cos(theta), sin(theta)) * rr;
      gl_Position = vec4(p * u_scale + vec2(0.0, 0.10), 0.0, 1.0);
      float glow = step(20.0, a_shape.z);
      float twinkle = 0.5 + 0.5 * sin(u_time * (0.5 + 1.6 * a_tone.x) * (1.0 + u_energy) + a_tone.x * 40.0);
      float near = 1.0 - smoothstep(0.0, 1.05, r);
      v_alpha = mix((0.35 + 0.65 * twinkle) * (0.45 + 0.55 * near), 0.11 * near + 0.025, glow);
      v_alpha *= 1.0 + 0.35 * u_energy;
      v_warm = a_tone.y;
      gl_PointSize = a_shape.z * u_dpr * mix(0.75 + 0.5 * twinkle, 1.0, glow);
    }`;

  const FRAGMENT = `
    precision mediump float;
    uniform vec3 u_warm_color;
    uniform vec3 u_cool_color;
    varying float v_alpha;
    varying float v_warm;
    void main() {
      vec2 d = gl_PointCoord - 0.5;
      float fall = smoothstep(0.5, 0.0, length(d));
      gl_FragColor = vec4(mix(u_cool_color, u_warm_color, v_warm), fall * fall * v_alpha);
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

    const count = STARS + GLOWS;
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, points(STARS, GLOWS), gl.STATIC_DRAW);
    const shape = gl.getAttribLocation(program, "a_shape");
    const tone = gl.getAttribLocation(program, "a_tone");
    gl.enableVertexAttribArray(shape);
    gl.vertexAttribPointer(shape, 3, gl.FLOAT, false, 24, 0);
    gl.enableVertexAttribArray(tone);
    gl.vertexAttribPointer(tone, 3, gl.FLOAT, false, 24, 12);
    const u = (name) => gl.getUniformLocation(program, name);
    gl.uniform3fv(u("u_warm_color"), WARM);
    gl.uniform3fv(u("u_cool_color"), COOL);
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
      gl.uniform1f(u("u_energy"), energy);
      gl.uniform2f(u("u_scale"), size.sx, size.sy);
      gl.uniform1f(u("u_dpr"), size.dpr);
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
    const data = points(STARS_2D, 0);
    // Each point's colour, worked out once: building a colour string per point per frame cost
    // the 2D sky most of its time (measured, handover 4.3).
    const colours = [];
    for (let i = 0; i < STARS_2D; i += 1) {
      const w = data[i * 6 + 4];
      const channel = (k) => Math.round(255 * (COOL[k] + (WARM[k] - COOL[k]) * w));
      colours.push(`rgb(${channel(0)},${channel(1)},${channel(2)})`);
    }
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
      context.clearRect(0, 0, size.width, size.height);
      context.globalCompositeOperation = "lighter";
      const cx = size.width / 2;
      const cy = size.height / 2 - 0.05 * size.height;
      for (let i = 0; i < STARS_2D; i += 1) {
        const at = i * 6;
        const r = data[at];
        const omega = (0.034 / (0.16 + r)) * (0.85 + 0.3 * data[at + 5]) * (1 + 0.6 * energy);
        const theta = data[at + 1] + omega * time;
        const twinkle = 0.5 + 0.5 * Math.sin(time * (0.5 + 1.6 * data[at + 3]) + data[at + 3] * 40);
        const x = cx + Math.cos(theta) * r * size.reach;
        const y = cy - Math.sin(theta) * r * size.reach * 0.82;
        context.globalAlpha = (0.35 + 0.65 * twinkle) * (0.45 + 0.55 * (1 - Math.min(1, r)));
        context.fillStyle = colours[i];
        const s = data[at + 2] * size.dpr;
        context.fillRect(x - s / 2, y - s / 2, s, s);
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
