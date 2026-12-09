// Small SVG charts (no library). Thin marks, recessive grid, hover tooltips via data-tip, legends for >1 series.
import { h, s, svgText, num, rm, isNum, NA } from "./core.js";

const W = 640;

function frame(height, width = W) {
  return s("svg", { viewBox: `0 0 ${width} ${height}`, width: "100%", role: "img", preserveAspectRatio: "xMidYMid meet" });
}
const legend = (items) => h("div", { class: "legend" }, ...items.map((i) =>
  h("span", {}, h("span", { class: "sw", style: { background: i.color, border: i.dashed ? "1px dashed var(--text-3)" : "none" } }), i.label)));

// Horizontal stacked bar for parts of a whole (e.g. cost by category), with a legend carrying the values.
export function stackedBar(items, fmt = rm) {
  const total = items.reduce((a, i) => a + (i.value || 0), 0);
  const svg = frame(34);
  let x = 0;
  if (!total) svg.append(s("rect", { x: 0, y: 6, width: W, height: 22, rx: 4, fill: "var(--track)" }));
  for (const i of items) {
    if (!i.value) continue;
    const w = (W * i.value) / total;
    svg.append(s("rect", { x: x + 1, y: 6, width: Math.max(0, w - 2), height: 22, rx: 4, fill: i.color,
      "data-tip": `${i.label}: ${fmt(i.value)} (${num((100 * i.value) / total, 1)}%)` }));
    x += w;
  }
  return h("div", {}, svg, legend(items.map((i) => ({ color: i.color, label: `${i.label} ${fmt(i.value)}` }))));
}

// Line chart over days. series: [{name, color, points:[{x, y}], dashed}]
export function lineChart(series, { height = 200, yFmt = num, yMin, target, targetLabel, xLabel = "Working day", integer = false, width = W } = {}) {
  const pts = series.flatMap((sr) => sr.points.filter((p) => isNum(p.y)));
  if (!pts.length) return null;
  const L = 56, R = 12, T = 12, B = 30;
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y).concat(isNum(target) ? [target] : []);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const y0 = isNum(yMin) ? yMin : Math.min(0, ...ys);
  let y1 = Math.max(...ys) * 1.08 || 1;
  if (integer) y1 = Math.max(4, Math.ceil(y1 / 4) * 4);   // counts: whole-number ticks only
  const X = (x) => L + ((x - x0) / Math.max(1, x1 - x0)) * (width - L - R);
  const Y = (y) => T + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (height - T - B);
  const svg = frame(height, width);
  for (let i = 0; i <= 4; i++) {
    const v = y0 + ((y1 - y0) * i) / 4, y = Y(v);
    svg.append(s("line", { x1: L, x2: width - R, y1: y, y2: y, stroke: "var(--grid)" }), svgText(L - 6, y + 3, yFmt(v), { "text-anchor": "end" }));
  }
  const step = Math.max(1, Math.ceil((x1 - x0) / 12));
  for (let x = x0; x <= x1; x += step) svg.append(svgText(X(x), height - 12, String(x), { "text-anchor": "middle" }));
  svg.append(svgText(width - R, height - 1, xLabel, { "text-anchor": "end" }));
  if (isNum(target)) {
    svg.append(s("line", { x1: L, x2: width - R, y1: Y(target), y2: Y(target), stroke: "var(--critical)", "stroke-dasharray": "4 4" }),
      svgText(width - R, Y(target) - 4, targetLabel || "Target", { "text-anchor": "end", class: "lbl-strong" }));
  }
  for (const sr of series) {
    const p = sr.points.filter((q) => isNum(q.y));
    if (!p.length) continue;
    svg.append(s("path", { d: p.map((q, i) => `${i ? "L" : "M"}${X(q.x).toFixed(1)},${Y(q.y).toFixed(1)}`).join(""), fill: "none",
      stroke: sr.color, "stroke-width": 2, "stroke-dasharray": sr.dashed ? "5 4" : null, "stroke-linejoin": "round" }));
    for (const q of p) svg.append(s("circle", { cx: X(q.x), cy: Y(q.y), r: 3.5, fill: sr.color, stroke: "var(--surface)", "stroke-width": 2,
      "data-tip": `${sr.name}, day ${q.x}: ${yFmt(q.y)}` }));
  }
  return h("div", {}, svg, series.length > 1 ? legend(series.map((sr) => ({ color: sr.color, label: sr.name, dashed: sr.dashed }))) : null);
}

