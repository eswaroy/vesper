// vesper's browser bridge (2026-10-24, stage 2 of the task runner; documents/task-runner.md).
// One connection to vesper's native host (com.vesper.bridge, registered by `vesper browser
// setup` for this extension's id only). vesper asks; this answers: the tabs, a page's structure
// (content.js), one action on one element, a navigation. Nothing is sent anywhere else, nothing
// is stored but whether "watch me" is recording, and nothing happens unless vesper asks.
const HOST = "com.vesper.bridge";
const RESTRICTED = /^(chrome|edge|comet|brave|about|devtools|chrome-extension|view-source):/;
// https pages the browsers let no extension script either: their extension galleries (2026-10-25,
// the owner's task stopped on the Chrome Web Store: "The extensions gallery cannot be scripted.").
const GALLERIES = /^https:\/\/(chromewebstore\.google\.com|chrome\.google\.com\/webstore|microsoftedge\.microsoft\.com\/addons)(\/|$)/;
let port = null;
let retry = 1000;
let recordingTab = null;

function connect() {
  if (port) return; // one connection: startup, install and load may all ask
  try {
    port = chrome.runtime.connectNative(HOST);
  } catch (error) {
    schedule();
    return;
  }
  port.onMessage.addListener(onCommand);
  port.onDisconnect.addListener(() => {
    port = null;
    schedule();
  });
  port.postMessage({ hello: { browser: browserName(), version: chrome.runtime.getManifest().version } });
  retry = 1000;
}

function schedule() {
  setTimeout(connect, retry);
  retry = Math.min(retry * 2, 60000);
}

function browserName() {
  const brands = (navigator.userAgentData && navigator.userAgentData.brands) || [];
  const named = brands.map((b) => b.brand.toLowerCase()).join(" ");
  if (named.includes("edge")) return "edge";
  if (named.includes("brave")) return "brave";
  if (named.includes("comet") || named.includes("perplexity")) return "comet";
  return "chrome";
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) throw new Error("no tab is open");
  return tab;
}

async function inPage(tabId, func, args) {
  const tab = await chrome.tabs.get(tabId);
  if (!tab.url || RESTRICTED.test(tab.url) || GALLERIES.test(tab.url)) {
    throw new Error("the browser does not let extensions read this kind of page");
  }
  await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
  const [done] = await chrome.scripting.executeScript({ target: { tabId }, func, args });
  return done ? done.result : null;
}

function waitLoaded(tabId, timeoutMs) {
  return new Promise((resolve) => {
    const timer = setTimeout(finish, timeoutMs);
    function finish() {
      clearTimeout(timer);
      chrome.tabs.onUpdated.removeListener(listen);
      resolve();
    }
    function listen(id, change) {
      if (id === tabId && change.status === "complete") finish();
    }
    chrome.tabs.onUpdated.addListener(listen);
    chrome.tabs.get(tabId).then((tab) => { if (tab.status === "complete") finish(); });
  });
}

async function tabDescription(tabId) {
  const tab = await chrome.tabs.get(tabId);
  return { tab: tab.id, url: tab.url || "", title: tab.title || "" };
}

const COMMANDS = {
  async tabs() {
    const tabs = await chrome.tabs.query({});
    // "last": when the tab was last in front (Chrome 121+), so vesper acts on the page the
    // person was on, never on vesper's own page they are typing into.
    return tabs.map((t) => ({ tab: t.id, title: t.title || "", url: t.url || "", active: t.active,
      window: t.windowId, last: t.lastAccessed || 0 }));
  },
  async active() {
    return tabDescription((await activeTab()).id);
  },
  async snapshot({ tab, limit }) {
    const tabId = tab || (await activeTab()).id;
    const page = await inPage(tabId, (n) => window.__vesper.snapshot(n), [limit || 300]);
    return { tab: tabId, ...page };
  },
  async act({ tab, command }) {
    const tabId = tab || (await activeTab()).id;
    const before = await tabDescription(tabId);
    const done = await inPage(tabId, (c) => window.__vesper.act(c), [command]);
    await waitLoaded(tabId, 6000);
    const after = await tabDescription(tabId);
    return { ...(done || {}), before, after };
  },
  async open({ url, new_tab, tab }) {
    if (!/^https?:\/\//i.test(url || "")) throw new Error("only an http(s) address is opened");
    if (new_tab) {
      const beside = tab ? await chrome.tabs.get(tab) : null;
      const made = await chrome.tabs.create({ url, active: true,
        ...(beside ? { windowId: beside.windowId, index: beside.index + 1 } : {}) });
      await waitLoaded(made.id, 10000);
      return tabDescription(made.id);
    }
    const target = tab || (await activeTab()).id;
    await chrome.tabs.update(target, { url, active: true });
    await waitLoaded(target, 10000);
    return tabDescription(target);
  },
  async back({ tab }) {
    const tabId = tab || (await activeTab()).id;
    await chrome.tabs.goBack(tabId);
    await waitLoaded(tabId, 6000);
    return tabDescription(tabId);
  },
  async activate({ tab }) {
    const found = await chrome.tabs.update(tab, { active: true });
    await chrome.windows.update(found.windowId, { focused: true });
    return tabDescription(tab);
  },
  async record({ on }) {
    // "Watch me": the page script notes clicks and typing (never a password) while on; it is
    // put into every page the recorded tab loads, and what it noted is handed back when off.
    const tabId = (await activeTab()).id;
    if (on) {
      recordingTab = tabId;
      await chrome.storage.session.set({ recording: tabId, steps: [] });
      await inPage(tabId, () => window.__vesper.record(true), []);
      return { recording: true, tab: tabId };
    }
    const stored = await chrome.storage.session.get(["recording", "steps"]);
    const target = stored.recording || recordingTab;
    let last = [];
    if (target) {
      try { last = await inPage(target, () => window.__vesper.record(false), []) || []; }
      catch (error) { last = []; }
    }
    recordingTab = null;
    await chrome.storage.session.set({ recording: null, steps: [] });
    return { recording: false, steps: [...(stored.steps || []), ...last] };
  },
};

// While recording, a page the tab moves to keeps recording; what the last page noted is kept.
chrome.tabs.onUpdated.addListener(async (tabId, change) => {
  const stored = await chrome.storage.session.get(["recording", "steps"]);
  if (!stored.recording || stored.recording !== tabId) return;
  if (change.status === "loading") {
    try {
      const noted = await inPage(tabId, () => window.__vesper.record(false), []);
      if (noted && noted.length) {
        await chrome.storage.session.set({ steps: [...(stored.steps || []), ...noted] });
      }
    } catch (error) { /* the old page is already gone */ }
  }
  if (change.status === "complete") {
    try { await inPage(tabId, () => window.__vesper.record(true), []); }
    catch (error) { /* a page extensions may not read: nothing to record there */ }
  }
});

async function onCommand(message) {
  const { id, command, args } = message || {};
  if (!id || !COMMANDS[command]) return;
  try {
    const result = await COMMANDS[command](args || {});
    port && port.postMessage({ id, ok: true, result });
  } catch (error) {
    port && port.postMessage({ id, ok: false, error: String(error && error.message || error) });
  }
}

chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();
