// The six Kenari Planner pages. Each render(S, ui, act) returns DOM nodes built from the /api/state document.
import { h, chip, tag, kindLegend, card, empty, rm, num, pct, mins, units, dayTxt, isNum, NA, icon } from "./core.js";
import { stackedBar, lineChart, barChart, gantt, capacityStrip, utilBar, routeBars, projection } from "./charts.js";

const COST_CATS = [
  ["late_penalty", "Late penalties", "var(--cat-1)"], ["overtime", "Overtime", "var(--cat-2)"], ["expedite", "Expedite premiums", "var(--cat-3)"],
  ["holding", "Inventory holding", "var(--cat-4)"], ["waste", "Waste (cancelled orders)", "var(--cat-5)"], ["obsolete", "Obsolete stock", "var(--cat-6)"],
];
const costItems = (cost) => COST_CATS.map(([k, label, color]) => ({ label, color, value: cost ? cost[k] || 0 : 0 }));

function kpiCard({ label, value, sub, kind, go, tip }) {
  return h(go ? "button" : "div", { class: "kpi", type: go ? "button" : null, onclick: go, "data-tip": tip },
    h("span", { class: "label" }, h("span", { text: label }), kind ? tag(kind) : null), h("span", { class: "value", text: value }), h("span", { class: "sub", text: sub }));
}

// ======================================================================= 1. Overview
export function overview(S, ui, act) {
  const K = S.kpis, H = S.header;
  const kpis = h("div", { class: "kpis" },
    kpiCard({ label: "Total cost to date", value: rm(K.total_cost), kind: "actual", go: () => act.go("reports"),
      sub: `Projected late penalty ${rm(H.projected_penalty)} (forecast)`, tip: "Late penalties + overtime + expedite + holding + waste, reported by the simulator" }),
    kpiCard({ label: "On-time delivery", value: pct(K.on_time_pct), kind: "actual", go: () => act.go("reports"),
      sub: isNum(K.orders_total) ? `of ${num(K.orders_total)} orders received` : "No orders completed yet", tip: "Orders completed by their due day, as a share of all orders" }),
    kpiCard({ label: "Completed orders", value: num(K.orders_done), kind: "actual", go: () => act.go("reports"),
      sub: isNum(K.late_days) ? `${num(K.late_days)} late day${K.late_days === 1 ? "" : "s"} so far` : NA }),
    kpiCard({ label: "Open orders", value: num(K.open_orders), go: () => act.go("production", { filter: "all" }),
      sub: `${K.late_orders} late · ${K.at_risk_orders} at risk`, tip: "View all open orders in the production queue" }),
    kpiCard({ label: "Shortage risks", value: num(K.shortage_risks), kind: "forecast", go: () => act.go("materials"),
      sub: "materials projected to run short after purchases", tip: "Materials projected to run out even after today's purchases" }));

  const hist = S.history || [];
  const costTrend = lineChart([{ name: "Total cost (actual)", color: "var(--series-1)", points: hist.map((x) => ({ x: x.day, y: x.total_cost })) }],
    { height: 170, yFmt: (v) => "RM " + num(v / 1000, 0) + "k" });

  const [priority, ...others] = buildAlerts(S, act);
  const rec = S.explanation;
  return [
    h("section", { class: "briefing", "aria-labelledby": "briefing-title" },
      h("div", { class: "briefing-head", "data-level": priority?.kind || "clear" },
        icon(priority ? "alert" : "machines"),
        h("div", { class: "briefing-copy" },
          h("p", { text: dayTxt(H.day) + " · " + (priority ? priority.kind === "critical" ? "Critical alert" : "Warning" : "Factory briefing") }),
          h("h2", { id: "briefing-title", text: priority?.text || "No active alerts" })),
        priority?.go ? h("button", { class: "briefing-action", type: "button", onclick: priority.go, text: priority.label }) : null),
      others.length ? h("ul", { class: "list", "aria-label": "Other active alerts" }, ...others.map((item) =>
        h("li", { class: "alert-row" }, chip(item.kind, item.kind === "critical" ? "Critical" : "Warning"),
          h("span", { class: "txt", text: item.text }),
          item.go ? h("button", { class: "link", type: "button", onclick: item.go, text: item.label }) : null))) : null),
    kpis,
    h("div", { class: "grid g-2" },
      card("Operating cost breakdown", h("span", { class: "kind-legend" }, tag("actual"), h("span", { text: "RM, to date" })), stackedBar(costItems(K.cost))),
      card("Cost trend", "RM at the end of each working day", costTrend || empty("The trend appears after the first working day is completed."))),
    card("Factory status", h("button", { class: "btn sm ghost", type: "button", text: "Machine monitoring →", onclick: () => act.go("machines") }),
        h("div", { class: "stations" }, ...S.stations.map((st) => stationTile(st, act)))),
    card("Today’s plan", h("span", { class: "kind-legend" }, tag(rec && rec.source === "ai" ? "ai" : "planned", rec && rec.source === "ai" ? "AI summary" : "Planner summary")),
      rec ? h("div", { class: "summary" }, h("h3", { text: rec.headline }), h("ul", {}, ...rec.bullets.slice(0, 7).map((b) => h("li", { text: b })))) : empty("No plan yet."),
      S.decisions.length ? h("div", { class: "toolbar", style: { marginTop: "12px", marginBottom: 0 } },
        h("span", { class: "muted small", text: `${S.decisions.length} decision(s) in today's plan.` }),
        h("button", { class: "btn sm", type: "button", text: "Review in AI Planner & Events →", onclick: () => act.go("events") })) : null),
  ];
}

