// vesper's browser bridge (2026-10-24, stage 2 of the task runner; at its fullest 2026-11-21,
// documents/browser-extension.md). One connection to vesper's native host (com.vesper.bridge,
// registered by `vesper browser setup` for this extension's id only).
//
// vesper asks, this answers: the tabs, a page's structure (content.js) or text (page.js), one
// action on one element, a navigation, the tab tools, the downloads seen, the banner while it
// acts. And the extension asks vesper (an *event*, answered by `vesper ui`'s inbox): the popup's
// status, the side panel's address, a routine watched, a page kept by browsing memory, a capture
// for the inbox, a warning the shield showed. Nothing is sent anywhere but to vesper on this
// machine; nothing is fetched. What is kept: the switches vesper told it, the shield's list of
// sites, the sites the owner sent a form to anyway, and for each tab what vesper did there (for
// the popup, this browser session only).
importScripts("rules.js", "sites.js");

const HOST = "com.vesper.bridge";
const RESTRICTED = /^(chrome|edge|comet|brave|about|devtools|chrome-extension|view-source):/;
// https pages the browsers let no extension script either: their extension galleries (2026-10-25,
// the owner's task stopped on the Chrome Web Store: "The extensions gallery cannot be scripted.").
const GALLERIES = /^https:\/\/(chromewebstore\.google\.com|chrome\.google\.com\/webstore|microsoftedge\.microsoft\.com\/addons)(\/|$)/;
const LOG_KEEP = 20;
let port = null;
let retry = 1000;
let recordingTab = null;
const waiting = new Map(); // event id -> {resolve, timer}

// ------------------------------------------------------------- the connection
function connect() {
  if (port) return; // one connection: startup, install and load may all ask
  try {
    port = chrome.runtime.connectNative(HOST);
  } catch (error) {
    schedule();
    return;
  }
  port.onMessage.addListener(onMessage);
  port.onDisconnect.addListener(() => {
    port = null;
    for (const [, pending] of waiting) {
      clearTimeout(pending.timer);
      pending.resolve({ ok: false, error: "the bridge to vesper closed" });
    }
    waiting.clear();
    showState(false, "the bridge to vesper closed");
    schedule();
  });
  port.postMessage({ hello: { browser: browserName(), version: chrome.runtime.getManifest().version } });
  retry = 1000;
  setTimeout(refreshState, 1500); // the host lists itself first; then vesper ui can be asked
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

function onMessage(message) {
  if (message && message.reply_to) {
    const pending = waiting.get(message.reply_to);
    if (pending) {
      clearTimeout(pending.timer);
      waiting.delete(message.reply_to);
      pending.resolve(message);
    }
    return;
  }
  onCommand(message);
}

// Ask vesper (an event): resolves to {ok, result} or {ok: false, error}; never throws.
function ask(event, args = {}, timeoutMs = 15000) {
  return new Promise((resolve) => {
    if (!port) {
      resolve({ ok: false, error: "the bridge to vesper is not connected: run `vesper browser setup`" });
      return;
    }
    const eid = crypto.randomUUID();
    const timer = setTimeout(() => {
      waiting.delete(eid);
      resolve({ ok: false, error: "vesper did not answer in time" });
    }, timeoutMs);
    waiting.set(eid, { resolve, timer });
    try {
      port.postMessage({ event, eid, args });
    } catch (error) {
      clearTimeout(timer);
      waiting.delete(eid);
      resolve({ ok: false, error: String(error && error.message || error) });
    }
  });
}

// The icon: vesper's orb when vesper ui answers, grey when it does not.
function iconSet(on) {
  const kind = on ? "on" : "off";
  return { 16: `icons/${kind}-16.png`, 32: `icons/${kind}-32.png`, 48: `icons/${kind}-48.png`,
    128: `icons/${kind}-128.png` };
}

async function showState(on, why) {
  await chrome.action.setIcon({ path: iconSet(on) }).catch(() => {});
  await chrome.action.setTitle({ title: on ? "vesper: ready (Alt+Shift+V opens it beside the page)"
    : `vesper: ${why || "not connected"}` }).catch(() => {});
  await chrome.storage.session.set({ ui: on, why: on ? "" : (why || "not connected") });
}

async function refreshState() {
  const reply = await ask("status", {}, 5000);
  await showState(Boolean(reply.ok), reply.ok ? "" : reply.error);
  return reply;
}

// ------------------------------------------------------------- tabs and pages
async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) throw new Error("no tab is open");
  return tab;
}

function readable(url) {
  return Boolean(url) && !RESTRICTED.test(url) && !GALLERIES.test(url);
}

