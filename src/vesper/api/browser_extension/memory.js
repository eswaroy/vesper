// vesper's browsing memory (2026-11-21; documents/browser-extension.md). Registered only while
// the owner has typed `vesper browser memory on`, and only in pages of the sites they allowed
// (`vesper browser memory allow SITE`). A page read for DWELL seconds with its tab in front is
// handed to vesper, which keeps it on this machine, encrypted. Never a page with a password field,
// never a short page, never more than once per address while it is open.
(() => {
  if (window.__vesperMemory) return;
  window.__vesperMemory = true;
  const DWELL_MS = 20000;
  const MIN_CHARS = 500;
  let read = 0;
  let last = Date.now();
  let sentFor = "";

  function tick() {
    const now = Date.now();
    if (document.visibilityState === "visible" && document.hasFocus()) read += now - last;
    last = now;
    if (location.href !== sentFor && read >= DWELL_MS) send();
  }

  function send() {
    const helpers = window.__vesperPage;
    if (!helpers || helpers.hasPasswordField()) return;
    const page = helpers.text(20000);
    if (!page.text || page.text.length < MIN_CHARS) return;
    sentFor = location.href;
    chrome.runtime.sendMessage({ type: "read", url: location.href, title: document.title,
      text: page.text }).catch(() => {});
  }

  // A page that changes its address without loading (a single-page app) starts a new count.
  let seen = location.href;
  setInterval(() => {
    if (location.href !== seen) { seen = location.href; read = 0; }
    tick();
  }, 1000);
})();