function stationTile(st, act) {
  return h("div", { class: `station${st.bottleneck ? " bottleneck" : ""}`, onclick: () => act.go("machines"), style: { cursor: "pointer" } },
    h("div", { class: "station-top" }, h("span", { class: "station-name", text: `${st.id} ${st.name}` }), chip(st.status)),
    utilBar(st.planned_min, st.capacity_today, st.overtime),
    h("div", { class: "muted small", text: `${mins(st.planned_min)} planned of ${mins(st.capacity_today)}` + (st.overtime ? ` · OT ${st.overtime} min` : "") + (st.bottleneck ? " · bottleneck" : "") }));
}

function buildAlerts(S, act) {
  const rows = [];
  const row = (kind, text, go, label) => ({ kind, text, go, label });
  for (const a of S.approvals.filter((x) => x.status === "pending")) rows.push(row("warning", a.kind === "fact" ? `Held message needs review: ${a.text}` : `Needs approval: ${a.text}`, () => act.openDecisions(), "Review decision"));
  const late = S.orders.filter((o) => o.status === "late");
  if (late.length) rows.push(row("critical", `${late.length} overdue order${late.length === 1 ? "" : "s"}: ${late.slice(0, 4).map((o) => o.id).join(", ")}${late.length > 4 ? "…" : ""}`, () => act.go("production", { filter: "late" }), "View overdue orders"));
  const short = S.materials.filter((m) => m.short_after);
  if (short.length) rows.push(row("warning", `${short.length} material${short.length === 1 ? "" : "s"} projected to run short: ${short.slice(0, 4).map((m) => m.id).join(", ")}`, () => act.go("materials", { only: true }), "Check materials"));
  for (const st of S.stations.filter((x) => x.status !== "UP")) rows.push(row(st.status === "DOWN" ? "critical" : "warning", `${st.id} ${st.name} is ${st.status.toLowerCase()}${st.back_day ? `, full capacity expected day ${st.back_day}` : ""}`, () => act.go("machines"), "Check stations"));
  for (const a of (S.alerts || []).filter((x) => x.kind === "plan_missed").slice(-2)) rows.push(row("critical", a.text));
  if (S.header.ai.enabled && !S.header.ai.available) rows.push(row("warning", "AI message reading is unavailable; the rule-based reader is in use."));
  return rows.sort((a, b) => Number(b.kind === "critical") - Number(a.kind === "critical"));
}

