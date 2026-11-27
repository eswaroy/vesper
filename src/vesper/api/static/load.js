"use strict";
// The page's parts, each its own script, run in the order the page's script tags ran them
// (2026-11-15). The paired phone reaches the page through the owner's `tailscale serve`, which was
// measured losing a few of 16 scripts asked for at once (a 502 that never reached vesper) and none
// of 8; one lost part had left the page saying "Not connected" for good. So the parts are fetched
// a few at a time ahead, one that does not arrive is asked for again, and the page starts only
// once every part has run. A part that never arrives is said, never a page half started.
// The page's look (2026-11-22): Midnight, the page as it always was, unless Dark was chosen on this
// browser (Settings, Appearance; :theme). Set here, first, so the page is never drawn in the other.
// A preference of this browser only: it grants nothing and changes nothing vesper does.
const THEME_KEY = "vesper-ui-theme";
const THEMES = { midnight: "#04070d", dark: "#0b0b0c" }; // each look's page colour, for the browser's bar

function applyTheme(name) {
  const theme = Object.prototype.hasOwnProperty.call(THEMES, name) ? name : "midnight";
  document.documentElement.dataset.theme = theme;
  const bar = document.querySelector('meta[name="theme-color"]');
  if (bar) bar.setAttribute("content", THEMES[theme]);
  return theme;
}

function savedTheme() {
  try { return localStorage.getItem(THEME_KEY) || "midnight"; } catch (_) { return "midnight"; }
}

applyTheme(savedTheme());

const PAGE_PARTS = [
  "spiral", "queue", "rich", "canvas", "app", "views", "voicelab", "phoneviews", "today", "evidence",
  "workbench", "history", "shell", "spaces", "github", "menu", "voice", "talk", "orb", "inpanel",
];
const PARTS_AT_ONCE = 4; // fetched ahead at once, at most (8 never failed through the tailnet)
const PART_TRIES = 4; // each part asked for at most this many times
const PART_WAIT_MS = 15000; // a fetch ahead with no answer by then counts as lost

// The element put in the page's head, and whether it loaded. ``wait``: a time limit, only for a
// fetch ahead (it runs nothing); a script has none, since one that answered late would run twice.
function settle(element, wait) {
  return new Promise((resolve) => {
    let timer = null;
    if (wait) timer = setTimeout(() => resolve(false), wait);
    const done = (ok) => () => { clearTimeout(timer); resolve(ok); };
    element.addEventListener("load", done(true), { once: true });
    element.addEventListener("error", done(false), { once: true });
    document.head.append(element);
  });
}

// A fresh address for each try after the first (the server reads only the path), so no cache
// hands back the answer that was lost.
function partAddress(name, attempt) {
  return attempt ? `/static/${name}.js?try=${attempt}` : `/static/${name}.js`;
}

// Fetched without running: the address it arrived at, or "" when no try arrived.
async function fetchAhead(name) {
  for (let attempt = 0; attempt < PART_TRIES; attempt++) {
    const link = document.createElement("link");
    link.rel = "preload";
    link.as = "script";
    link.href = partAddress(name, attempt);
    if (await settle(link, PART_WAIT_MS)) return link.getAttribute("href");
  }
  return "";
}

// Every part fetched ahead in the page's order, at most PARTS_AT_ONCE at a time.
function fetchAll() {
  let running = 0;
  const waiting = [];
  const finished = () => {
    running -= 1;
    if (waiting.length) waiting.shift()();
  };
  return PAGE_PARTS.map((name) => new Promise((resolve) => {
    const go = () => {
      running += 1;
      fetchAhead(name).then((address) => { resolve(address); finished(); });
    };
    if (running < PARTS_AT_ONCE) go();
    else waiting.push(go);
  }));
}

// One part run as its own script, after the one before it (its fetch ahead is used when it
// arrived), and asked for again under a fresh address when it does not arrive.
async function runPart(name, address) {
  for (let attempt = 0; attempt < PART_TRIES; attempt++) {
    const script = document.createElement("script");
    script.src = attempt === 0 && address ? address : partAddress(name, PART_TRIES + attempt);
    script.async = false;
    if (await settle(script)) return true;
  }
  return false;
}

// A part that never arrived: said where the page says whether it is connected.
function notLoaded(name) {
  const words = `Part of the page (${name}.js) did not load: reload the page.`;
  for (const id of ["link-state", "convo-link"]) {
    const said = document.getElementById(id);
    if (said) said.textContent = words;
  }
}

async function loadPage() {
  const fetched = fetchAll();
  for (const [i, name] of PAGE_PARTS.entries()) {
    if (!(await runPart(name, await fetched[i]))) return notLoaded(name);
  }
  start(); // app.js: the page itself
}

loadPage();
