// Kenari Planner app shell: auth, live data, routing, status, states, theme, actions.
import { $, h, clear, api, icon, initTooltip, num, rm, empty } from "./core.js";
import * as pages from "./pages.js";

const PAGES = [
  ["overview", "Overview", "Plant performance and today's priorities"],
  ["production", "Production Planning", "Job orders, station schedule and work in progress"],
  ["materials", "Material & Inventory", "Stock, demand, incoming supply and purchasing"],
  ["machines", "Machine Monitoring", "Station status, capacity and workload"],
  ["events", "AI Planner & Events", "Messages, plan changes, validation and approvals"],
  ["reports", "Reports & Analytics", "Cost, delivery, shortages and replanning performance"],
];
let S = null, me = null, es = null, pollTimer = null, loading = false, again = false, fetchedAt = 0, lastError = null, connected = false;
const ui = {
  production: { filter: "all", sort: "risk", q: "" },
  materials: { only: true, q: "", open: null },
  events: { cat: "all", a: null, b: null },
};
const diffCache = new Map();

// ---------------------------------------------------------------- theme & layout
const savedTheme = localStorage.getItem("kp-theme");
const systemDark = matchMedia("(prefers-color-scheme: dark)").matches;
setTheme(savedTheme || (systemDark ? "dark" : "light"));
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem("kp-theme", t);
  const b = $("btn-theme");
  if (b) { clear(b).append(icon(t === "dark" ? "sun" : "moon"), h("span", { class: "label", text: t === "dark" ? "Light mode" : "Dark mode" })); b.setAttribute("aria-label", b.textContent); }
}
function setCollapsed(c) {
  $("app").classList.toggle("collapsed", c);
  localStorage.setItem("kp-collapsed", c ? "1" : "0");
  const b = $("btn-collapse");
  clear(b).append(icon(c ? "expand" : "collapse"), h("span", { class: "label", text: c ? "Expand menu" : "Collapse menu" }));
  b.setAttribute("aria-label", c ? "Expand menu" : "Collapse menu");
}
$("btn-theme").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
$("btn-collapse").addEventListener("click", () => setCollapsed(!$("app").classList.contains("collapsed")));
$("btn-menu").append(icon("menu"));
$("btn-menu").addEventListener("click", () => $("app").classList.toggle("menu-open"));
setCollapsed(localStorage.getItem("kp-collapsed") === "1");
setTheme(document.documentElement.dataset.theme);
initTooltip();

// ---------------------------------------------------------------- routing
function route() {
  const [name, query] = (location.hash.slice(1) || "overview").split("?");
  const page = PAGES.find((p) => p[0] === name) ? name : "overview";
  return { page, params: Object.fromEntries(new URLSearchParams(query || "")) };
}
function go(page, params) {
  if (params) {
    if (page === "production" && params.filter) ui.production.filter = params.filter;
    if (page === "materials" && "only" in params) ui.materials.only = !!params.only;
  }
  location.hash = page;
  $("app").classList.remove("menu-open");
}
window.addEventListener("hashchange", () => { render(); $("view").focus({ preventScroll: true }); window.scrollTo(0, 0); });

function renderNav(page) {
  const nav = clear($("nav"));
  const badges = S && S.ready ? { events: S.pending, production: S.kpis.late_orders } : {};
  for (const [id, label] of PAGES) {
    nav.append(h("a", { class: "nav-item", href: `#${id}`, "aria-current": id === page ? "page" : null, title: label },
      icon(id), h("span", { class: "label", text: label }), badges[id] ? h("span", { class: "badge", text: String(badges[id]), "aria-label": `${badges[id]} need attention` }) : null));
  }
}

// ---------------------------------------------------------------- auth
function showLogin() { $("app").classList.add("hidden"); $("login").classList.remove("hidden"); if (es) es.close(); clearInterval(pollTimer); }
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").textContent = "";
  try { me = await api("/api/login", { method: "POST", body: { token: $("token").value } }); $("token").value = ""; start(); }
  catch (err) { $("login-error").textContent = err.status === 429 ? "Too many attempts. Wait 5 minutes." : "That token was not accepted."; }
});
$("btn-logout").addEventListener("click", async () => { try { await api("/api/logout", { method: "POST" }); } catch (e) { /* already out */ } me = null; S = null; showLogin(); });

async function boot() { try { me = await api("/api/me"); start(); } catch (e) { showLogin(); } }
function start() {
  $("login").classList.add("hidden");
  $("app").classList.remove("hidden");
  $("who").textContent = `${me.user} · ${me.role === "approver" ? "Approver" : "Viewer"}`;
  render();
  load();
  connect();
}