async function inPage(tabId, func, args, file = "content.js") {
  const tab = await chrome.tabs.get(tabId);
  if (!readable(tab.url)) throw new Error("the browser does not let extensions read this kind of page");
  await chrome.scripting.executeScript({ target: { tabId }, files: [file] });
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
    chrome.tabs.get(tabId).then((tab) => { if (tab.status === "complete") finish(); }).catch(finish);
  });
}

async function tabDescription(tabId) {
  const tab = await chrome.tabs.get(tabId);
  return { tab: tab.id, url: tab.url || "", title: tab.title || "" };
}

// What vesper did on a tab, for the popup: this browser session only, the newest first.
async function logAction(tabId, what, trace) {
  if (!tabId) return;
  const key = `log:${tabId}`;
  const stored = await chrome.storage.session.get(key);
  const entries = [{ at: Date.now(), what: String(what).slice(0, 160), trace: String(trace || "") },
    ...(stored[key] || [])].slice(0, LOG_KEEP);
  await chrome.storage.session.set({ [key]: entries });
}

async function stopped(tabId) {
  const stored = await chrome.storage.session.get("stopped");
  return (stored.stopped || []).includes(tabId);
}

async function setStopped(tabId, on) {
  const stored = await chrome.storage.session.get("stopped");
  const tabs = new Set(stored.stopped || []);
  if (on) tabs.add(tabId); else tabs.delete(tabId);
  await chrome.storage.session.set({ stopped: [...tabs] });
}

async function badge(tabId, text, colour) {
  if (!tabId) return;
  await chrome.action.setBadgeText({ tabId, text }).catch(() => {});
  if (text) await chrome.action.setBadgeBackgroundColor({ tabId, color: colour }).catch(() => {});
}

const STOPPED = "you stopped vesper on this page: it takes no more steps here";

