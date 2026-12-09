// App-wide state: session, the /api/state document, live updates (SSE with polling fallback) and planner actions.
// All server data is rendered as text by the components (no v-html anywhere).

type Me = { user: string; role: "approver" | "viewer" };

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function api(path: string, opts: { method?: "POST"; body?: unknown } = {}) {
  const init: RequestInit = { credentials: "same-origin", headers: {} };
  if (opts.method === "POST") {
    init.method = "POST";
    init.headers = { "Content-Type": "application/json", "X-Requested-With": "planner" };  // CSRF guard
    init.body = JSON.stringify(opts.body || {});
  }
  const r = await fetch(path, init);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError((j && (j.error || j.detail)) || r.statusText, r.status);
  return j;
}

export function useKenari() {
  const S = useState<any>("kp-state", () => null);
  const me = useState<Me | null>("kp-me", () => null);
  const connected = useState("kp-connected", () => false);
  const fetchedAt = useState("kp-fetched", () => 0);
  const lastError = useState<string | null>("kp-error", () => null);
  const actionError = useState<string | null>("kp-action-error", () => null);
  const now = useState("kp-now", () => Date.now());
  const modalOpen = useState("kp-modal", () => false);
  const diffs = useState<Record<string, any>>("kp-diffs", () => ({}));
  const ui = useState("kp-ui", () => ({
    production: { filter: "all", sort: "risk", q: "" },
    materials: { only: true, q: "", open: null as string | null },
    events: { cat: "all", a: null as number | null, b: null as number | null },
  }));

  const isApprover = computed(() => me.value?.role === "approver");

  async function load() {
    try {
      S.value = await api("/api/state");
      fetchedAt.value = Date.now();
      lastError.value = null;
      diffs.value = {};
    } catch (e: any) {
      if (e.status === 401) { me.value = null; await navigateTo("/login"); return; }
      lastError.value = e.message;
    }
  }

  async function act(fn: () => Promise<unknown>) {
    actionError.value = null;
    try { await fn(); } catch (e: any) { actionError.value = `Action failed: ${e.message}`; }
    await load();
  }

  const actions = {
    approve: () => act(() => api("/api/approve-plan", { method: "POST" })),
    decide: (id: string, action: "approve" | "reject" | "restore") =>
      act(() => api(`/api/decisions/${encodeURIComponent(id)}/${action}`, { method: "POST" })),
    fact: (id: string, action: "approve" | "reject") =>
      act(() => api(`/api/facts/${encodeURIComponent(id)}/${action}`, { method: "POST" })),
    dryRun: () => act(() => api("/api/dryrun", { method: "POST" })),
    replan: () => act(() => api("/api/replan", { method: "POST" })),
  };

  function diffFor(a: number, b: number) {
    const s = S.value;
    if (s && b === s.versions[s.versions.length - 1].n && a === b - 1) return s.diff;
    const key = `${a}-${b}`;
    if (key in diffs.value) return diffs.value[key];
    diffs.value[key] = null;
    api(`/api/diff?a=${a}&b=${b}`).then((r) => { diffs.value = { ...diffs.value, [key]: r.diff }; }).catch(() => {});
    return null;
  }

  async function login(token: string) {
    me.value = await api("/api/login", { method: "POST", body: { token } });
  }
  async function logout() {
    try { await api("/api/logout", { method: "POST" }); } catch { /* already signed out */ }
    me.value = null; S.value = null;
    await navigateTo("/login");
  }
  async function whoAmI() {
    if (me.value) return me.value;
    try { me.value = await api("/api/me"); } catch { me.value = null; }
    return me.value;
  }

  // pending decisions the planner has not dismissed (for the Overview pop-up)
  const pendingKeys = computed(() => S.value?.ready
    ? S.value.approvals.filter((a: any) => a.status === "pending" && a.kind !== "review").map((a: any) => `${S.value.header.day}|${a.id || a.msg_id}`)
    : []);

  return { S, me, connected, fetchedAt, lastError, actionError, now, modalOpen, ui, isApprover, load, actions, diffFor, login, logout, whoAmI, pendingKeys };
}

// Live connection: one EventSource for the whole app, polling every 5 s while it is down.
let es: EventSource | null = null;
let timers: ReturnType<typeof setInterval>[] = [];
export function startLive() {
  const k = useKenari();
  stopLive();
  es = new EventSource("/api/stream");
  es.addEventListener("update", (e) => {
    k.connected.value = true;
    const d = JSON.parse((e as MessageEvent).data);
    if (!k.S.value || d.seq !== k.S.value.seq) k.load();
  });
  es.onerror = () => { k.connected.value = false; };
  timers.push(setInterval(() => { if (!k.connected.value) k.load(); }, 5000));
  timers.push(setInterval(() => { k.now.value = Date.now(); }, 1000));
  k.load();
}
export function stopLive() {
  if (es) es.close();
  es = null;
  timers.forEach(clearInterval);
  timers = [];
}

export function clockText(S: any, fetchedAt: number, now: number) {
  const c = (S && S.header.clock) || {};
  if (S && S.header.finished) return "Scenario finished";
  if (c.mode !== "auto") return "Manual clock";
  if (c.paused) return "Paused";
  const left = Math.max(0, (c.seconds_left_in_day || 0) - (now - fetchedAt) / 1000);
  return left >= 120 ? `${num(left / 60, 0)} min left` : `${num(left, left < 10 ? 1 : 0)} s left`;
}
