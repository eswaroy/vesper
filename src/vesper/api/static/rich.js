"use strict";
// vesper ui: answers worth reading (2026-11-15, documents/ui-next-level-plan.md section 8).
//
// A bounded subset of Markdown, built as page elements one by one: headings, paragraphs with
// their line breaks, lists (one level of nesting), quotes, rules, tables, fenced code with a copy
// button, and inline code, bold, italic and links. Nothing here sets HTML: every piece of text is
// a text node, so nothing in an answer can become markup, a script or a control. A link is only
// an ordinary web address, through app.js's link(), and opens elsewhere.
//
// A citation the model typed ("[2]") is only marked here (span.cite-mark). It becomes a chip only
// when the same result holds a structured source with that number (linkCitations), so a number a
// model made up stays plain text. Loaded before app.js; uses its helpers when it runs.

const RICH_MAX = 60000; // characters: a longer answer is shown as plain text, never cut

function renderRich(text) {
  const box = document.createDocumentFragment();
  const source = String(text || "");
  if (source.length > RICH_MAX) {
    box.append(el("p", "rich-plain", source));
    return box;
  }
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const fence = /^\s{0,3}(```|~~~)\s*([\w+.-]*)[^`]*$/.exec(line); // "```python title" too
    if (fence) {
      const body = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++]);
      i += 1; // the closing fence (or the end of the answer)
      box.append(codeBlock(body.join("\n"), fence[2]));
      continue;
    }
    if (!line.trim()) { i += 1; continue; }
    const heading = /^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/.exec(line);
    if (heading) {
      box.append(inline(el(heading[1].length <= 2 ? "h3" : "h4", "rich-h"), heading[2]));
      i += 1;
      continue;
    }
    if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { box.append(el("hr")); i += 1; continue; }
    if (isTableStart(lines, i)) { i = table(lines, i, box); continue; }
    if (/^\s{0,3}>/.test(line)) {
      const quoted = [];
      while (i < lines.length && /^\s{0,3}>/.test(lines[i])) quoted.push(lines[i++].replace(/^\s{0,3}>\s?/, ""));
      const quote = el("blockquote");
      quote.append(renderRich(quoted.join("\n")));
      box.append(quote);
      continue;
    }
    if (listItem(line)) { i = listBlock(lines, i, box); continue; }
    // A paragraph always takes at least its first line: a line that only looks like the start of
    // a block no rule above took ("```python title") is text, and the loop always moves on.
    const para = [lines[i++]];
    while (i < lines.length && lines[i].trim() && !startsBlock(lines, i)) para.push(lines[i++]);
    const p = el("p", "rich-p");
    para.forEach((piece, n) => {
      if (n) p.append(el("br"));
      inline(p, piece.trim());
    });
    box.append(p);
  }
  return box;
}

function startsBlock(lines, i) {
  const line = lines[i];
  return /^\s{0,3}(```|~~~)/.test(line) || /^\s{0,3}#{1,6}\s/.test(line) || /^\s{0,3}>/.test(line)
    || Boolean(listItem(line)) || isTableStart(lines, i) || /^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line);
}

function listItem(line) {
  const found = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/.exec(line);
  if (!found) return null;
  return { depth: found[1].replace(/\t/g, "    ").length >= 2 ? 1 : 0, ordered: /\d/.test(found[2]),
    start: parseInt(found[2], 10), text: found[3] };
}

function listBlock(lines, i, box) {
  const first = listItem(lines[i]);
  const top = el(first.ordered ? "ol" : "ul", "rich-list");
  if (first.ordered && first.start > 1) top.start = first.start;
  let last = null;
  let nested = null;
  while (i < lines.length) {
    const item = listItem(lines[i]);
    if (!item) {
      // A line under an item that is not an item continues it; a blank line ends the list unless
      // another item follows.
      if (lines[i].trim() && last && /^\s+\S/.test(lines[i])) {
        last.append(el("br"));
        inline(last, lines[i].trim());
        i += 1;
        continue;
      }
      if (!lines[i].trim() && i + 1 < lines.length && listItem(lines[i + 1])) { i += 1; continue; }
      break;
    }
    if (item.depth && last) {
      if (!nested) { nested = el(item.ordered ? "ol" : "ul", "rich-list"); last.append(nested); }
      nested.append(inline(el("li"), item.text));
    } else {
      last = inline(el("li"), item.text);
      nested = null;
      top.append(last);
    }
    i += 1;
  }
  box.append(top);
  return i;
}

function cells(line) {
  let row = line.trim();
  if (row.startsWith("|")) row = row.slice(1);
  if (row.endsWith("|")) row = row.slice(0, -1);
  return row.split("|").map((cell) => cell.trim());
}

function isTableStart(lines, i) {
  return i + 1 < lines.length && lines[i].includes("|")
    && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1]) && lines[i + 1].includes("-");
}

function table(lines, i, box) {
  const head = cells(lines[i]);
  const aligns = cells(lines[i + 1]).map((c) => (c.endsWith(":") ? (c.startsWith(":") ? "center" : "right") : ""));
  const grid = el("table", "rich-table");
  const thead = el("thead");
  const top = el("tr");
  head.forEach((cell, n) => { const th = inline(el("th"), cell); if (aligns[n]) th.style.textAlign = aligns[n]; top.append(th); });
  thead.append(top);
  const tbody = el("tbody");
  i += 2;
  while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
    const row = el("tr");
    cells(lines[i]).forEach((cell, n) => { const td = inline(el("td"), cell); if (aligns[n]) td.style.textAlign = aligns[n]; row.append(td); });
    tbody.append(row);
    i += 1;
  }
  grid.append(thead, tbody);
  const scroll = el("div", "scroll rich-table-box");
  scroll.setAttribute("role", "region");
  scroll.setAttribute("aria-label", "Table");
  scroll.tabIndex = 0; // a wide table scrolls by keyboard too
  scroll.append(grid);
  box.append(scroll);
  return i;
}

function codeBlock(code, language) {
  const box = el("div", "rich-code");
  const head = el("div", "rich-code-head");
  add(head, el("span", null, language || "code"), copyButton(code));
  const pre = el("pre");
  pre.append(el("code", null, code));
  add(box, head, pre);
  return box;
}

// Inline marks, left to right; whatever no mark claims is plain text.
const INLINE = new RegExp([
  "(`[^`\\n]+`)", // code
  "(\\*\\*(?:[^*\\n]|\\*(?!\\*))+?\\*\\*)", // bold, which may hold an italic
  "(\\*[^*\\s][^*\\n]*?\\*)", // italic
  "(\\[[^\\]\\n]+\\]\\((?:https?:)[^)\\s]+\\))", // a link written as [text](address)
  "((?:https?:)\\/\\/[^\\s<>()\\[\\]]*[^\\s<>()\\[\\].,;:!?'\"])", // a bare web address
  "(\\[\\d{1,3}\\](?:\\[\\d{1,3}\\])*)", // citation marks: [1] or [1][2]
].join("|"), "g");

