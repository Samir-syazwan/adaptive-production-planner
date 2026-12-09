"use strict";
// Kenari planner dashboard. All server data is rendered with textContent / SVG attributes (never innerHTML).
(() => {
  const $ = (id) => document.getElementById(id);
  const SVGNS = "http://www.w3.org/2000/svg";
  let S = null, me = null, fetchedAt = 0, orderFilter = "all", es = null, pollTimer = null, loading = false, pendingSeq = null;

  // ---------------------------------------------------------------- helpers
  function h(tag, props, ...kids) {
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
  function s(tag, attrs, ...kids) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    kids.flat().forEach((k) => k && el.append(k));
    return el;
  }
  const rm = (n) => "RM " + Math.round(n || 0).toLocaleString("en-MY");
  const fmt = (n) => (n === null || n === undefined ? "–" : Math.round(n).toLocaleString("en-MY"));
  function chip(kind, icon, label) { return h("span", { class: "chip " + kind }, h("span", { class: "icon", "aria-hidden": "true", text: icon }), label); }
  const STATION = { UP: ["good", "✓", "Up"], DEGRADED: ["warning", "◐", "Degraded"], DOWN: ["critical", "✕", "Down"] };
  const ORDER = { late: ["critical", "✕", "Late"], at_risk: ["serious", "!", "At risk"], ok: ["good", "✓", "On track"] };
  const FACT = { applied: ["good", "✓", "Applied"], approved: ["good", "✓", "Approved"], held: ["warning", "⏸", "Held for approval"],
                 info: ["", "i", "Info only"], unusable: ["critical", "✕", "Needs review"], rejected: ["critical", "✕", "Rejected"] };
  const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

  async function api(path, opts = {}) {
    const init = { credentials: "same-origin", headers: {} };
    if (opts.method === "POST") {
      init.method = "POST";
      init.headers["Content-Type"] = "application/json";
      init.headers["X-Requested-With"] = "planner";
      init.body = JSON.stringify(opts.body || {});
    }
    const r = await fetch(path, init);
    if (r.status === 401) { showLogin(); throw new Error("unauthorised"); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  }

  // tooltip: any element with data-tip
  const tip = $("tooltip");
  document.addEventListener("mousemove", (e) => {
    const t = e.target.closest && e.target.closest("[data-tip]");
    if (!t) { tip.classList.add("hidden"); return; }
    tip.textContent = t.getAttribute("data-tip");
    tip.classList.remove("hidden");
    const x = Math.min(e.clientX + 12, window.innerWidth - tip.offsetWidth - 8);
    tip.style.left = x + "px";
    tip.style.top = (e.clientY + 14) + "px";
  });

  // ---------------------------------------------------------------- auth
  function showLogin() { $("app").classList.add("hidden"); $("login").classList.remove("hidden"); if (es) es.close(); }
  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("login-error").textContent = "";
    try {
      me = await api("/api/login", { method: "POST", body: { token: $("token").value } });
      $("token").value = "";
      start();
    } catch (err) { $("login-error").textContent = err.message; }
  });
  $("btn-logout").addEventListener("click", async () => { await api("/api/logout", { method: "POST" }); me = null; showLogin(); });
  $("btn-replan").addEventListener("click", () => api("/api/replan", { method: "POST" }));

  async function boot() {
    try { me = await api("/api/me"); start(); } catch (e) { showLogin(); }
  }

  function start() {
    $("login").classList.add("hidden");
    $("app").classList.remove("hidden");
    $("who").textContent = `${me.user} (${me.role})`;
    document.body.classList.toggle("viewer", me.role !== "approver");
    document.querySelectorAll(".approver-only").forEach((b) => b.classList.toggle("hidden", me.role !== "approver"));
    load();
    connect();
  }

  function connect() {
    if (es) es.close();
    es = new EventSource("/api/stream");
    es.addEventListener("update", (e) => {
      setConn(true);
      const d = JSON.parse(e.data);
      if (!S || d.seq !== S.seq) load(d.seq);
    });
    es.onerror = () => { setConn(false); };
    clearInterval(pollTimer);
    pollTimer = setInterval(() => { if (!es || es.readyState !== 1) load(); }, 5000); // fallback polling
  }
  function setConn(ok) { const c = $("conn"); c.className = "conn " + (ok ? "ok" : "bad"); c.textContent = ok ? "Live" : "Reconnecting"; }

  async function load(seq) {
    if (loading) { pendingSeq = seq || -1; return; }
    loading = true;
    try {
      S = await api("/api/state");
      fetchedAt = performance.now();
      render();
    } catch (e) { /* shown via connection state */ }
    loading = false;
    if (pendingSeq !== null) { const p = pendingSeq; pendingSeq = null; if (!S || p !== S.seq) load(p); }
  }

  // ---------------------------------------------------------------- render
  function render() {
    if (!S || !S.ready) { clear($("kpis")).append(h("span", { class: "muted", text: "Waiting for the first plan…" })); return; }
    renderHeader(); renderApprovals(); renderExplain(); renderChanges(); renderStations(); renderOrders(); renderStationPlan(); renderMaterials();
    $("foot").textContent = `Plan rule: ${S.header.rule} · updated ${new Date(S.generated * 1000).toLocaleTimeString()}` +
      (S.alerts.length ? ` · last alert: ${S.alerts[S.alerts.length - 1].text}` : "");
  }

  function kpi(label, value, tipText) { return h("div", { class: "kpi", "data-tip": tipText }, h("span", { class: "label", text: label }), h("span", { class: "value", text: value })); }

  function clockText() {
    const c = S.header.clock || {};
    if (S.header.finished) return "Scenario finished";
    if (c.mode !== "auto") return "Manual clock";
    if (c.paused) return "Auto · paused";
    const left = Math.max(0, (c.seconds_left_in_day || 0) - (performance.now() - fetchedAt) / 1000);
    return `Auto · ${left.toFixed(left < 10 ? 1 : 0)} s left`;
  }

  function planState() {
    const H = S.header;
    if (H.committed) return `v${H.committed.version || "?"} committed ✓` + (H.committed.note ? ` (${H.committed.note})` : "") + (H.advisory ? ` · v${H.version} shows later news` : "");
    if (H.require_approval && S.approvals.length && !H.approved) return `Draft v${H.version} · awaiting approval`;
    return `Draft v${H.version}`;
  }

  function renderHeader() {
    const H = S.header, L = H.latency || {};
    const ai = H.ai.enabled ? (H.ai.available ? `On (${H.ai.model})` : "Off: rule extractor") : "Disabled";
    clear($("kpis")).append(
      kpi("Day", `${H.day} / ${H.last_day}${H.date ? " · " + H.date : ""}`, "Planning day and calendar date"),
      h("div", { class: "kpi", id: "kpi-clock", "data-tip": "The day's plan is committed shortly before the day ends; later news still updates the draft" },
        h("span", { class: "label", text: "Clock" }), h("span", { class: "value", text: clockText() })),
      kpi("Plan", planState(), `Triggered by: ${H.triggers.join(", ")}`),
      kpi("Cost so far", rm(H.cost_so_far), "Total cost reported by the simulator"),
      kpi("Projected late penalty", rm(H.projected_penalty), "Forecast to the end of the scenario for known orders"),
      kpi("Replan time p95", L.p95 !== undefined ? `${fmt(L.p95)} ms` : "–", `Target ${L.target_ms} ms · ${L.within_target}/${L.replans} replans within target`),
      kpi("AI extraction", ai, H.ai.reason || "Messages are read by the AI; rules take over when it is unavailable"));
  }
  setInterval(() => { const el = $("kpi-clock"); if (S && S.ready && el) el.lastChild.textContent = clockText(); }, 250);

  function renderApprovals() {
    const box = $("approvals");
    const items = S.approvals;
    clear(box).classList.toggle("hidden", !items.length && !S.warnings.length);
    if (!items.length && !S.warnings.length) return;
    const approver = me.role === "approver";
    box.append(h("h2", { text: items.length ? `Needs a human decision (${items.length})` : "Warnings" }));
    for (const a of items) {
      const row = h("div", { class: "approval" }, chip("warning", "!", a.kind === "fact" ? "Held message" : "Plan"), h("span", { class: "text", text: a.text }));
      if (approver && a.kind === "fact") {
        row.append(h("button", { class: "small", type: "button", text: "Apply fact", onclick: () => api(`/api/facts/${encodeURIComponent(a.msg_id)}/approve`, { method: "POST" }) }),
                   h("button", { class: "small danger", type: "button", text: "Reject", onclick: () => api(`/api/facts/${encodeURIComponent(a.msg_id)}/reject`, { method: "POST" }) }));
      }
      box.append(row);
    }
    const planItems = items.filter((a) => a.kind === "plan");
    if (approver && planItems.length && !S.header.committed) {
      box.append(h("div", { class: "approval" }, h("span", { class: "text muted",
        text: S.header.approved ? "Plan approved for today." : (S.header.require_approval ? "The plan is held until approved." : "Approval is advisory in this run (auto-commit on).") }),
        S.header.approved ? null : h("button", { type: "button", text: "Approve plan", onclick: () => api("/api/approve-plan", { method: "POST" }) })));
    }
    for (const w of S.warnings) box.append(h("div", { class: "approval" }, chip("serious", "!", "Risk"), h("span", { class: "text", text: w })));
  }

  function renderExplain() {
    const box = clear($("explain")), e = S.explanation;
    if (!e) return;
    box.append(h("div", { class: "explain-head" }, h("strong", { text: e.headline }),
      h("span", { class: "tag", "data-tip": e.source === "ai" ? "Written by the AI from the planner's facts; every number is checked against them" : "Generated from the planner's facts",
        text: e.source === "ai" ? "AI summary" : "Summary" })),
      e.bullets.length ? h("ul", {}, e.bullets.map((b) => h("li", { text: b }))) : null);
  }

  // ---------------------------------------------------------------- what changed
  let verA = null, verB = null, followLatest = true, verDay = null;
  function renderChanges() {
    const vs = S.versions;
    $("changes-sub").textContent = `${vs.length} plan version(s) today`;
    const a = $("ver-a"), b = $("ver-b");
    const latest = vs.length ? vs[vs.length - 1].n : null;
    const has = (n) => vs.some((v) => v.n === n);
    if (verDay !== S.header.day) { followLatest = true; verDay = S.header.day; }   // new day: versions restart
    if (followLatest || !has(verA) || !has(verB)) { followLatest = true; verB = latest; verA = vs.length > 1 ? latest - 1 : latest; }
    for (const [sel, cur] of [[a, verA], [b, verB]]) {
      clear(sel);
      for (const v of vs) sel.append(h("option", { value: v.n, selected: v.n === cur, text: `v${v.n} · ${v.triggers.join("+")} · ${fmt(v.latency_ms)} ms${v.advisory ? " · after commit" : ""}` }));
    }
    a.onchange = () => { verA = Number(a.value); followLatest = false; showDiff(); };
    b.onchange = () => { verB = Number(b.value); followLatest = verB === latest && verA === latest - 1; showDiff(); };
    showDiff();

    const oc = clear($("order-changes"));
    const OC = { new: ["", "+", "New"], rush: ["serious", "!", "Rush"], changed: ["warning", "~", "Changed"], cancelled: ["critical", "✕", "Cancelled"] };
    if (!S.order_changes.length) oc.append(h("li", { class: "muted", text: "No new, changed or cancelled orders today." }));
    for (const c of S.order_changes) {
      const [k, ic, lb] = OC[c.kind] || ["", "•", c.kind];
      let detail = `${c.qty} ${c.product} due day ${c.due}`;
      if (c.changes) detail += " · " + Object.entries(c.changes).map(([f, [a, b]]) => `${f} ${a} → ${b}`).join(", ");
      if (c.kind === "new" || c.kind === "rush") detail += ` · ${rm(c.penalty)}/day if late`;
      oc.append(h("li", { class: "change" },
        h("div", { class: "head" }, chip(k, ic, lb), h("strong", { text: c.order }), h("span", { class: "muted", text: `seen in plan v${c.version}` })),
        h("div", { class: "effect", text: detail }),
        h("div", { class: "effect", text: "→ " + (c.effect || "") })));
    }

    const list = clear($("changes"));
    if (!S.changes.length) list.append(h("li", { class: "muted", text: "No messages yet." }));
    for (const c of S.changes) {
      const st = FACT[c.status] || ["", "•", c.status];
      list.append(h("li", { class: "change" },
        h("div", { class: "head" }, h("strong", { text: c.id }), h("span", { class: "tag", text: c.category || "?" }), chip(st[0], st[1], st[2]),
          h("span", { class: "tag", text: c.source === "llm" ? "AI" : "Rules" }), c.provisional ? h("span", { class: "tag", text: "AI review pending" }) : null,
          c.certainty && c.certainty !== "confirmed" ? h("span", { class: "tag", text: c.certainty }) : null,
          c.suspicious ? chip("critical", "⚠", "Possible injection") : null,
          h("span", { class: "muted", text: `day ${c.day} · ${c.sender || "?"} · ${c.channel || ""}` })),
        h("div", { class: "msg", text: c.text }),
        h("div", { class: "effect", text: "→ " + (c.effect || "") }),
        c.flags.length ? h("ul", { class: "flags" }, c.flags.map((f) => h("li", { text: f }))) : null));
    }
  }

  async function showDiff() {
    const box = clear($("diff"));
    if (verA === null || verB === null) return;
    let d = S.diff;
    if (!(verB === S.header.version && verA === verB - 1)) {
      if (verA === verB) { box.append(h("span", { class: "muted", text: S.versions.length > 1 ? "Pick two different versions to compare." : `v${verB} is the first plan of the day; changes will appear here.` })); return; }
      try { d = (await api(`/api/diff?a=${verA}&b=${verB}`)).diff; } catch (e) { return; }
      clear(box);
    }
    if (d.first) { box.append(h("span", { class: "muted", text: `v${verB} is the first plan of the day.` })); return; }
    const [p0, p1] = d.projected_penalty || [0, 0];
    const delta = (p1 || 0) - (p0 || 0);
    box.append(h("div", { class: "row" }, h("strong", { text: `v${verA} → v${verB}` }),
      h("span", { text: `Projected late penalty ${rm(p0)} → ${rm(p1)} (${delta >= 0 ? "+" : ""}${rm(delta).replace("RM ", "RM ")})` })));
    if (d.newly_at_risk.length) box.append(h("div", { class: "row" }, chip("serious", "!", "Newly at risk"), d.newly_at_risk.join(", ")));
    if (d.no_longer_at_risk.length) box.append(h("div", { class: "row" }, chip("good", "✓", "Back on track"), d.no_longer_at_risk.join(", ")));
    const ot = Object.entries(d.overtime || {});
    if (ot.length) box.append(h("div", { class: "row" }, h("span", { class: "muted", text: "Overtime:" }), ot.map(([st, [x, y]]) => `${st} ${x}→${y} min`).join(" · ")));
    if (d.purchases.length) {
      box.append(h("div", { class: "muted", text: "Purchases changed" }),
        h("table", {}, h("tbody", {}, d.purchases.slice(0, 8).map((p) => h("tr", {}, h("td", { text: p.material }), h("td", { text: p.supplier + (p.expedite ? " (expedite)" : "") }), h("td", { text: `${fmt(p.before)} → ${fmt(p.after)}` }))))));
    }
    if (d.runs.length) {
      box.append(h("div", { class: "muted", text: `Production runs changed (${d.runs.length})` }),
        h("table", {}, h("tbody", {}, d.runs.slice(0, 10).map((r) => h("tr", {}, h("td", { text: r.station }), h("td", { text: r.order }), h("td", { text: `${fmt(r.before)} → ${fmt(r.after)} units` }))))));
    }
    if (!d.runs.length && !d.purchases.length && !ot.length) box.append(h("span", { class: "muted", text: "No change to runs, purchases or overtime." }));
  }

  // ---------------------------------------------------------------- machines
  function strip(st) {
    const bw = 16, gap = 4, H = 34, n = st.strip.length, W = n * (bw + gap);
    const svg = s("svg", { width: W, height: H + 12, viewBox: `0 0 ${W} ${H + 12}`, role: "img", "aria-label": `${st.id} capacity next ${n} days` });
    st.strip.forEach((d, i) => {
      const x = i * (bw + gap), hAvail = Math.round(H * d.available / d.nominal);
      const label = `Day ${d.day}${d.date ? " (" + d.date + ")" : ""}: ${fmt(d.available)} of ${fmt(d.nominal)} min available`;
      const g = s("g", { "data-tip": label });
      g.append(s("rect", { x, y: 0, width: bw, height: H, rx: 3, fill: "var(--track)" }));
      if (hAvail > 0) g.append(s("rect", { x, y: H - hAvail, width: bw, height: hAvail, rx: 3, fill: "var(--series-1)" }));
      const t = s("text", { x: x + bw / 2, y: H + 10, "text-anchor": "middle" }); t.textContent = d.day; g.append(t);
      svg.append(g);
    });
    return svg;
  }
  function renderStations() {
    const box = clear($("stations"));
    for (const st of S.stations) {
      const [k, ic, lb] = STATION[st.status] || ["", "?", st.status];
      const total = st.nominal + 120;
      const usedW = Math.min(st.planned_min, st.capacity_today) / total * 100, otW = Math.max(0, st.planned_min - st.capacity_today) / total * 100;
      const util = h("div", { class: "util", "data-tip": `Planned ${fmt(st.planned_min)} min of ${fmt(st.capacity_today)} available today` + (st.overtime ? ` + ${st.overtime} min overtime` : "") },
        h("div", { class: "used", style: { width: usedW + "%" } }), otW > 0 ? h("div", { class: "ot", style: { width: otW + "%" } }) : null);
      let back = null;
      if (st.back_day) back = h("div", { class: "meta", text: `Full capacity again: day ${st.back_day}${st.estimate && st.estimate !== "confirmed" ? " (estimate)" : ""}` });
      else if (st.status !== "UP") back = h("div", { class: "meta", text: "Return to service: not known yet" });
      box.append(h("div", { class: "station" },
        h("div", { class: "top" }, h("span", { class: "name", text: `${st.id} ${st.name}` }), chip(k, ic, lb)),
        util,
        h("div", { class: "meta", text: `Today ${fmt(st.planned_min)} / ${fmt(st.capacity_today)} min · ${fmt(st.left_today)} left` + (st.overtime ? ` · OT ${st.overtime} min` : "") }),
        strip(st), back,
        h("div", { class: "meta", text: `Last product: ${st.last_product || "–"}` })));
    }
  }

  // ---------------------------------------------------------------- orders
  const FILTERS = [["all", "All"], ["late", "Late"], ["at_risk", "At risk"], ["rush", "Rush"]];
  function renderOrders() {
    const fb = clear($("order-filters"));
    for (const [k, label] of FILTERS) {
      const n = k === "all" ? S.orders.length : S.orders.filter((o) => (k === "rush" ? o.rush : o.status === k)).length;
      fb.append(h("button", { type: "button", "aria-pressed": String(orderFilter === k), text: `${label} (${n})`, onclick: () => { orderFilter = k; renderOrders(); } }));
    }
    const rows = S.orders.filter((o) => orderFilter === "all" || (orderFilter === "rush" ? o.rush : o.status === orderFilter));
    const t = clear($("orders"));
    t.append(h("thead", {}, h("tr", {}, ["Status", "Order", "Product", "Qty", "Due", "Penalty/day", "Progress by station", "Projected finish", "Planned now", "Why"].map((c) => h("th", { text: c })))));
    const tb = h("tbody");
    for (const o of rows) {
      const [k, ic, lb] = ORDER[o.status];
      const prog = h("div", { class: "prog" }, o.progress.map((p) => {
        const pct = Math.min(100, 100 * p.done / Math.max(1, o.qty));
        return h("div", { class: "seg", "data-tip": `${p.station}: ${fmt(p.done)} of ${fmt(o.qty)} good units` },
          h("div", { class: "lbl", text: p.station }), h("div", { class: "bar" }, h("div", { class: "fill", style: { width: pct + "%" } })));
      }));
      const due = o.days_left < 0 ? `day ${o.due} · ${-o.days_left}d overdue` : `day ${o.due} · ${o.days_left}d`;
      const proj = o.projected === null || o.projected === undefined ? "not by scenario end" : `day ${o.projected}`;
      tb.append(h("tr", { class: o.status },
        h("td", {}, chip(k, ic, lb)), h("td", {}, h("strong", { text: o.id }), o.rush ? h("span", { class: "tag", text: "rush" }) : null),
        h("td", { text: o.product }), h("td", { class: "num", text: fmt(o.qty) }), h("td", { class: "nowrap", text: due }), h("td", { class: "num", text: rm(o.penalty) }),
        h("td", {}, prog), h("td", { text: proj }),
        h("td", { text: o.today.length ? o.today.map((r) => `${r.station} ${fmt(r.expected)}`).join(", ") : "–" }),
        h("td", { class: "muted why", text: o.reason || (o.status === "late" ? "past due date" : "") })));
    }
    if (!rows.length) tb.append(h("tr", {}, h("td", { colspan: 10, class: "muted", text: "No orders in this view." })));
    t.append(tb);
  }

  function renderStationPlan() {
    $("plan-title").textContent = `Plan for day ${S.header.day}, by station (runs execute in station order)`;
    const box = clear($("station-plan"));
    for (const st of S.stations) {
      box.append(h("div", { class: "col" }, h("h4", { text: `${st.id} · ${fmt(st.planned_min)} min${st.overtime ? " · OT " + st.overtime : ""}` }),
        st.runs.length ? h("ul", { class: "small-list" }, st.runs.map((r) => h("li", {}, h("span", { text: `${r.order} ${r.product || ""}` }), h("span", { text: fmt(r.qty) })))) : h("div", { class: "muted", text: "idle" })));
    }
  }

  // ---------------------------------------------------------------- materials
  function spark(m) {
    const W = 150, H = 34, pts = m.level;
    const svg = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${m.id} projected stock after today's buys` });
    if (!pts.length) return svg;
    const vals = pts.map((p) => p.value), lo = Math.min(0, ...vals), hi = Math.max(1, ...vals);
    const x = (i) => 2 + i * (W - 4) / Math.max(1, pts.length - 1), y = (v) => 2 + (H - 4) * (hi - v) / (hi - lo || 1);
    if (lo < 0) svg.append(s("rect", { x: 0, y: y(0), width: W, height: H - y(0), fill: "var(--critical-fill)" }));
    svg.append(s("line", { x1: 0, x2: W, y1: y(0), y2: y(0), stroke: "var(--grid)", "stroke-width": 1 }));
    svg.append(s("path", { d: pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(""), fill: "none", stroke: "var(--series-1)", "stroke-width": 2, "stroke-linejoin": "round" }));
    pts.forEach((p, i) => svg.append(s("rect", { x: x(i) - (W / pts.length) / 2, y: 0, width: W / pts.length, height: H, fill: "transparent",
      "data-tip": `Day ${p.day}: ${fmt(p.value)} after today's buys (${fmt(p.before)} without them)${p.value < 0 ? " · short" : ""}` })));
    return svg;
  }
  function renderMaterials() {
    const only = $("mat-only").checked;
    $("mat-only").onchange = renderMaterials;
    const rows = S.materials.filter((m) => !only || m.first_short !== null || m.buys.length || m.on_order.some((p) => p.delayed) || m.phase_out);
    const t = clear($("materials"));
    t.append(h("thead", {}, h("tr", {}, ["Material", "Stock", "Need (orders + forecast)", "Used by", "On order (real arrival)", "Projected stock after buys", "Shortage", "Decision today"].map((c) => h("th", { text: c })))));
    const tb = h("tbody");
    for (const m of rows) {
      const onOrder = m.on_order.length ? h("ul", { class: "small-list" }, m.on_order.map((p) => h("li", { class: p.delayed ? "delayed" : "",
        text: `${fmt(p.qty)} · ${p.supplier} · day ${p.expected}` + (p.delayed ? ` (promised ${p.promised}, delayed)` : "") }))) : "–";
      const buys = m.buys.length ? h("ul", { class: "small-list" }, m.buys.map((b) => h("li", { text: `${b.expedite ? "EXPEDITE " : "Buy "}${fmt(b.qty)} from ${b.supplier} → day ${b.arrival}` }))) : "–";
      const sa = m.short_after;
      const short = sa ? chip("critical", "✕", sa[0] === sa[1] ? `short day ${sa[0]}` : `short day ${sa[0]}–${sa[1]}`)
        : (m.first_short !== null ? chip("good", "✓", `fixed by today's buys`) : chip("good", "✓", "covered"));
      tb.append(h("tr", {},
        h("td", {}, h("strong", { text: m.id }), " ", h("span", { class: "muted", text: m.name }), m.phase_out ? h("span", { class: "tag", text: "phasing out (ECN)" }) : null),
        h("td", { class: "num", text: fmt(m.stock) }),
        h("td", { class: "num", text: `${fmt(m.need_known)} + ${fmt(m.need_forecast)}` }),
        h("td", { class: "muted", text: m.used_by.join(", ") || "–" }),
        h("td", {}, onOrder), h("td", {}, spark(m)), h("td", {}, short), h("td", {}, buys)));
    }
    if (!rows.length) tb.append(h("tr", {}, h("td", { colspan: 8, class: "muted", text: "No shortages, purchases or delays." })));
    t.append(tb);
  }

  boot();
})();
