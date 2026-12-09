// Shared helpers. All server data is rendered with textContent / SVG attributes (never innerHTML).
export const $ = (id) => document.getElementById(id);
const SVGNS = "http://www.w3.org/2000/svg";

export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "style") Object.assign(el.style, v);
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}
export function s(tag, attrs, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v !== undefined && v !== null) el.setAttribute(k, v);
  kids.flat().forEach((k) => k && el.append(k));
  return el;
}
export const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };
export function svgText(x, y, text, attrs = {}) { const t = s("text", { x, y, ...attrs }); t.textContent = text; return t; }

// ---- formatting (units always shown; missing values are shown as unavailable, never invented)
export const NA = "—";
export const isNum = (v) => typeof v === "number" && isFinite(v);
export const rm = (v) => (isNum(v) ? "RM " + Math.round(v).toLocaleString("en-MY") : NA);
export const num = (v, d = 0) => (isNum(v) ? v.toLocaleString("en-MY", { maximumFractionDigits: d, minimumFractionDigits: d }) : NA);
export const pct = (v) => (isNum(v) ? `${num(v, v % 1 ? 1 : 0)}%` : NA);
export const mins = (v) => (isNum(v) ? `${num(v)} min` : NA);
export const units = (v) => (isNum(v) ? `${num(v)} units` : NA);
export const dayTxt = (d, date) => (isNum(d) ? `Day ${d}${date ? " · " + date : ""}` : NA);

// ---- status chips (colour is never the only signal: dot + label)
const STATUS = {
  UP: ["good", "Up"], DEGRADED: ["warning", "Degraded"], DOWN: ["critical", "Down"],
  late: ["critical", "Late"], at_risk: ["warning", "At risk"], ok: ["good", "On track"],
  applied: ["good", "Applied"], approved: ["good", "Approved"], held: ["warning", "Held for review"],
  info: ["unavailable", "Information"], unusable: ["critical", "Needs review"], rejected: ["unavailable", "Rejected"],
};
export function chip(kind, label) {
  const [cls, def] = STATUS[kind] || [kind, kind];
  return h("span", { class: `chip ${cls}` }, h("span", { class: "dot", "aria-hidden": "true" }), label || def);
}
const KIND = { actual: "Actual", planned: "Planned", forecast: "Forecast", ai: "AI-estimated" };
const KIND_TIP = {
  actual: "Reported by the factory simulator", planned: "Today's plan from Kenari Planner",
  forecast: "Projected by the planner to the end of the scenario", ai: "Read by AI from inbox messages; may be an estimate",
};
export const tag = (kind, label) => h("span", { class: `tag ${kind}`, "data-tip": KIND_TIP[kind] }, label || KIND[kind]);
export const kindLegend = (...kinds) => h("div", { class: "kind-legend" }, ...kinds.map((k) => tag(k)));

// ---- icons (simple line icons)
const ICONS = {
  overview: "M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 3v6h8V3z",
  production: "M3 6h18M3 12h12M3 18h7M18 15l3 3-3 3",
  materials: "M21 8l-9-5-9 5 9 5 9-5zM3 8v8l9 5 9-5V8M12 13v8",
  machines: "M4 20h16M6 20V9l4 3V9l4 3V5h4v15",
  events: "M12 3v3M12 18v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M3 12h3M18 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1M9 12a3 3 0 106 0 3 3 0 10-6 0",
  reports: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  sun: "M12 4V2M12 22v-2M4 12H2M22 12h-2M5 5l-1.4-1.4M20.4 20.4L19 19M5 19l-1.4 1.4M20.4 3.6L19 5M8 12a4 4 0 108 0 4 4 0 10-8 0",
  moon: "M20 14.5A8 8 0 019.5 4 7 7 0 1020 14.5z",
  collapse: "M15 6l-6 6 6 6",
  expand: "M9 6l6 6-6 6",
  menu: "M3 6h18M3 12h18M3 18h18",
  alert: "M12 9v4M12 17h.01M10.3 3.9L2 18a2 2 0 001.7 3h16.6a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z",
};
export const icon = (name) => s("svg", { class: "ico", viewBox: "0 0 24 24", "aria-hidden": "true" }, s("path", { d: ICONS[name] || "" }));

// ---- API client (session cookie; CSRF header on writes)
export async function api(path, opts = {}) {
  const init = { credentials: "same-origin", headers: {} };
  if (opts.method === "POST") {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.headers["X-Requested-With"] = "planner";
    init.body = JSON.stringify(opts.body || {});
  }
  const r = await fetch(path, init);
  const j = await r.json().catch(() => ({}));
  if (r.status === 401) { const e = new Error("unauthorised"); e.status = 401; throw e; }
  if (!r.ok) { const e = new Error(j.error || r.statusText); e.status = r.status; throw e; }
  return j;
}

// ---- tooltip for any element with data-tip
export function initTooltip() {
  const tip = $("tooltip");
  document.addEventListener("mousemove", (e) => {
    const t = e.target.closest && e.target.closest("[data-tip]");
    if (!t) { tip.classList.add("hidden"); return; }
    tip.textContent = t.getAttribute("data-tip");
    tip.classList.remove("hidden");
    tip.style.left = Math.min(e.clientX + 12, window.innerWidth - tip.offsetWidth - 8) + "px";
    tip.style.top = Math.min(e.clientY + 14, window.innerHeight - tip.offsetHeight - 8) + "px";
  });
}

export const card = (title, sub, ...body) => h("section", { class: "card" },
  h("div", { class: "card-head" }, h("h2", { text: title }), sub ? (typeof sub === "string" ? h("span", { class: "muted", text: sub }) : sub) : null), ...body);
export const empty = (text) => h("div", { class: "empty", text });