// Vertical bars (e.g. replan time per replan) with optional target line.
export function barChart(points, { height = 180, yFmt = num, target, targetLabel, color = "var(--series-1)", xLabel, width = W } = {}) {
  if (!points.length) return null;
  const L = 52, R = 10, T = 12, B = 26;
  const y1 = Math.max(...points.map((p) => p.y), isNum(target) ? target : 0) * 1.1 || 1;
  const bw = (width - L - R) / points.length;
  const Y = (y) => T + (1 - y / y1) * (height - T - B);
  const svg = frame(height, width);
  for (let i = 0; i <= 4; i++) {
    const v = (y1 * i) / 4;
    svg.append(s("line", { x1: L, x2: width - R, y1: Y(v), y2: Y(v), stroke: "var(--grid)" }), svgText(L - 6, Y(v) + 3, yFmt(v), { "text-anchor": "end" }));
  }
  points.forEach((p, i) => {
    const x = L + i * bw, hgt = Math.max(1, Y(0) - Y(p.y));
    svg.append(s("rect", { x: x + Math.min(2, bw * 0.15), y: Y(p.y), width: Math.max(1, bw - Math.min(4, bw * 0.3)), height: hgt, rx: Math.min(3, bw / 4),
      fill: p.color || color, "data-tip": p.tip || `${p.label}: ${yFmt(p.y)}` }));
  });
  const every = Math.max(1, Math.ceil(points.length / 14));
  points.forEach((p, i) => { if (i % every === 0) svg.append(svgText(L + i * bw + bw / 2, height - 10, p.label, { "text-anchor": "middle" })); });
  if (xLabel) svg.append(svgText(width - R, height - 0.5, xLabel, { "text-anchor": "end" }));
  if (isNum(target)) svg.append(s("line", { x1: L, x2: width - R, y1: Y(target), y2: Y(target), stroke: "var(--critical)", "stroke-dasharray": "4 4" }),
    svgText(width - R, Y(target) - 4, targetLabel || "Target", { "text-anchor": "end", class: "lbl-strong" }));
  return svg;
}

// Station timeline for today (planned): run and setup segments, capacity limit and overtime window.
export function gantt(stations) {
  const GW = 1180, rowH = 34, L = 190, R = 14, T = 22;   // drawn at full-card width so text keeps its normal size
  const maxMin = Math.max(...stations.map((st) => Math.max(st.capacity_today + st.overtime, st.planned_min, st.nominal)), 60);
  const X = (m) => L + (m / maxMin) * (GW - L - R);
  const height = T + stations.length * rowH + 22;
  const svg = frame(height, GW);
  for (let m = 0; m <= maxMin; m += 120) {
    svg.append(s("line", { x1: X(m), x2: X(m), y1: T - 6, y2: height - 20, stroke: "var(--grid)" }), svgText(X(m), height - 6, `${m}`, { "text-anchor": "middle" }));
  }
  svg.append(svgText(GW - R, 12, "minutes from shift start", { "text-anchor": "end" }));
  stations.forEach((st, i) => {
    const y = T + i * rowH;
    svg.append(svgText(8, y + 20, `${st.id} ${st.name.length > 24 ? st.name.slice(0, 23) + "…" : st.name}`, { class: "lbl-strong" }));
    svg.append(s("rect", { x: X(0), y: y + 6, width: X(st.capacity_today) - X(0), height: 20, rx: 4, fill: "var(--track)",
      "data-tip": `${st.id}: ${num(st.capacity_today)} min available today${st.status !== "UP" ? " (estimated, station " + st.status.toLowerCase() + ")" : ""}` }));
    if (st.overtime) svg.append(s("rect", { x: X(st.capacity_today), y: y + 6, width: X(st.capacity_today + st.overtime) - X(st.capacity_today), height: 20,
      fill: "none", stroke: "var(--text-3)", "stroke-dasharray": "3 3", rx: 4, "data-tip": `Overtime window: ${st.overtime} min (RM 3/min)` }));
    for (const g of st.gantt) {
      const w = Math.max(1.5, X(g.end) - X(g.start));
      if (g.kind === "setup") {
        svg.append(s("rect", { x: X(g.start), y: y + 9, width: w, height: 14, fill: "var(--unavailable)", rx: 2,
          "data-tip": `Setup for ${g.product}: ${num(g.end - g.start)} min (product change)` }));
      } else {
        svg.append(s("rect", { x: X(g.start) + 0.5, y: y + 6, width: Math.max(1, w - 1), height: 20, rx: 3, fill: "var(--series-1)",
          "data-tip": `${g.order} · ${g.product}: ${num(g.qty)} units, minute ${num(g.start)}–${num(g.end)}` }));
        if (w > 46) svg.append(svgText(X(g.start) + 5, y + 20, g.order, { class: "on-bar" }));
      }
    }
    svg.append(s("line", { x1: X(st.capacity_today), x2: X(st.capacity_today), y1: y + 3, y2: y + 29, stroke: "var(--text)", "stroke-width": 1.5 }));
  });
  return h("div", {}, svg, legend([
    { color: "var(--series-1)", label: "Production run (planned)" }, { color: "var(--unavailable)", label: "Setup (product change)" },
    { color: "var(--track)", label: "Available capacity today" }, { color: "transparent", label: "┆ Overtime window", dashed: true },
    { color: "var(--text)", label: "Capacity limit" }]));
}