// ======================================================================= 2. Production planning
const RISK_RANK = { late: 0, at_risk: 1, ok: 2 };
const SORTS = {
  risk: (a, b) => RISK_RANK[a.status] - RISK_RANK[b.status] || a.due - b.due || b.penalty - a.penalty,
  due: (a, b) => a.due - b.due, penalty: (a, b) => b.penalty - a.penalty, remaining: (a, b) => b.remaining - a.remaining,
  order: (a, b) => a.id.localeCompare(b.id), product: (a, b) => a.product.localeCompare(b.product), qty: (a, b) => b.qty - a.qty,
  finish: (a, b) => (a.projected ?? 99) - (b.projected ?? 99),
};
export function production(S, ui, act) {
  const st = ui.production;
  const q = (st.q || "").toLowerCase();
  const rows = S.orders.filter((o) => (st.filter === "all" || (st.filter === "rush" ? o.rush : o.status === st.filter)) &&
    (!q || `${o.id} ${o.product} ${o.product_name}`.toLowerCase().includes(q))).sort(SORTS[st.sort] || SORTS.risk);
  const count = (f) => S.orders.filter((o) => (f === "all" ? true : f === "rush" ? o.rush : o.status === f)).length;
  const seg = h("div", { class: "seg", role: "group", "aria-label": "Filter orders" }, ...[["all", "All"], ["late", "Late"], ["at_risk", "At risk"], ["ok", "On track"], ["rush", "Rush"]]
    .map(([k, l]) => h("button", { type: "button", "aria-pressed": String(st.filter === k), text: `${l} (${count(k)})`, onclick: () => act.set("production", { filter: k }) })));
  const search = h("input", { type: "search", placeholder: "Search order or product", value: st.q || "", "aria-label": "Search orders",
    oninput: (e) => act.set("production", { q: e.target.value }, true) });
  const th = (label, key, cls) => h("th", { class: `${cls || ""} ${key ? "sortable" : ""}`, onclick: key ? () => act.set("production", { sort: key }) : null,
    "aria-sort": st.sort === key ? "descending" : null, text: label + (st.sort === key ? " ▾" : "") });
  const table = h("table", { class: "t" },
    h("thead", {}, h("tr", {}, th("Risk", "risk"), th("Order", "order"), th("Product", "product"), th("Qty", "qty", "num"), th("Remaining", "remaining", "num"),
      th("Due", "due"), th("Late penalty", "penalty", "num"), th("Work in progress by station"), th("Projected finish", "finish"), th("Planned today"), th("Why"))),
    h("tbody", {}, ...(rows.length ? rows.map((o) => h("tr", {},
      h("td", {}, chip(o.status)), h("td", { class: "nowrap" }, h("strong", { text: o.id }), " ", o.rush ? h("span", { class: "tag", text: "Rush" }) : null),
      h("td", { "data-tip": o.product_name, text: o.product }), h("td", { class: "num", text: num(o.qty) }), h("td", { class: "num", text: num(o.remaining) }),
      h("td", { class: "nowrap", text: o.days_left < 0 ? `Day ${o.due} · ${-o.days_left} d overdue` : `Day ${o.due} · ${o.days_left} d left` }),
      h("td", { class: "num", text: `${rm(o.penalty)}/day` }), h("td", {}, routeBars(o.progress, o.qty)),
      h("td", { class: "nowrap", text: isNum(o.projected) ? `Day ${o.projected}` : "Not within scenario" }),
      h("td", { class: "small", style: { minWidth: "150px" }, text: o.today.length ? o.today.map((r) => `${r.station} ${num(r.expected)}`).join(", ") : "—" }),
      h("td", { class: "why small", text: o.reason || (o.status === "late" ? "Past due date" : "") })))
      : [h("tr", {}, h("td", { colspan: 11 }, empty("No orders match this filter.")))])));

  const bottlenecks = S.stations.filter((x) => x.bottleneck);
  const unfinished = S.orders.filter((o) => !isNum(o.projected));
  const dr = S.dryrun;
  const issues = [];
  for (const b of bottlenecks) issues.push(h("li", { class: "alert-row" }, chip("warning", "Bottleneck"), h("span", { class: "txt", text: `${b.id} ${b.name}: ${mins(b.planned_min)} planned, no spare capacity today${b.overtime ? ` (with ${b.overtime} min overtime)` : ""}.` })));
  if (unfinished.length) issues.push(h("li", { class: "alert-row" }, chip("critical", "Incomplete"), h("span", { class: "txt", text: `${unfinished.length} order(s) not projected to finish within the scenario: ${unfinished.slice(0, 6).map((o) => o.id).join(", ")}.` })));
  if (dr && dr.ok && dr.n_differences) issues.push(h("li", { class: "alert-row" }, chip("warning", "Conflict"), h("span", { class: "txt", text: `The simulator dry run differs from the plan on ${dr.n_differences} run(s) (see AI Planner & Events).` })));
  return [
    card("Job order queue", `${rows.length} of ${S.orders.length} open orders`, h("div", { class: "toolbar" }, search, seg,
      h("label", { class: "muted small" }, "Sort ", h("select", { onchange: (e) => act.set("production", { sort: e.target.value }) },
        ...[["risk", "Delivery risk"], ["due", "Due day"], ["penalty", "Late penalty"], ["remaining", "Remaining units"]].map(([k, l]) => h("option", { value: k, selected: st.sort === k, text: l }))))),
      h("div", { class: "table-wrap" }, table)),
    card(`Station schedule for day ${S.header.day}`, h("span", { class: "kind-legend" }, tag("planned"), h("span", { text: "Runs execute in station order; units flow downstream the same day" })), gantt(S.stations)),
    card("Bottlenecks and scheduling issues", null, issues.length ? h("ul", { class: "list" }, ...issues) : empty("No bottlenecks or conflicts in today's plan.")),
  ];
}

