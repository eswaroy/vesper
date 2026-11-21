// vesper's side panel (2026-11-21; documents/browser-extension.md). vesper's own page, beside any
// page: the panel asks vesper ui (through the bridge) for a one-time address of its page, shows it
// in a frame, and is its window onto the browser: which tab is in front, its shortcuts, and, when
// the owner asks, the page's text or the selection, handed to the page as material (marked as
// pasted, so nothing in it can choose what vesper does without asking).
(() => {
  const $ = (id) => document.getElementById(id);
  const frame = $("frame");
  let origin = ""; // vesper's page: http://127.0.0.1:<port>
  let ready = false;
  let queued = []; // what to tell the page once it says it is ready

  for (const button of document.querySelectorAll(".copy[data-copy]")) {
    button.addEventListener("click", () => navigator.clipboard.writeText(button.dataset.copy));
  }

  function say(text) {
    $("message").hidden = false;
    $("message-text").textContent = text;
    frame.hidden = true;
    $("state").textContent = "not ready";
    $("orb").src = "icons/off-32.png";
  }

  async function open() {
    $("message").hidden = true;
    $("state").textContent = "opening…";
    ready = false;
    const reply = await chrome.runtime.sendMessage({ type: "panel" }).catch(() => null);
    if (!reply || !reply.ok || !reply.result || !reply.result.url) {
      say((reply && reply.error) || "vesper ui is not running.");
      return;
    }
    const url = new URL(reply.result.url);
    origin = url.origin;
    if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(origin)) { say("vesper gave an address that is not this computer's."); return; }
    frame.src = url.href;
    frame.hidden = false;
    $("state").textContent = "ready";
    $("orb").src = "icons/on-32.png";
    $("reload").hidden = false;
  }

  function tell(message) {
    if (!ready || !origin) { queued.push(message); return; }
    frame.contentWindow.postMessage(message, origin);
  }

  async function tellTab() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab) return;
    tell({ type: "vesper-tab", title: tab.title || "", url: tab.url || "",
      shortcuts: vesperRules.shortcuts(tab.url || "") });
  }

  // What the popup or the menu left for the panel: words, maybe with the page or the selection.
  async function takePending() {
    const found = await chrome.runtime.sendMessage({ type: "pending-take" }).catch(() => null);
    if (!found) return;
    let context = null;
    if (found.context === "selection" && found.text) {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      context = { kind: "selection", title: tab ? tab.title : "", url: tab ? tab.url : "", text: found.text };
    } else if (found.context) {
      context = await chrome.runtime.sendMessage({ type: "context", what: found.context }).catch(() => null);
    }
    tell({ type: "vesper-ask", words: found.words || "", send: Boolean(found.send), context });
  }

  window.addEventListener("message", async (event) => {
    if (!origin || event.origin !== origin || event.source !== frame.contentWindow) return;
    const message = event.data || {};
    if (message.type === "vesper-ready") {
      ready = true;
      const waiting = queued;
      queued = [];
      waiting.forEach((m) => frame.contentWindow.postMessage(m, origin));
      tellTab();
      takePending();
    } else if (message.type === "vesper-want" && ["page", "selection"].includes(message.what)) {
      const found = await chrome.runtime.sendMessage({ type: "context", what: message.what }).catch(() => null);
      tell({ type: "vesper-context", context: found || { error: "the page could not be read" } });
    }
  });

  chrome.runtime.onMessage.addListener((message) => {
    if (message && message.type === "pending") takePending();
  });
  chrome.tabs.onActivated.addListener(tellTab);
  chrome.tabs.onUpdated.addListener((id, change) => { if (change.status === "complete") tellTab(); });
  $("retry").addEventListener("click", open);
  $("reload").addEventListener("click", open);
  open();
})();
