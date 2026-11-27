// vesper's popup (2026-11-21; documents/browser-extension.md). What the toolbar button shows:
// whether vesper is ready, a box to ask about this page, the page's own shortcuts, Watch me, the
// shield's and memory's state with the command that changes each, and what vesper did on this tab.
// Every request goes to vesper's page in the side panel, through the same gate as anywhere else.
(async () => {
  const $ = (id) => document.getElementById(id);
  const send = (message) => chrome.runtime.sendMessage(message).catch(() => null);
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

  // Open vesper beside the page with a request for it. sidePanel.open must be called inside the
  // click itself, so it comes first; what to do is left for the panel to take.
  function openWith(request) {
    if (!tab) return;
    chrome.sidePanel.open({ windowId: tab.windowId }).catch(() => {});
    const save = request ? chrome.storage.session.set({ pending: { ...request, at: Date.now() } })
      : Promise.resolve();
    save.then(() => {
      if (request) chrome.runtime.sendMessage({ type: "pending" }).catch(() => {});
      window.close();
    });
  }

  for (const button of document.querySelectorAll(".copy")) {
    button.addEventListener("click", async () => {
      const text = button.dataset.copy || $(button.dataset.for).textContent;
      await navigator.clipboard.writeText(text);
      button.textContent = "copied";
      setTimeout(() => { button.textContent = "copy"; }, 1500);
    });
  }

  // ------------------------------------------------------------- ready or not
  async function showStatus() {
    $("state").textContent = "checking…";
    const reply = await send({ type: "status" });
    const ready = Boolean(reply && reply.ok);
    $("orb").src = ready ? "icons/on-48.png" : "icons/off-48.png";
    $("state").textContent = ready ? "ready on this computer" : "not ready";
    $("state").classList.toggle("on", ready);
    $("not-running").hidden = ready;
    if (!ready) $("not-running-why").textContent = (reply && reply.error) || "vesper ui is not running.";
    for (const el of [$("ask").querySelector("button[type=submit]"), $("open-panel")]) el.disabled = !ready;
    return reply && reply.ok ? reply.result : null;
  }
  $("retry").addEventListener("click", showStatus);
  const status = await showStatus();

  // ------------------------------------------------------------- asking
  $("ask").addEventListener("submit", (event) => {
    event.preventDefault();
    const words = $("words").value.trim();
    if (!words) return;
    openWith({ words, context: $("attach").checked ? "page" : null, send: true });
  });
  $("open-panel").addEventListener("click", () => openWith(null));
  $("words").focus();

  const shortcuts = tab ? vesperRules.shortcuts(tab.url) : [];
  if (shortcuts.length) {
    $("shortcuts").hidden = false;
    const kind = vesperRules.pageKind(tab.url).kind;
    $("shortcuts-title").textContent = { arxiv: "For this paper", "hf-model": "For this model",
      "hf-dataset": "For this dataset", github: "For this repository",
      "github-pr": "For this pull request", "github-issue": "For this issue", kaggle: "Kaggle" }[kind]
      || "For this page";
    for (const item of shortcuts) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip";
      chip.textContent = item.label;
      chip.title = item.words;
      chip.disabled = !status;
      chip.addEventListener("click", () => openWith({ words: item.words, send: item.send }));
      $("shortcut-list").appendChild(chip);
    }
  }

  // ------------------------------------------------------------- the shield on this tab
  if (tab) {
    const warned = (await chrome.storage.session.get(`warn:${tab.id}`))[`warn:${tab.id}`];
    if (warned) {
      $("warning").hidden = false;
      $("warning-text").textContent = warned;
    }
  }

  // ------------------------------------------------------------- Watch me
  const state = (await send({ type: "state" })) || {};
  let recording = Boolean(state.recording);
  const showRecording = () => {
    $("record").textContent = recording ? "Stop and keep" : "Start";
    $("routine-name").disabled = recording;
  };
  showRecording();
  $("record").addEventListener("click", async () => {
    $("record").disabled = true;
    if (!recording) {
      const reply = await send({ type: "record", on: true, name: $("routine-name").value.trim() });
      recording = Boolean(reply && reply.recording);
      $("record-said").textContent = recording ? "Watching this tab: do the steps, then Stop and keep."
        : `Could not start: ${(reply && reply.error) || "this page cannot be watched"}`;
    } else {
      const reply = await send({ type: "record", on: false });
      recording = false;
      $("record-said").textContent = reply && reply.kept
        ? `Kept as routine ${reply.kept.id} (${reply.kept.steps} steps), waiting for your approval: vesper routines approve ${reply.kept.id}`
        : `Nothing kept: ${(reply && reply.why) || "no step was noted"}`;
    }
    $("record").disabled = false;
    showRecording();
  });

  // ------------------------------------------------------------- the switches, as commands
  const settings = (status && status.settings) || state.settings || {};
  $("shield-state").textContent = settings.shield ? "on" : "off";
  $("shield-cmd").textContent = `vesper browser shield ${settings.shield ? "off" : "on"}`;
  const sites = (settings.memory_sites || []).length;
  $("memory-state").textContent = settings.memory ? `on, ${sites} site${sites === 1 ? "" : "s"} allowed` : "off";
  const site = tab ? vesperRules.siteOf(tab.url) : "";
  $("memory-cmd").textContent = !settings.memory ? "vesper browser memory on"
    : (site && !(settings.memory_sites || []).includes(site) ? `vesper browser memory allow ${site}`
      : "vesper browser memory off");
  const downloads = await chrome.permissions.contains({ permissions: ["downloads"] });
  $("downloads-state").textContent = downloads ? "allowed" : "not allowed";
  $("downloads").hidden = downloads;
  $("downloads").addEventListener("click", () => {
    chrome.permissions.request({ permissions: ["downloads"] }, (granted) => {
      $("downloads-state").textContent = granted ? "allowed" : "not allowed";
      $("downloads").hidden = granted;
    });
  });

  // ------------------------------------------------------------- what vesper did here
  if (tab) {
    const entries = (await send({ type: "log", tab: tab.id })) || [];
    if (entries.length) {
      $("log").textContent = "";
      for (const entry of entries) {
        const li = document.createElement("li");
        const when = new Date(entry.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        li.textContent = `${when} ${entry.what}`;
        if (entry.trace) {
          const link = document.createElement("a");
          link.textContent = "receipt";
          link.addEventListener("click", () => openWith({ words: `:receipt ${entry.trace}`, send: true }));
          li.appendChild(link);
        }
        $("log").appendChild(li);
      }
    }
  }
})();
