// Formatting helpers: units always shown; missing values are shown as unavailable, never invented.
export const NA = "—";
export const isNum = (v: unknown): v is number => typeof v === "number" && isFinite(v);
export const rm = (v: unknown) => (isNum(v) ? "RM " + Math.round(v).toLocaleString("en-MY") : NA);
export const num = (v: unknown, d = 0) =>
  isNum(v) ? v.toLocaleString("en-MY", { maximumFractionDigits: d, minimumFractionDigits: d }) : NA;
export const pct = (v: unknown) => (isNum(v) ? `${num(v, v % 1 ? 1 : 0)}%` : NA);
export const mins = (v: unknown) => (isNum(v) ? `${num(v)} min` : NA);
export const units = (v: unknown) => (isNum(v) ? `${num(v)} units` : NA);
export const dayTxt = (d: unknown, date?: string) => (isNum(d) ? `Day ${d}${date ? " · " + date : ""}` : NA);
export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export const COST_CATS: [string, string, string][] = [
  ["late_penalty", "Late penalties", "var(--cat-1)"], ["overtime", "Overtime", "var(--cat-2)"],
  ["expedite", "Expedite premiums", "var(--cat-3)"], ["holding", "Inventory holding", "var(--cat-4)"],
  ["waste", "Waste (cancelled orders)", "var(--cat-5)"], ["obsolete", "Obsolete stock", "var(--cat-6)"],
];
export const costItems = (cost: Record<string, number> | null | undefined) =>
  COST_CATS.map(([k, label, color]) => ({ label, color, value: cost ? cost[k] || 0 : 0 }));

export const PAGES = [
  { id: "overview", path: "/", label: "Overview", sub: "Plant performance and today's priorities" },
  { id: "production", path: "/production", label: "Production Planning", sub: "Job orders, station schedule and work in progress" },
  { id: "materials", path: "/materials", label: "Material & Inventory", sub: "Stock, demand, incoming supply and purchasing" },
  { id: "machines", path: "/machines", label: "Machine Monitoring", sub: "Station status, capacity and workload" },
  { id: "events", path: "/events", label: "AI Planner & Events", sub: "Messages, plan changes, validation and approvals" },
  { id: "reports", path: "/reports", label: "Reports & Analytics", sub: "Cost, delivery, shortages and replanning performance" },
];