// ======================================================================= 3. Material & inventory
export function materials(S, ui, act) {
  const st = ui.materials;
  const q = (st.q || "").toLowerCase();
  const rows = S.materials.filter((m) => (!st.only || m.short_after || m.buys.length || m.on_order.some((p) => p.delayed) || m.phase_out) &&
    (!q || `${m.id} ${m.name}`.toLowerCase().includes(q)));
  const tbody = h("tbody");
  for (const m of rows) {
    const risk = m.short_after ? chip("critical", m.short_after[0] === m.short_after[1] ? `Short day ${m.short_after[0]}` : `Short days ${m.short_after[0]}–${m.short_after[1]}`)
      : m.first_short !== null ? chip("good", "Fixed by today's buys") : chip("good", "Covered");
    const open = st.open === m.id;
    tbody.append(h("tr", { class: `row-click${open ? " open" : ""}`, onclick: () => act.set("materials", { open: open ? null : m.id }), "aria-expanded": String(open) },
      h("td", {}, h("strong", { text: m.id }), h("div", { class: "muted small", text: m.name }), m.phase_out ? h("span", { class: "tag", text: "Phasing out (ECN)" }) : null),
      h("td", { class: "num", text: units(m.stock) }), h("td", { class: "num", text: `${num(m.need_known)} + ${num(m.need_forecast)}` }),
      h("td", { class: "num", text: units(m.incoming) }), h("td", { class: "num", text: `${num(m.min_balance)} / ${num(m.end_balance)}` }),
      h("td", {}, risk), h("td", { class: "small" }, m.buys.length ? m.buys.map((b) => h("div", { text: `${b.expedite ? "Expedite" : "Buy"} ${num(b.qty)} · ${b.supplier} → day ${b.arrival}` })) : "—")));
    if (open) tbody.append(h("tr", {}, h("td", { colspan: 7 }, materialDetail(m))));
  }
  if (!rows.length) tbody.append(h("tr", {}, h("td", { colspan: 7 }, empty("No materials match. Clear the filter to see all materials."))));
  const search = h("input", { type: "search", placeholder: "Search code or name", value: st.q || "", "aria-label": "Search materials", oninput: (e) => act.set("materials", { q: e.target.value }, true) });
  return [card("Material & inventory", h("span", { class: "kind-legend" }, tag("actual", "Stock: actual"), tag("forecast", "Demand & balance: forecast")),
    h("div", { class: "toolbar" }, search, h("label", { class: "small" }, h("input", { type: "checkbox", checked: st.only, onchange: (e) => act.set("materials", { only: e.target.checked }) }), " Only shortage risks, purchases and delays"),
      h("span", { class: "muted small", text: "Click a row for the projection, suppliers and the reason for each purchase." })),
    h("div", { class: "table-wrap" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ...["Material", "Current stock", "Demand (orders + forecast)", "Incoming (on order)", "Projected balance (min / end)", "Shortage risk", "Purchase decision"].map((c, i) => h("th", { class: i && i < 5 ? "num" : "", text: c })))), tbody)))];
}

function materialDetail(m) {
  const po = m.on_order.length ? h("table", { class: "t" }, h("thead", {}, h("tr", {}, ...["PO", "Supplier", "Quantity", "Promised arrival", "Estimated arrival"].map((c) => h("th", { text: c })))),
    h("tbody", {}, ...m.on_order.map((p) => h("tr", {}, h("td", { text: p.id }), h("td", { text: p.supplier }), h("td", { class: "num", text: num(p.qty) }), h("td", { text: `Day ${p.promised}` }),
      h("td", {}, `Day ${p.expected} `, p.delayed ? chip("warning", `${p.expected - p.promised} d late (from messages)`) : chip("good", "On time")))))) : empty("No open purchase orders.");
  const sup = m.suppliers.length ? h("table", { class: "t" }, h("thead", {}, h("tr", {}, ...["Supplier", "Lead time", "MOQ", "Order multiple", "Unit price"].map((c) => h("th", { text: c })))),
    h("tbody", {}, ...m.suppliers.map((o) => h("tr", {}, h("td", { text: o.supplier }), h("td", { text: `${o.lead_days} working days` }), h("td", { class: "num", text: num(o.moq) }),
      h("td", { class: "num", text: num(o.multiple) }), h("td", { class: "num", text: `RM ${num(o.unit_price, 2)}` }))))) : empty("No supplier options.");
  const reasons = m.reasons.length ? h("ul", { class: "list" }, ...m.reasons.map((r) => h("li", { class: "alert-row" }, chip(r.expedite ? "warning" : "info", r.expedite ? "Expedite" : "Purchase"),
    h("span", { class: "txt", text: r.text }), h("span", { class: "small muted nowrap", text: `Est. RM ${num(r.est_cost)}` })))) : h("p", { class: "muted small", text: "No purchase today: stock and open orders cover the projected need." });
  return h("div", { class: "detail" },
    h("div", { class: "grid g-2" },
      h("div", {}, h("h4", { text: "Projected stock (units)" }), projection(m.level) || empty("No projection available.")),
      h("div", { class: "grid" }, h("div", {}, h("h4", { text: "Purchasing recommendation" }), reasons),
        h("div", {}, h("h4", { text: "Affected orders" }), h("p", { class: "small", text: m.used_by.length ? m.used_by.join(", ") : "No open orders use this material." })))),
    h("div", { class: "grid g-2" }, h("div", {}, h("h4", { text: "Incoming: promised vs estimated arrival" }), po), h("div", {}, h("h4", { text: "Supplier options" }), sup)));
}