// 7-day available capacity bars (estimated from messages after today).
export function capacityStrip(strip) {
  const bw = 22, gap = 5, Hh = 40, w = strip.length * (bw + gap);
  const svg = s("svg", { viewBox: `0 0 ${w} ${Hh + 14}`, width: w, height: Hh + 14, role: "img" });
  strip.forEach((d, i) => {
    const x = i * (bw + gap), ha = Math.round((Hh * d.available) / d.nominal);
    const g = s("g", { "data-tip": `Day ${d.day}${d.date ? " (" + d.date + ")" : ""}: ${num(d.available)} of ${num(d.nominal)} min${i ? " (estimated)" : ""}` });
    g.append(s("rect", { x, y: 0, width: bw, height: Hh, rx: 3, fill: "var(--track)" }));
    if (ha > 0) g.append(s("rect", { x, y: Hh - ha, width: bw, height: ha, rx: 3, fill: d.available < d.nominal ? "var(--warning)" : "var(--series-1)" }));
    g.append(svgText(x + bw / 2, Hh + 12, String(d.day), { "text-anchor": "middle" }));
    svg.append(g);
  });
  return svg;
}

export function utilBar(planned, capacity, overtime) {
  const total = Math.max(capacity + overtime, planned, 1);
  const used = Math.min(planned, capacity), ot = Math.max(0, planned - capacity);
  return h("div", { class: "bar", "data-tip": `Planned ${num(planned)} of ${num(capacity)} min available${overtime ? ` + ${overtime} min overtime` : ""}` },
    h("div", { class: "fill", style: { width: `${(100 * used) / total}%` } }), ot > 0 ? h("div", { class: "fill ot", style: { width: `${(100 * ot) / total}%` } }) : null);
}

export function routeBars(progress, qty) {
  return h("div", { class: "route" }, ...progress.map((p) => h("div", { class: "st", "data-tip": `${p.station}: ${num(p.done)} of ${num(qty)} good units done (actual)` },
    h("div", { class: "lbl", text: p.station }), h("div", { class: "bar" }, h("div", { class: "fill", style: { width: `${Math.min(100, (100 * p.done) / Math.max(1, qty))}%` } })))));
}

// Material projection: after today's buys (solid) vs without them (dashed), with the zero line.
export function projection(levels, { height = 170 } = {}) {
  if (!levels.length) return null;
  return lineChart([
    { name: "Projected stock after today's purchases (forecast)", color: "var(--series-1)", points: levels.map((l) => ({ x: l.day, y: l.value })) },
    { name: "Without today's purchases (forecast)", color: "var(--text-3)", dashed: true, points: levels.map((l) => ({ x: l.day, y: l.before })) },
  ], { height, yFmt: (v) => num(v), target: 0, targetLabel: "Zero stock (below = shortage)" });
}

export { NA };
