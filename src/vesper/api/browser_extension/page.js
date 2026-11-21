// vesper's page helpers (2026-11-21; documents/browser-extension.md). Put into a tab only when the
// owner asks (the side panel attaches the page or the selection, the menu exports a table) or
// while vesper is acting there (the banner). Reads the page; never a password field's value,
// never sends anything.
(() => {
  if (window.__vesperPage && window.__vesperPage.version === 1) return;

  const SKIP = "script,style,noscript,template,svg,canvas,iframe,nav,footer,header,aside,form,"
    + "[aria-hidden=true],[hidden]";

  function visible(el) {
    const style = getComputedStyle(el);
    return style.display !== "none" && style.visibility !== "hidden";
  }

  // The page's main text: an <article> or <main> when there is one, else the body, without
  // navigation, forms and hidden parts; whitespace folded, at most ``limit`` characters.
  function text(limit) {
    const max = Math.max(1000, Math.min(Number(limit) || 40000, 200000));
    const root = document.querySelector("article") || document.querySelector("main")
      || document.querySelector("[role=main]") || document.body;
    if (!root) return { title: document.title, url: location.href, text: "", cut: false };
    const copy = root.cloneNode(true);
    copy.querySelectorAll(SKIP).forEach((n) => n.remove());
    copy.querySelectorAll("input,textarea,select").forEach((n) => n.remove());
    const lines = [];
    const walk = (node) => {
      for (const child of node.childNodes) {
        if (child.nodeType === 3) {
          const t = child.textContent.replace(/\s+/g, " ").trim();
          if (t) lines.push(t);
        } else if (child.nodeType === 1) {
          const block = /^(P|DIV|LI|H[1-6]|TR|BR|SECTION|ARTICLE|BLOCKQUOTE|PRE|TD|TH|DT|DD)$/.test(child.tagName);
          if (block) lines.push("\n");
          walk(child);
          if (block) lines.push("\n");
        }
      }
    };
    walk(copy);
    const whole = lines.join(" ").replace(/ *\n[ \n]*/g, "\n").replace(/[ \t]+/g, " ").trim();
    return { title: document.title, url: location.href, text: whole.slice(0, max),
      cut: whole.length > max, chars: whole.length };
  }

  function hasPasswordField() {
    return Array.from(document.querySelectorAll("input[type=password]")).some(visible);
  }

  function selection() {
    const chosen = (window.getSelection && window.getSelection().toString()) || "";
    return { title: document.title, url: location.href, text: chosen.trim().slice(0, 40000) };
  }

  // The table the selection is in, else the largest on the page, as CSV (RFC 4180 quoting).
  function table() {
    const tables = Array.from(document.querySelectorAll("table")).filter(visible);
    if (!tables.length) return null;
    const sel = window.getSelection && window.getSelection();
    let chosen = null;
    if (sel && sel.rangeCount) {
      let node = sel.getRangeAt(0).commonAncestorContainer;
      while (node && node !== document) {
        if (node.tagName === "TABLE") { chosen = node; break; }
        node = node.parentNode;
      }
    }
    if (!chosen) chosen = tables.reduce((a, b) => (b.rows.length * 100 + b.innerText.length > a.rows.length * 100 + a.innerText.length ? b : a));
    const quote = (cell) => {
      const t = cell.innerText.replace(/\s+/g, " ").trim();
      return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
    };
    const rows = Array.from(chosen.rows).map((row) => Array.from(row.cells).map(quote).join(","));
    const caption = (chosen.caption && chosen.caption.innerText.trim()) || document.title || "table";
    return { csv: rows.join("\r\n") + "\r\n", rows: rows.length, name: caption.slice(0, 60) };
  }

  // While vesper acts on this page: a bar across the top saying so, with Stop. Stop ends what
  // vesper is doing here: the extension refuses its next step on this tab.
  function banner(on, words) {
    const id = "vesper-acting-banner";
    const old = document.getElementById(id);
    if (old) old.remove();
    if (!on) return { shown: false };
    const bar = document.createElement("div");
    bar.id = id;
    bar.setAttribute("role", "status");
    bar.style.cssText = "position:fixed;top:0;left:0;right:0;z-index:2147483647;display:flex;"
      + "align-items:center;gap:12px;padding:8px 14px;background:#1b1838;color:#efeaff;"
      + "font:13px/1.4 system-ui,sans-serif;box-shadow:0 2px 10px rgba(0,0,0,.35);"
      + "border-bottom:2px solid #8f86ff";
    const dot = document.createElement("span");
    dot.textContent = "●";
    dot.style.cssText = "color:#ffb27a";
    const label = document.createElement("span");
    label.textContent = "vesper is working on this page" + (words ? `: ${String(words).slice(0, 120)}` : "");
    label.style.cssText = "flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
    const stop = document.createElement("button");
    stop.type = "button";
    stop.textContent = "Stop";
    stop.style.cssText = "background:#ff7a7a;color:#1b1838;border:0;border-radius:6px;"
      + "padding:4px 12px;font:600 13px system-ui,sans-serif;cursor:pointer";
    stop.addEventListener("click", () => {
      chrome.runtime.sendMessage({ type: "stop" });
      label.textContent = "Stopped: vesper will not take another step on this page.";
      stop.remove();
      setTimeout(() => bar.remove(), 2500);
    });
    bar.append(dot, label, stop);
    document.documentElement.appendChild(bar);
    return { shown: true };
  }

  window.__vesperPage = { version: 1, text, selection, table, banner, hasPasswordField };
})();