function inline(parent, text) {
  let at = 0;
  // A pattern of its own for each call: bold and italic call this again for their insides, and a
  // shared pattern's position, reset by the inner call, made the outer loop find the same mark
  // forever (found in the browser, 2026-11-15: the page froze on an answer with bold words).
  const marks = new RegExp(INLINE.source, "g");
  let found;
  while ((found = marks.exec(text))) {
    if (found.index > at) parent.append(document.createTextNode(text.slice(at, found.index)));
    const [whole, code, bold, italic, written, bare, cites] = found;
    if (code) parent.append(el("code", null, code.slice(1, -1)));
    else if (bold) parent.append(inline(el("strong"), bold.slice(2, -2)));
    else if (italic) parent.append(inline(el("em"), italic.slice(1, -1)));
    else if (written) {
      const split = written.indexOf("](");
      parent.append(link(written.slice(split + 2, -1), written.slice(1, split)));
    } else if (bare) parent.append(link(bare));
    else if (cites) {
      for (const n of cites.match(/\d+/g)) {
        const mark = el("span", "cite-mark", `[${n}]`);
        mark.dataset.n = n;
        parent.append(mark);
      }
    }
    at = found.index + whole.length;
  }
  if (at < text.length) parent.append(document.createTextNode(text.slice(at)));
  return parent;
}

// A citation becomes a chip only when the turn holds a structured source of that number: a
// "sources" field (file.ask), each line starting "[n]". The chip moves the focus to the passage and
// marks it; nothing is fetched and no other page is opened.
function linkCitations(root) {
  const sources = new Map();
  for (const item of root.querySelectorAll(".display-sources li")) {
    const found = /^\[(\d{1,3})\]/.exec(item.textContent.trim());
    if (found) sources.set(found[1], item);
  }
  for (const mark of root.querySelectorAll(".cite-mark")) {
    const target = sources.get(mark.dataset.n);
    if (!target) continue; // a number the model typed with no source behind it stays text
    const chip = el("button", "cite", mark.dataset.n);
    chip.type = "button";
    chip.setAttribute("aria-label", `Source ${mark.dataset.n}: ${target.textContent.slice(4, 120)}`);
    chip.title = "Show the passage this rests on";
    chip.addEventListener("click", () => {
      // The passage itself, read again, beside the answer (evidence.js), when it can be read.
      if (root.dataset && root.dataset.trace && root.dataset.passages === "1" && typeof openInspector === "function") {
        openInspector(root.dataset.trace, Number(mark.dataset.n), chip);
        return;
      }
      target.tabIndex = -1;
      target.scrollIntoView({ block: "nearest", behavior: "smooth" });
      target.classList.remove("cited");
      void target.offsetWidth; // restart the mark's fade
      target.classList.add("cited");
      target.focus({ preventScroll: true });
    });
    mark.replaceWith(chip);
  }
}