// ======================================================================= 4. Machine monitoring
export function machines(S) {
  const cards = S.stations.map((st) => h("div", { class: `station${st.bottleneck ? " bottleneck" : ""}` },
    h("div", { class: "station-top" }, h("span", { class: "station-name", text: `${st.id} ${st.name}` }), chip(st.status)),
    utilBar(st.planned_min, st.capacity_today, st.overtime),
    h("div", { class: "metrics" },
      metric("Available today", mins(st.capacity_today), st.status !== "UP" ? "Estimated: the exact loss comes from messages" : "Nominal capacity"),
      metric("Planned", `${mins(st.planned_min)}${isNum(st.utilization) ? ` (${st.utilization}%)` : ""}`, "Today's plan"),
      metric("Remaining", mins(st.left_today)), metric("Overtime", st.overtime ? mins(st.overtime) : "None", "RM 3 per minute, max 120 min"),
      metric("Setups planned", `${st.setups_planned} × ${st.setup_min} min`, "Setup time is charged when the product changes"), metric("Nominal capacity", mins(st.nominal))),
    h("div", {}, h("div", { class: "muted small", text: "Available capacity, next 7 days (today from the factory; later days estimated from messages)" }), capacityStrip(st.strip)),
    h("div", { class: "small" }, st.back_day ? `Full capacity again: day ${st.back_day}${st.estimate && st.estimate !== "confirmed" ? " (estimate)" : ""}` : st.status !== "UP" ? "Return to service: not known yet" : "No capacity loss expected"),
    h("div", { class: "small muted" }, tag("actual"), " ", st.actual ? `Day ${st.actual.day} executed: ${mins(st.actual.used)} used of ${mins(st.actual.capacity)}` : "Executed minutes are reported only with the manual clock")));
  const workload = barChart(S.stations.map((st) => ({ label: st.id, y: st.planned_min, color: st.bottleneck ? "var(--warning)" : null,
    tip: `${st.id}: ${num(st.planned_min)} min planned of ${num(st.capacity_today + st.overtime)} available` })), { height: 220, width: 1180, yFmt: (v) => num(v), xLabel: "minutes planned today" });
  return [h("div", { class: "kind-legend" }, tag("planned"), h("span", { text: "today's plan · " }), tag("ai"), h("span", { text: "capacity loss read from messages · " }), tag("actual"), h("span", { text: "executed results" })),
    h("div", { class: "stations" }, ...cards),
    card("Station workload today", "planned minutes; amber = no spare capacity", workload)];
}
const metric = (k, v, tip) => h("div", { class: "metric", "data-tip": tip }, h("div", { class: "k", text: k }), h("div", { class: "v", text: v }));

// ======================================================================= 5. AI planner & events
const CATS = {
  breakdown: "Breakdown", supplier_delay: "Supplier delay", ecn: "Engineering change (ECN)", quality_hold: "Quality hold", yield_drop: "Yield drop",
  order_change: "Customer message", other: "Other", new: "New order", rush: "Rush order", changed: "Order changed", cancelled: "Cancellation",
};
export function events(S, ui, act) {
  const st = ui.events;
  const items = [
    ...S.changes.map((c) => ({ type: "msg", cat: c.category || "other", day: c.day, c })),
    ...S.order_changes.map((c) => ({ type: "order", cat: c.kind, day: c.day, c })),
  ];
  const cats = [...new Set(items.map((i) => i.cat))];
  const shown = items.filter((i) => st.cat === "all" || i.cat === st.cat).sort((a, b) => b.day - a.day);
  const byDay = {};
  for (const i of shown) (byDay[i.day] = byDay[i.day] || []).push(i);
  const timeline = h("div", { class: "timeline" });
  for (const d of Object.keys(byDay).sort((a, b) => b - a)) {
    timeline.append(h("div", { class: "day-label", text: `Day ${d}` }), ...byDay[d].map((i) => (i.type === "msg" ? msgCard(i.c, act) : orderCard(i.c))));
  }
  const approver = act.role === "approver";
  const dr = S.dryrun;
  return [h("div", { class: "grid g-1-2" },
    h("div", { class: "grid" }, planPanel(S, act, approver), dryRunPanel(dr, act, approver), comparePanel(S, act)),
    card("Event timeline", "inbox messages and order-book changes; message text is untrusted data",
      h("div", { class: "toolbar" }, h("div", { class: "seg", role: "group", "aria-label": "Filter events" },
        ...[["all", "All"], ...cats.map((c) => [c, CATS[c] || c])].map(([k, l]) => h("button", { type: "button", "aria-pressed": String(st.cat === k), text: l, onclick: () => act.set("events", { cat: k }) })))),
      shown.length ? timeline : empty("No events yet today.")))];
}

function planPanel(S, act, approver) {
  const H = S.header, rec = S.explanation;
  const state = H.committed ? `Plan v${H.committed.version || "?"} committed${H.committed.note ? ` (${H.committed.note})` : ""}`
    : (H.require_approval && S.pending && !H.approved) ? `Draft v${H.version} is waiting for approval` : `Draft v${H.version}`;
  return card("Today's plan", state,
    rec ? h("div", { class: "summary" }, h("div", { class: "kind-legend", style: { marginBottom: "6px" } }, tag(rec.source === "ai" ? "ai" : "planned", rec.source === "ai" ? "AI summary (numbers checked)" : "Planner summary")),
      h("h3", { text: rec.headline }), h("ul", {}, ...rec.bullets.map((b) => h("li", { text: b })))) : empty("No plan yet."),
    h("h4", { style: { margin: "14px 0 6px" }, text: `Decisions requiring review (${S.pending})` }),
    decisionList(S, act, approver),
    H.approved && !H.committed ? h("p", { class: "small", text: "✓ All decisions approved for today." }) : null);
}