// ------------------------------------------------------------- what vesper asks
const COMMANDS = {
  async tabs() {
    const tabs = await chrome.tabs.query({});
    // "last": when the tab was last in front (Chrome 121+), so vesper acts on the page the
    // person was on, never on vesper's own page they are typing into.
    return tabs.map((t) => ({ tab: t.id, title: t.title || "", url: t.url || "", active: t.active,
      window: t.windowId, last: t.lastAccessed || 0, pinned: t.pinned, group: t.groupId,
      index: t.index, incognito: t.incognito }));
  },
  async active() {
    return tabDescription((await activeTab()).id);
  },
  async snapshot({ tab, limit }) {
    const tabId = tab || (await activeTab()).id;
    const page = await inPage(tabId, (n) => window.__vesper.snapshot(n), [limit || 300]);
    return { tab: tabId, ...page };
  },
  async text({ tab, limit }) {
    const tabId = tab || (await activeTab()).id;
    const page = await inPage(tabId, (n) => window.__vesperPage.text(n), [limit || 40000], "page.js");
    return { tab: tabId, ...page };
  },
  async act({ tab, command, trace }) {
    const tabId = tab || (await activeTab()).id;
    if (await stopped(tabId)) throw new Error(STOPPED);
    await badge(tabId, "●", "#ffb27a");
    const before = await tabDescription(tabId);
    const done = await inPage(tabId, (c) => window.__vesper.act(c), [command]);
    await waitLoaded(tabId, 6000);
    const after = await tabDescription(tabId);
    const element = (done && (done.name || done.role)) || (command && command.kind) || "a step";
    await logAction(tabId, `${(command && command.kind) || "acted"}: ${element}`, trace);
    return { ...(done || {}), before, after };
  },
  async open({ url, new_tab, tab, trace }) {
    if (!/^https?:\/\//i.test(url || "")) throw new Error("only an http(s) address is opened");
    if (new_tab) {
      const beside = tab ? await chrome.tabs.get(tab) : null;
      const made = await chrome.tabs.create({ url, active: true,
        ...(beside ? { windowId: beside.windowId, index: beside.index + 1 } : {}) });
      await waitLoaded(made.id, 10000);
      await logAction(made.id, `opened ${url}`, trace);
      return tabDescription(made.id);
    }
    const target = tab || (await activeTab()).id;
    if (await stopped(target)) throw new Error(STOPPED);
    await chrome.tabs.update(target, { url, active: true });
    await waitLoaded(target, 10000);
    await logAction(target, `opened ${url}`, trace);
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
  // The tab tools (browser.tabs_tidy, browser.tabs_open): each change was shown at vesper's
  // gate and written in its undo journal before it is made here.
  async close({ tabs }) {
    const ids = (tabs || []).map(Number).filter(Number.isInteger);
    const found = [];
    for (const id of ids) {
      try {
        const t = await chrome.tabs.get(id);
        found.push({ tab: t.id, url: t.url || "", title: t.title || "", window: t.windowId,
          index: t.index, pinned: t.pinned });
      } catch (error) { /* already closed */ }
    }
    if (found.length) await chrome.tabs.remove(found.map((t) => t.tab));
    return { closed: found };
  },
  async group({ tabs, title, color }) {
    const ids = (tabs || []).map(Number).filter(Number.isInteger);
    if (!ids.length) throw new Error("no tabs to group");
    const group = await chrome.tabs.group({ tabIds: ids });
    await chrome.tabGroups.update(group, { title: String(title || "").slice(0, 40),
      color: color || "blue" });
    return { group, tabs: ids };
  },
  async ungroup({ tabs }) {
    const ids = (tabs || []).map(Number).filter(Number.isInteger);
    const present = [];
    for (const id of ids) {
      try { await chrome.tabs.get(id); present.push(id); } catch (error) { /* gone */ }
    }
    if (present.length) await chrome.tabs.ungroup(present);
    return { ungrouped: present };
  },
  async downloads({ since }) {
    if (!chrome.downloads) {
      throw new Error("downloads are not allowed yet: allow them in vesper's popup (Downloads: Allow)");
    }
    const after = new Date((Number(since) || Date.now() / 1000 - 3600) * 1000).toISOString();
    const found = await chrome.downloads.search({ startedAfter: after, orderBy: ["-startTime"], limit: 20 });
    return found.map((d) => ({ id: d.id, path: d.filename, url: d.finalUrl || d.url, state: d.state,
      mime: d.mime, bytes: d.totalBytes, started: d.startTime }));
  },
  async banner({ tab, on, words }) {
    const tabId = tab || (await activeTab()).id;
    // A task begins or ends: a Stop is spent with the task it stopped (a later one-step request
    // on this tab is never refused for it).
    await setStopped(tabId, false);
    await badge(tabId, on ? "●" : "", "#ffb27a");
    try {
      return await inPage(tabId, (o, w) => window.__vesperPage.banner(o, w), [Boolean(on), words || ""],
        "page.js");
    } catch (error) {
      return { shown: false, why: String(error && error.message || error) };
    }
  },
  async stopped({ tab }) {
    return { stopped: await stopped(tab) };
  },
  async settings(told) {
    await chrome.storage.local.set({ settings: told || {} });
    await apply(told || {});
    return { applied: true };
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

async function onCommand(message) {
  const { id, command, args } = message || {};
  if (!id || !Object.prototype.hasOwnProperty.call(COMMANDS, command)) return;
  try {
    const result = await COMMANDS[command](args || {});
    port && port.postMessage({ id, ok: true, result });
  } catch (error) {
    port && port.postMessage({ id, ok: false, error: String(error && error.message || error) });
  }
}

// ------------------------------------------------------------- the switches vesper told
async function apply(settings) {
  await chrome.storage.local.set({ sites: globalThis.vesperSites || [] });
  const registered = await chrome.scripting.getRegisteredContentScripts().catch(() => []);
  const have = new Set(registered.map((s) => s.id));
  const drop = ["vesper-shield", "vesper-memory"].filter((id) => have.has(id));
  if (drop.length) await chrome.scripting.unregisterContentScripts({ ids: drop }).catch(() => {});
  const scripts = [];
  if (settings.shield) {
    scripts.push({ id: "vesper-shield", matches: ["http://*/*", "https://*/*"],
      js: ["rules.js", "shield.js"], runAt: "document_idle", allFrames: false });
  }
  const memory = vesperRules.memoryMatches(settings);
  if (settings.memory && memory.length) {
    scripts.push({ id: "vesper-memory", matches: memory, js: ["page.js", "memory.js"],
      runAt: "document_idle", allFrames: false });
  }
  if (scripts.length) await chrome.scripting.registerContentScripts(scripts).catch(() => {});
}

// ------------------------------------------------------------- the menu and the shortcut
const MENU = [
  { id: "ask-selection", title: "Ask vesper about the selection", contexts: ["selection"] },
  { id: "explain", title: "Explain this", contexts: ["selection"] },
  { id: "lookup", title: "Look it up in trusted sources", contexts: ["selection"] },
  { id: "ask-page", title: "Ask vesper about this page", contexts: ["page"] },
  { id: "summarize", title: "Summarize this page (on this computer)", contexts: ["page"] },
  { id: "watch", title: "Watch this page for changes", contexts: ["page"] },
  { id: "task", title: "Add \"read this\" to my tasks", contexts: ["page", "link"] },
  { id: "inbox", title: "Send to my vesper inbox", contexts: ["page", "link", "selection"] },
  { id: "table", title: "Export this table as CSV", contexts: ["page", "selection"] },
];

function makeMenu() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "vesper", title: "vesper", contexts: ["page", "selection", "link"] });
    for (const item of MENU) chrome.contextMenus.create({ ...item, parentId: "vesper" });
  });
}

