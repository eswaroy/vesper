"use strict";
// The canvas (2026-11-22, core/canvas.py): one picture beside an answer's words, of a kind from a
// fixed catalogue, checked on the server. Drawn here element by element with textContent and SVG
// attributes: no string is ever parsed as markup, so nothing a model wrote is. An unknown kind
// draws nothing.

const SVG_NS = "http://www.w3.org/2000/svg";
const SERIES_COLOURS = ["var(--cool)", "var(--warm)", "var(--good)", "var(--bad)"];

function canvasEl(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function svgEl(tag, attributes) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes || {})) node.setAttribute(name, String(value));
  return node;
}

function canvasNumber(value, unit) {
  const shown = Number.isInteger(value) ? value.toLocaleString() : Number(value.toFixed(3)).toLocaleString();
  return unit ? `${shown} ${unit}` : shown;
}

function canvasTable(columns, rows) {
  const table = canvasEl("table", "canvas-table");
  const head = canvasEl("tr");
  for (const column of columns) head.append(canvasEl("th", null, column));
  table.append(canvasEl("thead"));
  table.firstChild.append(head);
  const body = canvasEl("tbody");
  for (const row of rows) {
    const tr = canvasEl("tr");
    for (const cell of row) tr.append(canvasEl("td", null, cell));
    body.append(tr);
  }
  table.append(body);
  const wrap = canvasEl("div", "scroll");
  wrap.append(table);
  return wrap;
}

function canvasBars(shape) {
  const list = canvasEl("div", "canvas-bars");
  const most = Math.max(...shape.values.map((v) => Math.abs(v)), 0) || 1;
  shape.labels.forEach((label, i) => {
    const value = shape.values[i];
    const row = canvasEl("div", "canvas-bar");
    const track = canvasEl("div", "canvas-bar-track");
    const fill = canvasEl("div", value < 0 ? "canvas-bar-fill negative" : "canvas-bar-fill");
    fill.style.width = `${Math.max(1, (Math.abs(value) / most) * 100)}%`; // CSSOM, not markup
    track.append(fill);
    row.append(canvasEl("span", "canvas-bar-label", label), track,
      canvasEl("span", "canvas-bar-value", canvasNumber(value, shape.unit)));
    list.append(row);
  });
  return list;
}

function canvasLine(shape) {
  const width = 600, height = 220, left = 48, right = 12, top = 12, bottom = 34;
  const all = shape.series.flatMap((s) => s.values);
  let low = Math.min(...all), high = Math.max(...all);
  if (low === high) { low -= 1; high += 1; }
  const x = (i) => left + (i * (width - left - right)) / (shape.labels.length - 1);
  const y = (v) => top + ((high - v) * (height - top - bottom)) / (high - low);
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, class: "canvas-line", role: "img" });
  const label = svgEl("title");
  label.textContent = shape.title || "a line chart";
  svg.append(label);
  for (const v of [low, (low + high) / 2, high]) {
    svg.append(svgEl("line", { x1: left, x2: width - right, y1: y(v), y2: y(v), class: "canvas-grid" }));
    const tick = svgEl("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end", class: "canvas-tick" });
    tick.textContent = canvasNumber(v);
    svg.append(tick);
  }
  const step = Math.max(1, Math.ceil(shape.labels.length / 8));
  shape.labels.forEach((text, i) => {
    if (i % step && i !== shape.labels.length - 1) return;
    const tick = svgEl("text", { x: x(i), y: height - 12, "text-anchor": "middle", class: "canvas-tick" });
    tick.textContent = text.length > 12 ? `${text.slice(0, 11)}…` : text;
    svg.append(tick);
  });
  shape.series.forEach((series, n) => {
    const colour = SERIES_COLOURS[n % SERIES_COLOURS.length];
    const points = series.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    svg.append(svgEl("polyline", { points, fill: "none", stroke: colour, "stroke-width": 2 }));
    series.values.forEach((v, i) => {
      const dot = svgEl("circle", { cx: x(i), cy: y(v), r: 3, fill: colour });
      const tip = svgEl("title");
      tip.textContent = `${series.name}, ${shape.labels[i]}: ${canvasNumber(v, shape.unit)}`;
      dot.append(tip);
      svg.append(dot);
    });
  });
  const box = canvasEl("div", "canvas-chart");
  box.append(svg);
  if (shape.series.length > 1) {
    const key = canvasEl("div", "canvas-key");
    shape.series.forEach((series, n) => {
      const item = canvasEl("span", "canvas-key-item", series.name);
      item.style.setProperty("--swatch", SERIES_COLOURS[n % SERIES_COLOURS.length]);
      key.append(item);
    });
    box.append(key);
  }
  return box;
}

const CANVAS_KINDS = {
  table: (s) => canvasTable(s.columns, s.rows),
  checklist: (s) => {
    const list = canvasEl("ul", "canvas-checklist");
    for (const item of s.items) list.append(canvasEl("li", item.done ? "done" : null, item.text));
    return list;
  },
  bar: canvasBars,
  line: canvasLine,
  timeline: (s) => {
    const list = canvasEl("ol", "canvas-timeline");
    for (const event of s.events) {
      const item = canvasEl("li");
      item.append(canvasEl("span", "canvas-when", event.when), canvasEl("span", null, event.what));
      list.append(item);
    }
    return list;
  },
  cards: (s) => {
    const grid = canvasEl("div", "canvas-cards");
    for (const card of s.cards) {
      const one = canvasEl("article", "canvas-card");
      one.append(canvasEl("h4", null, card.title), canvasEl("p", null, card.body));
      grid.append(one);
    }
    return grid;
  },
  comparison: (s) => canvasTable(["", ...s.options], s.criteria.map((c) => [c.name, ...c.values])),
  facts: (s) => {
    const list = canvasEl("dl", "canvas-facts");
    for (const [name, value] of s.pairs) list.append(canvasEl("dt", null, name), canvasEl("dd", null, value));
    return list;
  },
};

// The picture for ``shape``, or null for a kind this page does not know.
function renderCanvas(shape) {
  const draw = shape && CANVAS_KINDS[shape.kind];
  if (!draw) return null;
  const section = canvasEl("section", `canvas canvas-kind-${shape.kind}`); // never a part's own class
  if (shape.title) section.append(canvasEl("h3", "canvas-title", shape.title));
  section.append(draw(shape));
  return section;
}