// Shared by the AI Planner page and the Overview pop-up.
export function decisionList(S, act, approver) {
  const H = S.header, locked = !!H.committed;
  const rows = S.approvals.map((a) => {
    let badge, buttons = null;
    if (a.kind === "decision") {
      badge = a.status === "approved" ? chip("good", "Approved") : chip("warning", { expedite: "Expedite", overtime: "Overtime", purchases: "Purchases" }[a.type] || "Decision");
      if (approver && !locked && a.status !== "approved") buttons = h("span", { class: "actions" },
        h("button", { class: "btn sm approve", type: "button", text: "Approve", onclick: () => act.decide(a.id, "approve") }),
        h("button", { class: "btn sm danger", type: "button", text: "Reject", "data-tip": a.reject_effect, onclick: () => act.decide(a.id, "reject") }));
    } else if (a.kind === "fact") {
      badge = chip("warning", "Held message");
      if (approver) buttons = h("span", { class: "actions" },
        h("button", { class: "btn sm", type: "button", text: "Apply fact", "data-tip": "Use this message's facts in the plan", onclick: () => act.fact(a.msg_id, "approve") }),
        h("button", { class: "btn sm danger", type: "button", text: "Reject", "data-tip": "Discard the message; the plan does not use it", onclick: () => act.fact(a.msg_id, "reject") }));
    } else {
      badge = chip("info", "Check");
    }
    return h("li", { class: "alert-row decision" }, badge,
      h("span", { class: "txt" }, h("span", { text: a.text }), a.kind === "decision" && a.status !== "approved" && a.reject_effect ? h("span", { class: "muted small block", text: `Reject: ${a.reject_effect}.` }) : null),
      buttons);
  });
  const rejected = (S.rejected || []).map((r) => h("li", { class: "alert-row decision" }, chip("unavailable", "Rejected"),
    h("span", { class: "txt" }, h("span", { text: r.text }), h("span", { class: "muted small block", text: r.reject_effect ? `${r.reject_effect}.` : "" })),
    approver && !locked ? h("span", { class: "actions" }, h("button", { class: "btn sm", type: "button", text: "Undo", "data-tip": "Put this decision back into today's plan", onclick: () => act.decide(r.id, "restore") })) : null));
  const pendingDecisions = S.approvals.filter((a) => a.kind === "decision" && a.status === "pending").length;
  return h("div", { class: "grid", style: { gap: "10px" } },
    rows.length ? h("ul", { class: "list" }, ...rows) : h("p", { class: "muted small", text: "Nothing needs a human decision right now." }),
    rejected.length ? h("div", {}, h("div", { class: "muted small", style: { margin: "4px 0 6px" }, text: "Rejected today (removed from the plan)" }), h("ul", { class: "list" }, ...rejected)) : null,
    approver && !locked && pendingDecisions ? h("div", { class: "toolbar", style: { margin: 0 } },
      h("button", { class: "btn approve", type: "button", text: `Approve all (${pendingDecisions})`, onclick: act.approve }),
      h("span", { class: "muted small", text: H.require_approval ? "The plan is held until every decision is approved or rejected." : "Auto-commit is on: approval is advisory in this run." })) : null,
    locked && pendingDecisions ? h("p", { class: "muted small", text: "Today's plan is already committed; these decisions can no longer be changed." }) : null);
}

function dryRunPanel(dr, act, approver) {
  const body = !dr ? h("p", { class: "muted small", text: "Run the simulator's dry run to check today's draft before it is committed. Nothing is submitted." })
    : !dr.ok ? h("p", { class: "error", text: `Dry run rejected: ${dr.error}` })
      : h("div", { class: "grid", style: { gap: "8px" } },
        h("div", {}, dr.n_differences ? chip("warning", `${dr.n_differences} difference(s)`) : chip("good", "Matches the plan"), " ",
          h("span", { class: "small muted", text: `v${dr.version} · checked ${new Date(dr.ts * 1000).toLocaleTimeString()}` })),
        dr.n_differences ? h("table", { class: "t" }, h("thead", {}, h("tr", {}, ...["Order", "Station", "Planned", "Simulated"].map((c) => h("th", { text: c })))),
          h("tbody", {}, ...dr.differences.slice(0, 8).map((d) => h("tr", {}, h("td", { text: d.order }), h("td", { text: d.station }), h("td", { class: "num", text: num(d.planned) }), h("td", { class: "num", text: num(d.simulated) }))))) : null,
        dr.n_differences ? h("p", { class: "muted small", text: "Small differences are usually spare-capacity runs the plan adds only if a station has time left." }) : null,
        dr.warnings.length ? h("p", { class: "small", text: `Warnings: ${dr.warnings.join("; ")}` }) : null);
  return card("Dry-run validation", null, body,
    approver ? h("div", { class: "toolbar", style: { marginTop: "10px", marginBottom: 0 } }, h("button", { class: "btn", type: "button", text: "Validate with dry run", onclick: act.dryRun })) : null);
}