// What the side panel is to do when it opens (or now, if it is open): words for vesper, maybe
// sent at once, maybe with the page or the selection attached as material.
async function pending(request) {
  await chrome.storage.session.set({ pending: { ...request, at: Date.now() } });
  chrome.runtime.sendMessage({ type: "pending" }).catch(() => {});
}

// The words a menu item asks vesper in (pure: the tests read them in the harness).
function menuRequest(id, info, tab) {
  const selection = String(info.selectionText || "").trim();
  if (id === "ask-selection") return { context: "selection", text: selection, send: false };
  if (id === "explain") return { words: "explain this", context: "selection", text: selection, send: true };
  if (id === "lookup") return { words: `look up ${selection.slice(0, 300)} in trusted sources`, send: true };
  if (id === "ask-page") return { context: "page", send: false };
  if (id === "summarize") return { words: "summarize the page open in my browser", send: true };
  if (id === "watch") return { words: `watch ${tab.url} for changes`, send: true };
  if (id === "task") {
    const what = info.linkUrl || `"${String(tab.title || "").slice(0, 120)}" ${tab.url}`;
    return { words: `add a task: read ${what}`, send: true };
  }
  return null;
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (!tab) return;
  const id = String(info.menuItemId);
  if (id === "inbox") { toInbox(tab, info); return; }
  if (id === "table") { exportTable(tab); return; }
  const request = menuRequest(id, info, tab);
  if (!request) return;
  // The side panel must be opened inside the click itself, before anything is awaited.
  chrome.sidePanel.open({ windowId: tab.windowId }).catch(() => {});
  pending(request);
});

async function toInbox(tab, info) {
  const reply = await ask("capture", { title: String(tab.title || "").slice(0, 300),
    url: info.linkUrl || tab.url || "", text: String(info.selectionText || "").slice(0, 20000) });
  await badge(tab.id, reply.ok ? "✓" : "!", reply.ok ? "#5fd3a2" : "#ff7a7a");
  setTimeout(() => badge(tab.id, "", ""), 3000);
}

function exportTable(tab) {
  // Asked inside the click: the browser shows its own question the first time.
  chrome.permissions.request({ permissions: ["downloads"] }, async (granted) => {
    if (!granted) return;
    try {
      const found = await inPage(tab.id, () => window.__vesperPage.table(), [], "page.js");
      if (!found) { await badge(tab.id, "!", "#ff7a7a"); return; }
      const name = found.name.replace(/[^\w\- ]+/g, "").trim().slice(0, 50) || "table";
      const url = "data:text/csv;charset=utf-8," + encodeURIComponent("﻿" + found.csv);
      await chrome.downloads.download({ url, filename: `${name}.csv`, saveAs: true });
    } catch (error) {
      await badge(tab.id, "!", "#ff7a7a");
    }
  });
}

chrome.commands.onCommand.addListener((command, tab) => {
  if (command === "open-panel" && tab) chrome.sidePanel.open({ windowId: tab.windowId }).catch(() => {});
});

// ------------------------------------------------------------- messages from the extension's parts
// From a page (content scripts: the shield, browsing memory, the banner's Stop) only these four;
// from the extension's own pages (the popup, the side panel) only those. Nothing else is heard.
const FROM_PAGES = new Set(["login", "warned", "read", "stop"]);
const FROM_OWN = new Set(["status", "panel", "record", "log", "pending-take", "state", "context"]);

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (!message || sender.id !== chrome.runtime.id) return false;
  const fromPage = Boolean(sender.tab);
  const kind = message.type;
  if (fromPage ? !FROM_PAGES.has(kind) : !FROM_OWN.has(kind)) return false;
  handle(kind, message, sender).then(reply, (error) => reply({ ok: false,
    error: String(error && error.message || error) }));
  return true; // answered later
});