// ---------------------------------------------------------------- live data
function connect() {
  if (es) es.close();
  es = new EventSource("/api/stream");
  es.addEventListener("update", (e) => { connected = true; const d = JSON.parse(e.data); if (!S || d.seq !== S.seq) load(); renderStatus(); });
  es.onerror = () => { connected = false; renderStatus(); };
  clearInterval(pollTimer);
  pollTimer = setInterval(() => { if (!connected) load(); renderStatus(); }, 5000);  // fallback polling + stale check
}
async function load() {
  if (loading) { again = true; return; }
  loading = true;
  try {
    S = await api("/api/state");
    fetchedAt = Date.now();
    lastError = null;
    diffCache.clear();
    render();
  } catch (e) {
    if (e.status === 401) { showLogin(); loading = false; return; }
    lastError = e.message;
    renderStatus();
  }
  loading = false;
  if (again) { again = false; load(); }
}

// ---------------------------------------------------------------- status strip, banners
function clockText() {
  const c = (S && S.header.clock) || {};
  if (S && S.header.finished) return "Scenario finished";
  if (c.mode !== "auto") return "Manual clock";
  if (c.paused) return "Paused";
  const left = Math.max(0, (c.seconds_left_in_day || 0) - (Date.now() - fetchedAt) / 1000);
  return left >= 120 ? `${num(left / 60, 0)} min left` : `${num(left, left < 10 ? 1 : 0)} s left`;
}
function planText() {
  const H = S.header;
  if (H.committed) return `v${H.committed.version || "?"} committed`;
  if (H.require_approval && S.approvals.length && !H.approved) return `v${H.version} awaiting approval`;
  return `v${H.version} draft`;
}
function renderStatus() {
  const conn = $("conn");
  conn.className = "conn " + (connected ? "ok" : "bad");
  conn.textContent = connected ? "Live" : "Disconnected";
  const strip = clear($("status"));
  const banner = $("banner");
  const ageS = fetchedAt ? (Date.now() - fetchedAt) / 1000 : 0;
  let msg = null, cls = "warn";
  if (lastError && !S) { msg = `Cannot load plant data: ${lastError}. Retrying…`; cls = "bad"; }
  else if (!connected && S) { msg = `Live connection lost. Showing data from ${new Date(fetchedAt).toLocaleTimeString()}; retrying every 5 s.`; cls = "bad"; }
  else if (S && ageS > 90 && (S.header.clock || {}).mode === "auto" && !(S.header.clock || {}).paused && !S.header.finished) msg = `Data may be stale: no update for ${num(ageS, 0)} s.`;
  banner.className = msg ? `banner ${cls}` : "banner hidden";
  clear(banner);
  if (msg) banner.append(icon("alert"), h("span", { text: msg }));
  if (!S || !S.ready) return;
  const H = S.header;
  const stat = (k, v, tip) => h("div", { class: "stat", "data-tip": tip }, h("span", { class: "k", text: k }), h("span", { class: "v", text: v }));
  strip.append(
    stat("Day", `${H.day} / ${H.last_day}${H.date ? " · " + H.date : ""}`, "Simulation working day and calendar date"),
    stat("Clock", clockText(), "Auto clock: the plan is committed shortly before the day ends"),
    stat("Plan", planText(), `Last change: ${H.triggers.join(", ").replace(/_/g, " ")}`),
    stat("AI", H.ai.available ? "On" : H.ai.enabled ? "Rules only" : "Off", H.ai.reason || (H.ai.model ? `Model ${H.ai.model}` : "")),
    stat("Updated", fetchedAt ? new Date(fetchedAt).toLocaleTimeString() : "—", "Time of the last data refresh"));
}
setInterval(() => { if (S && S.ready) renderStatus(); }, 1000);

// ---------------------------------------------------------------- actions passed to pages
const act = {
  get role() { return me && me.role; },
  ui,
  go,
  set(page, patch, keepFocus) { Object.assign(ui[page], patch); render(keepFocus); },
  async approve() { await guarded(() => api("/api/approve-plan", { method: "POST" })); load(); },
  async fact(id, action) { await guarded(() => api(`/api/facts/${encodeURIComponent(id)}/${action}`, { method: "POST" })); load(); },
  async decide(id, action) { await guarded(() => api(`/api/decisions/${encodeURIComponent(id)}/${action}`, { method: "POST" })); load(); },
  openDecisions() { openModal(); },
  async dryRun() { await guarded(() => api("/api/dryrun", { method: "POST" })); load(); },
  compare(patch) { Object.assign(ui.events, patch); render(); },
  diffFor(a, b) {
    if (S && b === S.versions[S.versions.length - 1].n && a === b - 1) return S.diff;
    const key = `${a}-${b}`;
    if (diffCache.has(key)) return diffCache.get(key);
    diffCache.set(key, null);
    api(`/api/diff?a=${a}&b=${b}`).then((r) => { diffCache.set(key, r.diff); render(); }).catch(() => {});
    return null;
  },
};
async function guarded(fn) {
  try { await fn(); } catch (e) { lastError = e.message; alertBox(`Action failed: ${e.message}`); }
}
function alertBox(text) {
  const b = $("banner");
  b.className = "banner bad";
  clear(b).append(icon("alert"), h("span", { text }));
}