function comparePanel(S, act) {
  const vs = S.versions, ui = act.ui.events;
  if (vs.length < 2) return card("Before / after", null, h("p", { class: "muted small", text: vs.length ? `v${vs[0].n} is the first plan of the day; changes appear here after the next replan.` : "No plan yet." }));
  const a = vs.find((v) => v.n === ui.a) ? ui.a : vs[vs.length - 2].n, b = vs.find((v) => v.n === ui.b) ? ui.b : vs[vs.length - 1].n;
  const sel = (val, key) => h("select", { "aria-label": key === "a" ? "Before version" : "After version", onchange: (e) => act.compare({ [key]: Number(e.target.value) }) },
    ...vs.map((v) => h("option", { value: v.n, selected: v.n === val, text: `v${v.n} · ${v.triggers.join(", ").replace(/_/g, " ")}` })));
  const d = act.diffFor(a, b);
  const body = !d ? h("p", { class: "muted small", text: "Loading comparison…" }) : d.first ? h("p", { class: "muted small", text: "First plan of the day." }) : h("div", { class: "grid", style: { gap: "8px" } },
    h("div", {}, h("strong", { text: "Projected late penalty " }), `${rm(d.projected_penalty[0])} → ${rm(d.projected_penalty[1])}`, " ", tag("forecast")),
    d.newly_at_risk.length ? h("div", {}, chip("warning", "Newly at risk"), " ", d.newly_at_risk.join(", ")) : null,
    d.no_longer_at_risk.length ? h("div", {}, chip("good", "Back on track"), " ", d.no_longer_at_risk.join(", ")) : null,
    Object.keys(d.overtime).length ? h("div", { class: "small", text: "Overtime: " + Object.entries(d.overtime).map(([k, [x, y]]) => `${k} ${x} → ${y} min`).join(", ") }) : null,
    d.purchases.length ? h("div", { class: "small", text: "Purchases: " + d.purchases.slice(0, 6).map((p) => `${p.material} ${num(p.before)} → ${num(p.after)}${p.expedite ? " (expedite)" : ""}`).join("; ") }) : null,
    d.runs.length ? h("div", { class: "small", text: `Production runs changed (${d.runs.length}): ` + d.runs.slice(0, 6).map((r) => `${r.station} ${r.order} ${num(r.before)} → ${num(r.after)}`).join("; ") }) : null,
    !d.runs.length && !d.purchases.length && !Object.keys(d.overtime).length ? h("p", { class: "muted small", text: "No change to runs, purchases or overtime." }) : null);
  return card("Before / after", h("span", { class: "nowrap" }, sel(a, "a"), " → ", sel(b, "b")), body);
}

function msgCard(c, act) {
  const unconfirmed = c.certainty && c.certainty !== "confirmed";
  const action = c.status === "held" ? "Review the message: apply it only if it is genuine." : c.status === "unusable" ? "Check the message and enter the facts manually if needed."
    : c.flags.some((f) => f.startsWith("Needs")) ? c.flags.find((f) => f.startsWith("Needs")).replace("Needs human review: ", "Review: ")
      : unconfirmed ? "Confirm the estimate with the sender; the plan already includes a safety margin." : c.status === "info" ? "No action: the order book is already updated." : "No action needed: applied to the plan automatically.";
  return h("article", { class: "event" },
    h("div", { class: "event-head" }, h("span", { class: "cat", text: CATS[c.category] || c.category || "Message" }), chip(c.status),
      c.source ? tag(c.source === "llm" ? "ai" : "planned", c.source === "llm" ? "Read by AI" : "Read by rules") : null,
      unconfirmed ? chip("warning", c.certainty === "vague" ? "Unconfirmed: vague" : "Unconfirmed estimate") : null,
      c.provisional ? chip("info", "AI review pending") : null, c.suspicious ? chip("critical", "Possible manipulation") : null,
      h("span", { class: "muted small", text: `${c.id} · ${c.sender || "unknown"} · ${c.channel || ""}` })),
    h("div", { class: "event-body" },
      h("span", { class: "k", text: "What happened" }), h("div", {}, c.summary && c.status !== "held" ? h("div", { text: c.summary }) : null, h("div", { class: "quote small", text: c.text })),
      h("span", { class: "k", text: "What is affected" }), h("div", { class: "small", text: c.affected && c.affected.length ? c.affected.join(" · ") : c.status === "held" ? "Nothing yet: not used in the plan" : "—" }),
      h("span", { class: "k", text: "What changed" }), h("div", { class: "small", text: c.effect || "—" }),
      h("span", { class: "k", text: "Recommended action" }), h("div", { class: "small", text: action })));
}

function orderCard(c) {
  let what = `${num(c.qty)} × ${c.product}, due day ${c.due}`;
  if (c.changes) what += " · " + Object.entries(c.changes).map(([k, [a, b]]) => `${k === "qty" ? "quantity" : "due day"} ${a} → ${b}`).join(", ");
  if (c.kind === "new" || c.kind === "rush") what += ` · ${rm(c.penalty)}/day if late`;
  const action = c.kind === "cancelled" ? "No action: capacity and material go to other orders." : /late/.test(c.effect || "") ? "Consider priorities or overtime; see the job order queue." : "No action needed.";
  return h("article", { class: "event" },
    h("div", { class: "event-head" }, h("span", { class: "cat", text: CATS[c.kind] || c.kind }), chip(c.kind === "rush" || c.kind === "cancelled" ? "warning" : "info", c.order), tag("actual", "Order book")),
    h("div", { class: "event-body" },
      h("span", { class: "k", text: "What happened" }), h("div", { class: "small", text: what }),
      h("span", { class: "k", text: "What changed" }), h("div", { class: "small", text: c.effect || "—" }),
      h("span", { class: "k", text: "Recommended action" }), h("div", { class: "small", text: action })));
}

