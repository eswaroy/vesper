// vesper's page script (2026-10-24, stage 2 of the task runner; documents/task-runner.md).
// Injected into a tab only when vesper asks, by background.js. It reads the page's structure
// (links, buttons, fields, headings: their role and name, never a password's value) and acts on
// one element by the number it gave it. No network request, no storage, nothing kept.
(() => {
  if (window.__vesper && window.__vesper.version === 4) return;

  const INTERACTIVE = [
    "a[href]", "button", "input:not([type=hidden])", "textarea", "select", "summary",
    "[role=button]", "[role=link]", "[role=tab]", "[role=menuitem]", "[role=checkbox]",
    "[role=radio]", "[role=option]", "[role=switch]", "[role=textbox]", "[role=searchbox]",
    "[role=combobox]", "[contenteditable=true]", "[contenteditable='']",
  ].join(",");
  const CONTEXT = "h1,h2,h3,[role=heading],label,[role=alert],[role=dialog]";
  const NOT_TEXT = ["checkbox", "radio", "button", "submit", "reset", "image", "file", "range",
    "color"];
  // A newer script taking over from an older one on the same page goes on from the numbers
  // already given, so no element is ever given a number another one holds.
  let counter = Array.from(document.querySelectorAll("[data-vesper-id]"))
    .reduce((top, el) => Math.max(top, Number(el.dataset.vesperId) || 0), 0);

  const clip = (text, limit) => {
    const flat = (text || "").replace(/\s+/g, " ").trim();
    return flat.length > limit ? flat.slice(0, limit - 1) + "…" : flat;
  };

  const roleOf = (el) => {
    const role = el.getAttribute("role");
    if (role) return role;
    const tag = el.tagName.toLowerCase();
    if (tag === "a") return "link";
    if (tag === "button" || tag === "summary") return "button";
    if (tag === "select") return "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "input") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (["button", "submit", "reset", "image"].includes(type)) return "button";
      if (type === "checkbox") return "checkbox";
      if (type === "radio") return "radio";
      if (type === "search") return "searchbox";
      return "textbox";
    }
    if (/^h[1-6]$/.test(tag)) return "heading";
    if (tag === "label") return "label";
    if (el.isContentEditable) return "textbox";
    return tag;
  };

  // A label's own words, without the fields inside it (a wrapping label holds its input).
  const ownText = (node) => {
    const copy = node.cloneNode(true);
    copy.querySelectorAll("select,option,input,textarea,button,script,style")
      .forEach((n) => n.remove());
    return copy.textContent || "";
  };

  // Fields vesper never types into: a password, a one-time code, a card's number, code or date.
  const secretKind = (el) => {
    if (!el || !el.getAttribute) return null;
    if ((el.type || "").toLowerCase() === "password") return "password";
    const auto = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (/(^|\s)(current-password|new-password)(\s|$)/.test(auto)) return "password";
    if (/(^|\s)one-time-code(\s|$)/.test(auto)) return "one-time code";
    if (/(^|\s)cc-(number|csc|exp|exp-month|exp-year)(\s|$)/.test(auto)) return "card";
    return null;
  };

  const nameOf = (el) => {
    const label = el.getAttribute("aria-label");
    if (label && label.trim()) return clip(label, 120);
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const text = by.split(/\s+/).map((id) => document.getElementById(id))
        .filter(Boolean).map((node) => node.innerText || node.textContent).join(" ");
      if (text.trim()) return clip(text, 120);
    }
    if (el.labels && el.labels.length) { // label[for] and a label wrapped around the field
      const text = Array.from(el.labels).map(ownText).join(" ");
      if (text.trim()) return clip(text, 120);
    }
    const tag = el.tagName.toLowerCase();
    if (tag === "select") { // never its options' words: those are the choices, not the name
      return clip(el.getAttribute("title") || el.getAttribute("name") || "", 120);
    }
    if (tag === "input" || tag === "textarea") {
      const type = (el.getAttribute("type") || "").toLowerCase();
      if (["button", "submit", "reset"].includes(type) && el.value) return clip(el.value, 120);
      return clip(el.getAttribute("placeholder") || el.getAttribute("title") ||
        el.getAttribute("name") || "", 120);
    }
    const img = el.querySelector && el.querySelector("img[alt]");
    const text = el.innerText || el.textContent || "";
    return clip(text.trim() ? text : (el.getAttribute("title") || (img && img.alt) || ""), 120);
  };

  const visible = (el) => {
    const box = el.getBoundingClientRect();
    if (box.width <= 0 || box.height <= 0) return false;
    const style = window.getComputedStyle(el);
    return style.visibility !== "hidden" && style.display !== "none" && style.opacity !== "0";
  };

  const inView = (el) => {
    const box = el.getBoundingClientRect();
    return box.bottom > 0 && box.top < window.innerHeight;
  };

  const idOf = (el) => {
    if (!el.dataset.vesperId) el.dataset.vesperId = String(++counter);
    return Number(el.dataset.vesperId);
  };

  // Each search engine's own result links, in order: "open the second result".
  const RESULTS = [
    [/(^|\.)google\.[a-z.]+$/, "#search a:has(> h3), #rso a:has(h3)"],
    [/(^|\.)bing\.com$/, "#b_results li.b_algo h2 a"],
    [/(^|\.)duckduckgo\.com$/, "a[data-testid=result-title-a]"],
    [/(^|\.)youtube\.com$/, "a#video-title, a#video-title-link"],
    [/(^|\.)amazon\.[a-z.]+$/, "div[data-component-type=s-search-result] h2 a, div[data-component-type=s-search-result] a:has(h2)"],
    [/(^|\.)flipkart\.com$/, "a[href*='/p/']"],
    [/(^|\.)github\.com$/, "div[data-testid=results-list] a[href]:has(em), .search-title a"],
    [/(^|\.)stackoverflow\.com$/, ".s-post-summary--content-title a"],
  ];

  // Where a link really goes when an engine wraps it in its own redirect (Bing's /ck/a with the
  // address as "a1" + base64url, checked live on 2026-10-24; Google's /url?q=; DuckDuckGo's
  // /l/?uddg=). Only an http(s) address counts; vesper checks it again before opening it.
  const destination = (link) => {
    try {
      const url = new URL(link.href);
      let found = link.href;
      if (/(^|\.)bing\.com$/.test(url.hostname) && url.pathname === "/ck/a") {
        const raw = url.searchParams.get("u") || "";
        const packed = raw.startsWith("a1") ? raw.slice(2).replace(/-/g, "+").replace(/_/g, "/") : "";
        found = packed ? atob(packed + "===".slice((packed.length + 3) % 4)) : "";
      } else if (/(^|\.)google\.[a-z.]+$/.test(url.hostname) && url.pathname === "/url") {
        found = url.searchParams.get("q") || url.searchParams.get("url") || "";
      } else if (/(^|\.)duckduckgo\.com$/.test(url.hostname) && url.pathname === "/l/") {
        found = url.searchParams.get("uddg") || "";
      }
      if (/^\/(?!\/)/.test(found)) found = new URL(found, location.href).href; // the engine's own page
      return /^https?:\/\//i.test(found) ? new URL(found).href : "";
    } catch (error) {
      return "";
    }
  };

  const results = () => {
    const host = location.hostname;
    const rule = RESULTS.find(([pattern]) => pattern.test(host));
    if (!rule) return [];
    const seen = new Set();
    const found = [];
    for (const el of document.querySelectorAll(rule[1])) {
      const link = el.closest("a[href]") || el;
      const href = link.href || "";
      if (!href || !visible(link)) continue;
      if (/googleadservices|\/aclk\?|doubleclick/.test(href)) continue; // never an ad
      const url = destination(link);
      if (!url || seen.has(url)) continue;
      seen.add(url);
      const item = { n: found.length + 1, id: idOf(link), title: nameOf(link), url };
      if (url !== href) item.via = new URL(href).hostname; // the engine's redirect, skipped
      found.push(item);
      if (found.length === 20) break;
    }
    return found;
  };

  // A page that asks the person to prove they are one (Google's "unusual traffic" page and
  // DuckDuckGo's duck squares, both met live on 2026-10-24): never solved, handed to them.
  const CHALLENGE_TEXT = new RegExp([
    "unusual traffic", "not a robot", "are you a robot", "made by a human",
    "verify(ing)? (that )?you('| a)re (a )?human", "confirm (that )?you('| a)re (a )?human",
    "complete the (following )?(security check|challenge)",
  ].join("|"), "i");
  const challenge = () => {
    if (/^\/sorry\//.test(location.pathname) && /(^|\.)google\./.test(location.hostname)) {
      return true;
    }
    const frames = "iframe[src*='recaptcha'],iframe[src*='hcaptcha']," +
      "iframe[src*='challenges.cloudflare.com']";
    if (document.querySelector(frames)) return true;
    return CHALLENGE_TEXT.test(((document.body && document.body.innerText) || "").slice(0, 20000));
  };

  const snapshot = (limit = 300) => {
    const elements = [];
    const nodes = Array.from(document.querySelectorAll(INTERACTIVE + "," + CONTEXT));
    // What is on screen first, then the rest of the page in its order.
    nodes.sort((a, b) => Number(inView(b)) - Number(inView(a)));
    for (const el of nodes) {
      if (elements.length >= limit) break;
      if (!visible(el)) continue;
      if (el.tagName === "LABEL" && el.control) continue; // its words name its field already
      const role = roleOf(el);
      const name = nameOf(el);
      const item = { id: idOf(el), role, name, in_view: inView(el) };
      if (el.disabled || el.getAttribute("aria-disabled") === "true") item.disabled = true;
      if (role === "link" && el.href) item.url = destination(el) || el.href;
      const typed = (el.getAttribute("type") || "text").toLowerCase();
      const holdsText = (el.tagName === "INPUT" && !NOT_TEXT.includes(typed)) ||
        el.tagName === "TEXTAREA" || el.isContentEditable;
      if (holdsText) {
        item.input = typed;
        const secret = secretKind(el);
        if (secret) item.secret = secret; // its value is never read
        else item.filled = Boolean((el.value || el.innerText || "").trim());
      }
      if (el.tagName === "SELECT") {
        const chosen = el.options[el.selectedIndex];
        item.value = chosen ? clip(chosen.text, 80) : "";
        item.options = Array.from(el.options).slice(0, 30).map((o) => clip(o.text, 60));
      }
      if (role === "checkbox" || role === "radio" || role === "switch") {
        item.checked = Boolean(el.checked || el.getAttribute("aria-checked") === "true");
      }
      if (!name && !["textbox", "searchbox", "combobox"].includes(role)) continue;
      elements.push(item);
    }
    const main = document.querySelector("main, article, [role=main]") || document.body;
    const secrets = Array.from(document.querySelectorAll("input")).filter(secretKind).length;
    return {
      url: location.href,
      title: document.title,
      elements,
      results: results(),
      text: clip(main ? main.innerText : "", 4000),
      secret_fields: secrets, // a sign-in, a code or a card: the person's to fill in
      challenge: challenge(), // "prove you are human": the person's to answer
      at: Date.now(),
    };
  };

  const find = (id) => document.querySelector(`[data-vesper-id="${Number(id)}"]`);

  // W02: the element as vesper read it (its role, its name, a link's address). A page can
  // relabel or retarget an element after vesper read it ("Read help" now "Buy now"): the step
  // is refused here, in the same moment as it would act, never on what the page became.
  const linkOf = (el) => (roleOf(el) === "link" && el.href ? destination(el) || el.href : "");
  const asSeen = (el, expect) => {
    if (!expect) return true;
    if (roleOf(el) !== (expect.role || "") || nameOf(el) !== (expect.name || "")) return false;
    return expect.url === undefined || linkOf(el) === expect.url;
  };

  const setValue = (el, text) => {
    el.focus();
    if (el.isContentEditable) {
      el.textContent = text;
    } else {
      const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
      setter.call(el, text); // as typing does, so frameworks see it (React keeps its own value)
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  };

  const pressEnter = (el) => {
    for (const type of ["keydown", "keypress", "keyup"]) {
      el.dispatchEvent(new KeyboardEvent(type, { key: "Enter", code: "Enter", keyCode: 13,
        which: 13, bubbles: true }));
    }
    const form = el.form || el.closest("form");
    if (form) {
      if (typeof form.requestSubmit === "function") form.requestSubmit();
      else form.submit();
    }
  };

  const settle = (ms) => new Promise((done) => setTimeout(done, ms));

  const act = async (command) => {
    const kind = command.kind;
    if (kind === "scroll") {
      const end = { top: 0, bottom: document.documentElement.scrollHeight }[command.direction];
      if (end !== undefined) window.scrollTo({ top: end, behavior: "instant" });
      else window.scrollBy({ top: Math.round(window.innerHeight * 0.8) *
        (command.direction === "up" ? -1 : 1), behavior: "instant" });
      await settle(150);
      return { ok: true, url: location.href, title: document.title };
    }
    const el = find(command.id);
    if (!el) return { ok: false, error: "that element is no longer on the page" };
    if (!asSeen(el, command.expect)) {
      return { ok: false, changed: true,
        error: "that element changed since vesper looked at the page; nothing was done" };
    }
    const secret = secretKind(el);
    if (secret && kind === "type") {
      return { ok: false, error: `vesper never types into a ${secret} field: that is yours` };
    }
    if (kind === "select" && el.tagName !== "SELECT") {
      return { ok: false, error: "that element is not a list to choose from" };
    }
    el.scrollIntoView({ block: "center", inline: "nearest" });
    if (kind === "click") {
      el.click();
    } else if (kind === "type") {
      setValue(el, String(command.text || ""));
      if (command.submit) pressEnter(el);
    } else if (kind === "select") {
      const wanted = String(command.option || "").toLowerCase();
      const option = Array.from(el.options || []).find((o) =>
        o.text.trim().toLowerCase() === wanted || o.value.toLowerCase() === wanted);
      if (!option) return { ok: false, error: "that choice is not in the list" };
      el.value = option.value;
      el.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (kind === "check") {
      const box = el.tagName === "LABEL" && el.control ? el.control : el; // a label's own box
      const on = box.type === "checkbox" || box.type === "radio"
        ? box.checked : box.getAttribute("aria-checked") === "true";
      if (Boolean(on) !== Boolean(command.on)) box.click(); // already so: nothing pressed
    } else if (kind === "focus") {
      el.focus();
    } else {
      return { ok: false, error: `vesper does not ${kind} on a page` };
    }
    await settle(250);
    return { ok: true, url: location.href, title: document.title };
  };

  // "Watch me" (stage 4): what the person clicks and types, as roles and names, while asked.
  const recorded = [];
  let recording = false;
  const step = (el, kind, more) => ({ kind, role: roleOf(el), name: nameOf(el), ...more,
    url: location.href, at: Date.now() });
  // A field says what was done to it when it changes; clicking into it says nothing more.
  const saysItself = (el) => {
    const typed = (el.getAttribute("type") || "text").toLowerCase();
    return el.tagName === "SELECT" || el.tagName === "TEXTAREA" || el.isContentEditable ||
      (el.tagName === "INPUT" && (["checkbox", "radio"].includes(typed) || !NOT_TEXT.includes(typed)));
  };
  const onClick = (event) => {
    const el = event.target.closest(INTERACTIVE);
    if (!recording || !el || saysItself(el)) return;
    recorded.push(step(el, "click", { href: el.href || null }));
  };
  const onChange = (event) => {
    const el = event.target;
    if (!recording || !el || !el.matches || !el.matches("input,textarea,select")) return;
    if (secretKind(el)) return; // a password, a code or a card is never kept
    const typed = (el.getAttribute("type") || "text").toLowerCase();
    if (el.tagName === "SELECT") {
      const chosen = el.options[el.selectedIndex];
      recorded.push(step(el, "select", { option: chosen ? clip(chosen.text, 80) : "" }));
    } else if (["checkbox", "radio"].includes(typed)) {
      recorded.push(step(el, "check", { on: Boolean(el.checked) }));
    } else if (!NOT_TEXT.includes(typed)) {
      recorded.push(step(el, "type", { text: clip(el.value, 300) }));
    }
  };
  // Enter in a form with no button to press: the sending itself is the step. (With a button,
  // the browser clicks it, and that click is already noted.)
  const onSubmit = (event) => {
    if (!recording || event.submitter) return;
    const form = event.target;
    const field = form.querySelector && form.querySelector("input,textarea");
    recorded.push({ kind: "submit", role: "form", name: field ? nameOf(field) : "",
      url: location.href, at: Date.now() });
  };
  const record = (on) => {
    recording = Boolean(on);
    const method = recording ? "addEventListener" : "removeEventListener";
    document[method]("click", onClick, true);
    document[method]("change", onChange, true);
    document[method]("submit", onSubmit, true);
    return recorded.splice(0, recorded.length);
  };

  window.__vesper = { version: 4, snapshot, act, record };
})();