async function handle(kind, message, sender) {
  const tab = sender.tab;
  if (kind === "login") {
    const { sites = [], settings = {} } = await chrome.storage.local.get(["sites", "settings"]);
    if (!settings.shield || tab.incognito) return {};
    const found = vesperRules.lookalike(tab.url, sites);
    if (!found) return {};
    await badge(tab.id, "!", "#ff4d4d");
    await chrome.storage.session.set({ [`warn:${tab.id}`]: `this page asks for a password, but ${found.why}` });
    ask("warned", { why: "lookalike", brand: found.brand }, 5000);
    return { warn: found.why };
  }
  if (kind === "warned") {
    await badge(tab.id, "!", "#ff4d4d");
    await chrome.storage.session.set({ [`warn:${tab.id}`]: message.canary
      ? "a form here was about to send one of vesper's planted decoy values"
      : `a form here was about to send ${(message.kinds || []).join(", ")} to a site vesper does not know` });
    ask("warned", { why: "form", kinds: (message.kinds || []).slice(0, 4).map(String),
      canary: Boolean(message.canary), site: vesperRules.registrable(new URL(tab.url).hostname) }, 5000);
    return {};
  }
  if (kind === "read") {
    const { settings = {} } = await chrome.storage.local.get("settings");
    if (tab.incognito || !vesperRules.memoryAllows(tab.url, settings)) return { kept: false };
    const reply = await ask("read", { url: tab.url, title: String(message.title || "").slice(0, 300),
      text: String(message.text || "").slice(0, 20000) }, 15000);
    return { kept: Boolean(reply.ok && reply.result && reply.result.kept) };
  }
  if (kind === "stop") {
    await setStopped(tab.id, true);
    await badge(tab.id, "", "");
    await logAction(tab.id, "you pressed Stop: no more steps here", "");
    return { stopped: true };
  }
  // The extension's own pages.
  if (kind === "status") return refreshState();
  if (kind === "panel") return ask("panel", {}, 8000);
  if (kind === "state") {
    const stored = await chrome.storage.session.get(["ui", "why", "recording"]);
    const { settings = {} } = await chrome.storage.local.get("settings");
    return { ...stored, settings, connected: Boolean(port) };
  }
  if (kind === "log") {
    const key = `log:${Number(message.tab)}`;
    return (await chrome.storage.session.get(key))[key] || [];
  }
  if (kind === "pending-take") {
    const { pending: found } = await chrome.storage.session.get("pending");
    await chrome.storage.session.remove("pending");
    return found && Date.now() - found.at < 60000 ? found : null;
  }
  if (kind === "context") {
    // The side panel's request: the page in front, or its selection, as material for vesper.
    const target = await activeTab();
    if (!readable(target.url)) return { error: "the browser does not let extensions read this kind of page" };
    const selection = message.what === "selection";
    const found = await inPage(target.id, selection ? () => window.__vesperPage.selection()
      : (n) => window.__vesperPage.text(n), selection ? [] : [40000], "page.js");
    return { kind: selection ? "selection" : "page", ...(found || {}) };
  }
  if (kind === "record") {
    if (message.on) {
      await COMMANDS.record({ on: true });
      await chrome.storage.session.set({ recording_name: String(message.name || "watched routine").slice(0, 80) });
      return { recording: true };
    }
    const noted = await COMMANDS.record({ on: false });
    const { recording_name: name } = await chrome.storage.session.get("recording_name");
    if (!noted.steps.length) return { recording: false, kept: null, why: "nothing was noted" };
    const reply = await ask("routine", { name: name || "watched routine", steps: noted.steps }, 10000);
    return { recording: false, kept: reply.ok ? reply.result : null, why: reply.ok ? "" : reply.error };
  }
  return {};
}

// ------------------------------------------------------------- recording across pages
// While recording, a page the tab moves to keeps recording; what the last page noted is kept.
chrome.tabs.onUpdated.addListener(async (tabId, change) => {
  if (change.status === "loading" && change.url) {
    // A new page: the shield's word about the last one no longer stands.
    const key = `warn:${tabId}`;
    if ((await chrome.storage.session.get(key))[key]) {
      await chrome.storage.session.remove(key);
      await badge(tabId, "", "");
    }
  }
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

chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.session.remove([`log:${tabId}`, `warn:${tabId}`]);
  setStopped(tabId, false);
});

// Each minute the icon is brought up to date (vesper ui may have started or stopped).
chrome.alarms.onAlarm.addListener((alarm) => { if (alarm.name === "state") refreshState(); });

function start() {
  makeMenu();
  chrome.alarms.create("state", { periodInMinutes: 1 });
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false }).catch(() => {});
  chrome.storage.local.get("settings").then(({ settings }) => apply(settings || {})).catch(() => {});
  connect();
}

chrome.runtime.onStartup.addListener(start);
chrome.runtime.onInstalled.addListener(start);
connect();