// ======================================================================= 6. Reports & analytics
export function reports(S) {
  const K = S.kpis, hist = S.history || [], base = S.baseline;
  const day = (k) => hist.map((x) => ({ x: x.day, y: x[k] }));
  const trendCost = lineChart([{ name: "Total cost", color: "var(--series-1)", points: day("total_cost") }], { yFmt: (v) => "RM " + num(v / 1000, 0) + "k" });
  const trendOt = lineChart([{ name: "On-time delivery", color: "var(--series-1)", points: day("on_time_pct") }], { yFmt: (v) => num(v) + "%", yMin: 0 });
  const trendDone = lineChart([{ name: "Completed orders", color: "var(--series-1)", points: day("orders_done") }], { yFmt: (v) => num(v), integer: true });
  const trendShort = lineChart([{ name: "Shortage events", color: "var(--series-1)", points: day("shortage_events") }], { yFmt: (v) => num(v), integer: true });
  const lat = (S.metrics || []).slice(-60);
  const latChart = barChart(lat.map((m, i) => ({ label: `D${m.day}`, y: m.latency_ms, tip: `Day ${m.day}, ${m.triggers.join(", ").replace(/_/g, " ")}: ${num(m.latency_ms)} ms` })),
    { yFmt: (v) => num(v) + " ms", target: 2000, targetLabel: "Target 2,000 ms", xLabel: "replans (latest 60)" });
  const noHist = "History builds up as working days are completed.";
  const L = S.header.latency || {};
  return [
    h("div", { class: "kpis" },
      kpiCard({ label: "Total cost", value: rm(K.total_cost), kind: "actual", sub: K.scenario ? `Scenario ${K.scenario}` : "" }),
      kpiCard({ label: "On-time delivery", value: pct(K.on_time_pct), kind: "actual", sub: `${num(K.orders_done)} completed` }),
      kpiCard({ label: "Late days", value: num(K.late_days), kind: "actual", sub: "summed over completed orders" }),
      kpiCard({ label: "Shortage events", value: num(K.shortage_events), kind: "actual", sub: "runs cut for missing material" }),
      kpiCard({ label: "Replan time (95th percentile)", value: isNum(L.p95) ? `${num(L.p95)} ms` : NA, sub: isNum(L.replans) ? `${L.within_target}/${L.replans} within 2 s target` : "" })),
    h("div", { class: "grid g-2" },
      card("Cost breakdown", h("span", { class: "kind-legend" }, tag("actual"), h("span", { text: "RM, to date" })), stackedBar(costItems(K.cost))),
      card("Replanning time", "milliseconds from event to new plan", latChart || empty("No replans yet."))),
    h("div", { class: "grid g-2" }, card("Total cost by day", "RM, actual", trendCost || empty(noHist)), card("On-time delivery by day", "% of orders, actual", trendOt || empty(noHist))),
    h("div", { class: "grid g-2" }, card("Completed orders by day", "count, actual", trendDone || empty(noHist)), card("Shortage events by day", "cumulative, actual", trendShort || empty(noHist))),
    card("Comparison with the baseline client", base ? `from the last offline evaluation (${base.source}), scenario ${base.scenario}` : null,
      base ? baselineTable(base) : empty("No baseline result for this scenario yet. Run `python -m planner.benchmark` or `planner.evaluate` to add one.")),
  ];
}

function baselineTable(base) {
  const b = base.baseline, p = base.planner;
  const rowsDef = [["Total cost", rm(b.total_cost), rm(p.total_cost), b.total_cost ? `${num(100 * (1 - p.total_cost / b.total_cost))}% lower` : NA],
    ["On-time delivery", pct(b.on_time_pct), pct(p.on_time_pct), isNum(b.on_time_pct) ? `${p.on_time_pct >= b.on_time_pct ? "+" : ""}${num(p.on_time_pct - b.on_time_pct, 1)} points` : NA],
    ["Completed orders", num(b.orders_done), num(p.orders_done), ""], ["Late days", num(b.late_days), num(p.late_days), ""],
    ["Shortage events", num(b.shortage_events), num(p.shortage_events), ""],
    ...COST_CATS.map(([k, label]) => [`  ${label}`, rm(b.cost[k]), rm(p.cost[k]), ""])];
  return h("div", { class: "table-wrap" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, ...["Measure", "Baseline client", "Kenari Planner", "Difference"].map((c, i) => h("th", { class: i ? "num" : "", text: c })))),
    h("tbody", {}, ...rowsDef.map(([a, x, y, d]) => h("tr", {}, h("td", { text: a }), h("td", { class: "num", text: x }), h("td", { class: "num", text: y }), h("td", { class: "num", text: d }))))));
}