// ---------------------------------------------------------------- decisions pop-up
let modalOpen = false;
const dismissed = new Set(JSON.parse(sessionStorage.getItem("kp-dismissed") || "[]"));
const pendingKeys = () => (S && S.ready ? S.approvals.filter((a) => a.status === "pending" && a.kind !== "review").map((a) => `${S.header.day}|${a.id || a.msg_id}`) : []);
function openModal() { modalOpen = true; renderModal(true); }
function closeModal(remember) {
  if (remember) { pendingKeys().forEach((k) => dismissed.add(k)); sessionStorage.setItem("kp-dismissed", JSON.stringify([...dismissed].slice(-200))); }
  modalOpen = false;
  $("modal").classList.add("hidden");
  clear($("modal"));
}
function maybeAutoOpen(page) {
  if (page !== "overview" || modalOpen || !me || me.role !== "approver" || !S || !S.ready || S.header.committed) return;
  if (pendingKeys().some((k) => !dismissed.has(k))) openModal();  // new decisions since the planner last dismissed
}
function renderModal(focus) {
  if (!modalOpen) return;
  // stay open after the last decision is handled (so a rejection can still be undone) until the planner closes it
  if (!S || !S.ready || (!pendingKeys().length && !(S.rejected || []).length)) { closeModal(false); return; }
  const H = S.header, root = clear($("modal"));
  const done = !pendingKeys().length;
  const dialog = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-labelledby": "modal-title" },
    h("div", { class: "modal-head" },
      h("div", {}, h("h2", { id: "modal-title", text: done ? "All decisions handled for today" : `Decisions need your approval (${S.pending})` }),
        h("p", { class: "muted small", text: `Day ${H.day}${H.date ? " · " + H.date : ""} · plan v${H.version} · ${clockText()}` })),
      h("button", { class: "icon-btn", type: "button", "aria-label": "Close", text: "✕", onclick: () => closeModal(true) })),
    h("div", { class: "modal-body" }, pages.decisionList(S, act, me.role === "approver")),
    h("div", { class: "modal-foot" },
      h("button", { class: "btn", type: "button", text: "Review details →", onclick: () => { closeModal(true); go("events"); } }),
      h("button", { class: done ? "btn primary" : "btn ghost", type: "button", text: done ? "Close" : "Later", onclick: () => closeModal(true) })));
  root.append(h("div", { class: "modal-backdrop", onclick: () => closeModal(true) }), dialog);
  root.classList.remove("hidden");
  if (focus) (dialog.querySelector(".btn.primary") || dialog.querySelector("button")).focus();
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && modalOpen) closeModal(true); });
$("btn-decisions").addEventListener("click", openModal);

// ---------------------------------------------------------------- render
function render(keepFocus) {
  const { page } = route();
  const meta = PAGES.find((p) => p[0] === page);
  document.title = `Kenari Planner · ${meta[1]}`;
  $("page-title").textContent = meta[1];
  $("page-sub").textContent = meta[2];
  renderNav(page);
  renderStatus();
  const focused = keepFocus && document.activeElement && document.activeElement.getAttribute("aria-label");
  const caret = focused && document.activeElement.selectionStart;
  const view = clear($("view"));
  if (!S) { view.append(h("div", { class: "kpis" }, ...Array.from({ length: 5 }, () => h("div", { class: "skeleton" }))), h("p", { class: "muted", text: "Loading plant data…" })); return; }
  if (!S.ready) { view.append(empty("Waiting for the first plan. The planner is reading today's briefing from the factory.")); return; }
  try {
    view.append(...[].concat(pages[page](S, ui, act)).filter(Boolean));
  } catch (err) {
    console.error(err);
    view.append(h("div", { class: "banner bad", text: `This page could not be displayed (${err.message}). Other pages are unaffected.` }));
  }
  if (focused) {
    const el = view.querySelector(`[aria-label="${CSS.escape(focused)}"]`);
    if (el) { el.focus(); if (caret !== null && el.setSelectionRange) el.setSelectionRange(caret, caret); }
  }
  const db = $("btn-decisions"), n = S.pending || 0;
  db.classList.toggle("hidden", !n);
  db.textContent = `Decisions (${n})`;
  renderModal(false);
  maybeAutoOpen(page);
}

boot();
