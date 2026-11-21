// vesper's shield (2026-11-21; documents/browser-extension.md). Registered in every page only
// while the owner has typed `vesper browser shield on`. Two checks, both on this machine:
//   1. a page asking for a password tells the background, which checks the address against the
//      sites vesper knows (rules.js lookalike) and, for a look-alike, shows a warning here;
//   2. a form about to be sent is read once, at that moment: a card, Aadhaar, PAN or key going to
//      a site the shield does not know, or a planted canary going anywhere, is held until the
//      owner says Send anyway or Cancel. Only the kind of value is ever checked or reported:
//      no value is kept, sent or written down. A password field is never read.
(() => {
  if (window.__vesperShield) return;
  window.__vesperShield = true;
  const rules = globalThis.vesperRules;
  if (!rules) return;
  let warnedLogin = false;
  let passing = null; // a form the owner said to send anyway: let its next submit through

  function bar(kind, words, buttons) {
    const id = "vesper-shield-" + kind;
    const old = document.getElementById(id);
    if (old) old.remove();
    const box = document.createElement("div");
    box.id = id;
    box.setAttribute("role", "alert");
    box.style.cssText = "position:fixed;left:50%;top:16px;transform:translateX(-50%);"
      + "z-index:2147483647;max-width:560px;width:calc(100% - 32px);padding:12px 16px;"
      + "border-radius:10px;background:#2a1020;color:#ffe9ee;border:2px solid #ff7a7a;"
      + "font:14px/1.45 system-ui,sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.45)";
    const head = document.createElement("div");
    head.style.cssText = "font-weight:700;margin-bottom:4px";
    head.textContent = "vesper's shield";
    const body = document.createElement("div");
    body.textContent = words;
    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:8px;justify-content:flex-end;margin-top:10px";
    for (const [label, action, strong] of buttons) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      b.style.cssText = "border:0;border-radius:6px;padding:5px 12px;cursor:pointer;"
        + `font:600 13px system-ui,sans-serif;${strong ? "background:#ff7a7a;color:#2a1020"
          : "background:#4a2a3a;color:#ffe9ee"}`;
      b.addEventListener("click", () => { box.remove(); action(); });
      row.appendChild(b);
    }
    box.append(head, body, row);
    document.documentElement.appendChild(box);
  }

  // ------------------------------------------------------------- 1. sign-in pages
  function passwordShown() {
    return Array.from(document.querySelectorAll("input[type=password]"))
      .some((el) => el.offsetParent !== null || el.getClientRects().length > 0);
  }

  async function checkLogin() {
    if (warnedLogin || !passwordShown()) return;
    warnedLogin = true;
    const reply = await chrome.runtime.sendMessage({ type: "login" }).catch(() => null);
    if (reply && reply.warn) {
      bar("login", `This page asks for a password, but ${reply.warn}. If you did not mean to `
        + "be here, close it and go to the site yourself.", [["I understand", () => {}, true]]);
    }
  }

  checkLogin();
  const watcher = new MutationObserver(() => checkLogin());
  watcher.observe(document.documentElement, { childList: true, subtree: true });
  setTimeout(() => watcher.disconnect(), 15000);

  // ------------------------------------------------------------- 2. forms about to be sent
  async function sha256(text) {
    const bytes = new TextEncoder().encode(text);
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  async function findings(form) {
    const stored = await chrome.storage.local.get(["settings", "sites", "trusted_forms"]);
    const settings = stored.settings || {};
    const kinds = new Set();
    let canary = false;
    const canaries = new Set(settings.canaries || []);
    for (const el of Array.from(form.elements || [])) {
      const type = (el.type || "").toLowerCase();
      if (type === "password" || type === "hidden" || type === "file" || !("value" in el)) continue;
      const value = String(el.value || "");
      if (value.length < 6 || value.length > 5000) continue;
      rules.kindsIn(value).forEach((k) => kinds.add(k));
      if (canaries.size) {
        for (const form of rules.forms(value)) {
          if (canaries.has(await sha256(form))) { canary = true; break; }
        }
      }
    }
    const domain = rules.registrable(location.hostname);
    const known = (stored.sites || []).some((s) => s.domains.includes(domain))
      || (stored.trusted_forms || []).includes(domain);
    return { kinds: [...kinds].sort(), canary, domain, known };
  }

  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (passing === form) { passing = null; return; }
    event.preventDefault();
    event.stopImmediatePropagation();
    const found = await findings(form);
    const worry = found.canary || (found.kinds.length && !found.known);
    if (!worry) { passing = form; form.requestSubmit(event.submitter || undefined); return; }
    chrome.runtime.sendMessage({ type: "warned", why: "form", kinds: found.kinds,
      canary: found.canary }).catch(() => {});
    const what = [...found.kinds.map((k) => ({ card: "a card number", aadhaar: "an Aadhaar number",
      pan: "a PAN", key: "a key or token" }[k])), ...(found.canary ? ["one of vesper's planted decoy values (a canary)"] : [])];
    const words = `This form is about to send ${what.join(" and ")} to ${found.domain}`
      + (found.canary ? ". A canary is never real: something is filling forms with it."
        : ", a site vesper does not know.");
    bar("form", words, [
      ["Cancel", () => {}, false],
      ["Send anyway", async () => {
        if (!found.canary) {
          const stored = await chrome.storage.local.get("trusted_forms");
          const trusted = new Set(stored.trusted_forms || []);
          trusted.add(found.domain);
          await chrome.storage.local.set({ trusted_forms: [...trusted].slice(-500) });
        }
        passing = form;
        form.requestSubmit(event.submitter || undefined);
      }, true],
    ]);
  }, true);
})();
