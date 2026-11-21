"use strict";
// vesper's page inside the browser extension's side panel (2026-11-21; documents/browser-
// extension.md). Only at /panel, framed by vesper's own extension: anywhere else this does nothing.
// It listens to that one parent and to no other window, shows the tab in front with its
// shortcuts, and attaches the page's text or the selection when the owner asks, as material: it
// goes with the request marked as pasted (core/provenance.py), so nothing written in a page can
// choose what vesper does without asking first.
(() => {
  const EXTENSION = "chrome-extension://jeeoaehppbaifdfcmcnodibmaganhohg";
  const MAX_MATERIAL = 40000;
  window.vesperPanel = null;
  if (location.pathname !== "/panel" || window.parent === window) return;
  document.body.classList.add("in-panel");

  let context = null; // {kind, title, url, text, cut}
  const part = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text) el.textContent = text;
    return el;
  };
  const bar = part("div", "panel-context");
  const tabLine = part("div", "panel-tab");
  tabLine.append(part("span", "panel-on", "On"), part("span", "panel-title"));
  const actions = part("div", "panel-actions");
  for (const [what, label] of [["page", "+ This page"], ["selection", "+ Selection"]]) {
    const button = part("button", "", label);
    button.type = "button";
    button.dataset.want = what;
    actions.appendChild(button);
  }
  const attachedLine = part("div", "panel-attached");
  attachedLine.hidden = true;
  bar.append(tabLine, actions, part("div", "panel-shortcuts"), attachedLine);
  const prompt = document.getElementById("prompt");
  prompt.insertBefore(bar, prompt.querySelector(".box"));

  const post = (message) => window.parent.postMessage(message, EXTENSION);

  for (const button of bar.querySelectorAll("[data-want]")) {
    button.addEventListener("click", () => post({ type: "vesper-want", what: button.dataset.want }));
  }

  function showTab(message) {
    bar.querySelector(".panel-title").textContent = message.title || message.url || "";
    bar.querySelector(".panel-title").title = message.url || "";
    const box = bar.querySelector(".panel-shortcuts");
    box.textContent = "";
    for (const item of (message.shortcuts || []).slice(0, 8)) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip";
      chip.textContent = item.label;
      chip.title = item.words;
      chip.addEventListener("click", () => ask({ words: item.words, send: item.send }));
      box.appendChild(chip);
    }
  }

  function render() {
    const shown = bar.querySelector(".panel-attached");
    shown.textContent = "";
    shown.hidden = !context;
    if (!context) return;
    const label = document.createElement("span");
    const what = context.kind === "selection" ? "Selection from" : "Page:";
    label.textContent = `${what} ${context.title || context.url} (${context.text.length.toLocaleString()} characters${context.cut ? ", the first part" : ""})`;
    const drop = document.createElement("button");
    drop.type = "button";
    drop.textContent = "×";
    drop.title = "Do not send it";
    drop.addEventListener("click", () => { context = null; render(); });
    shown.append(label, drop);
  }

  function setContext(found) {
    if (!found || found.error || !found.text) {
      if (typeof toast === "function") toast("Nothing attached", (found && found.error) || "the page gave no text");
      return;
    }
    context = { kind: found.kind === "selection" ? "selection" : "page", title: String(found.title || ""),
      url: String(found.url || ""), text: String(found.text).slice(0, MAX_MATERIAL),
      cut: Boolean(found.cut) || String(found.text).length > MAX_MATERIAL };
    render();
  }

  function ask(message) {
    if (message.context) setContext(message.context);
    const words = document.getElementById("words");
    if (message.words) words.value = message.words;
    if (typeof autosize === "function") autosize();
    words.focus();
    if (message.send && words.value.trim()) prompt.requestSubmit();
  }

  window.addEventListener("message", (event) => {
    if (event.origin !== EXTENSION || event.source !== window.parent) return;
    const message = event.data || {};
    if (message.type === "vesper-tab") showTab(message);
    else if (message.type === "vesper-context") setContext(message.context);
    else if (message.type === "vesper-ask") ask(message);
  });

  // app.js asks before it sends: the words, and with them the material, marked as pasted.
  window.vesperPanel = {
    attach(words) {
      if (!context) return null;
      const material = `${context.kind === "selection" ? "Selected on" : "The page"} "${context.title}" (${context.url}):\n\n${context.text}`;
      return { text: `${words}\n\n${material}`, material,
        shown: `${words} (with ${context.kind === "selection" ? "the selection from" : "the page"} ${context.title || context.url})` };
    },
    sent() { context = null; render(); },
  };

  // Ready once the page holds its token: then the panel may hand over what it was asked.
  const started = Date.now();
  const waitBegun = setInterval(() => {
    if ((typeof state !== "undefined" && state.begun) || Date.now() - started > 20000) {
      clearInterval(waitBegun);
      post({ type: "vesper-ready" });
    }
  }, 100);
})();
