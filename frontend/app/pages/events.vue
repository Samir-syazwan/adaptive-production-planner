<script setup lang="ts">
// 5. AI planner & events: LangGraph workflow, today's plan and decisions, dry run, before/after, event timeline.
const { S, ui, isApprover, actions, diffFor } = useKenari();
const H = computed(() => S.value.header);
const rec = computed(() => S.value.explanation);
const CATS: Record<string, string> = { breakdown: "Breakdown", supplier_delay: "Supplier delay", ecn: "Engineering change (ECN)", quality_hold: "Quality hold",
  yield_drop: "Yield drop", order_change: "Customer message", other: "Other", new: "New order", rush: "Rush order", changed: "Order changed", cancelled: "Cancellation" };
const st = computed(() => ui.value.events);
const items = computed(() => [
  ...S.value.changes.map((c: any) => ({ type: "msg", cat: c.category || "other", day: c.day, c })),
  ...S.value.order_changes.map((c: any) => ({ type: "order", cat: c.kind, day: c.day, c })),
]);
const cats = computed(() => [...new Set(items.value.map((i) => i.cat))]);
const byDay = computed(() => {
  const out: Record<string, any[]> = {};
  for (const i of items.value.filter((i) => st.value.cat === "all" || i.cat === st.value.cat)) (out[i.day] = out[i.day] || []).push(i);
  return Object.keys(out).sort((a, b) => Number(b) - Number(a)).map((d) => ({ day: d, items: out[d] }));
});
const planState = computed(() => H.value.committed ? `Plan v${H.value.committed.version || "?"} committed${H.value.committed.note ? ` (${H.value.committed.note})` : ""}`
  : (H.value.require_approval && S.value.pending && !H.value.approved) ? `Draft v${H.value.version} is waiting for approval` : `Draft v${H.value.version}`);
// before / after
const vs = computed(() => S.value.versions);
const a = computed(() => vs.value.find((v: any) => v.n === st.value.a) ? st.value.a : vs.value[vs.value.length - 2]?.n);
const b = computed(() => vs.value.find((v: any) => v.n === st.value.b) ? st.value.b : vs.value[vs.value.length - 1]?.n);
const d = computed(() => (vs.value.length >= 2 ? diffFor(a.value, b.value) : null));
const dr = computed(() => S.value.dryrun);
</script>
<template>
  <WorkflowCard />
  <div class="grid g-1-2">
    <div class="grid">
      <UiCard title="Today's plan" :sub="planState">
        <div v-if="rec" class="summary">
          <div class="kind-legend mb-6"><KindTag :kind="rec.source === 'ai' ? 'ai' : 'planned'" :label="rec.source === 'ai' ? 'AI summary (numbers checked)' : 'Planner summary'" /></div>
          <h3>{{ rec.headline }}</h3><ul><li v-for="(x, i) in rec.bullets" :key="i">{{ x }}</li></ul>
        </div>
        <EmptyState v-else text="No plan yet." />
        <h4 class="section-h">Decisions requiring review ({{ S.pending }})</h4>
        <DecisionList />
        <p v-if="H.approved && !H.committed" class="small">✓ All decisions approved for today.</p>
      </UiCard>

      <UiCard title="Dry-run validation">
        <p v-if="!dr" class="muted small">Run the simulator's dry run to check today's draft before it is committed. Nothing is submitted.</p>
        <p v-else-if="!dr.ok" class="error">Dry run rejected: {{ dr.error }}</p>
        <div v-else class="grid gap-8">
          <div>
            <Chip v-if="dr.n_differences" kind="warning" :label="`${dr.n_differences} difference(s)`" /><Chip v-else kind="good" label="Matches the plan" />
            <span class="small muted"> v{{ dr.version }} · checked {{ new Date(dr.ts * 1000).toLocaleTimeString() }}</span>
          </div>
          <table v-if="dr.n_differences" class="t">
            <thead><tr><th>Order</th><th>Station</th><th>Planned</th><th>Simulated</th></tr></thead>
            <tbody><tr v-for="(x, i) in dr.differences.slice(0, 8)" :key="i"><td>{{ x.order }}</td><td>{{ x.station }}</td><td class="num">{{ num(x.planned) }}</td><td class="num">{{ num(x.simulated) }}</td></tr></tbody>
          </table>
          <p v-if="dr.n_differences" class="muted small">Small differences are usually spare-capacity runs the plan adds only if a station has time left.</p>
          <p v-if="dr.warnings.length" class="small">Warnings: {{ dr.warnings.join("; ") }}</p>
        </div>
        <div v-if="isApprover" class="toolbar flush top-gap">
          <button class="btn" type="button" @click="actions.dryRun()">Validate with dry run</button>
          <button class="btn ghost" type="button" data-tip="Start a new run of the planning workflow now" @click="actions.replan()">Re-plan now</button>
        </div>
      </UiCard>

      <UiCard title="Before / after">
        <template #sub>
          <span v-if="vs.length >= 2" class="nowrap">
            <select aria-label="Before version" :value="a" @change="st.a = Number(($event.target as HTMLSelectElement).value)">
              <option v-for="v in vs" :key="v.n" :value="v.n">v{{ v.n }} · {{ v.triggers.join(", ").replace(/_/g, " ") }}</option>
            </select> →
            <select aria-label="After version" :value="b" @change="st.b = Number(($event.target as HTMLSelectElement).value)">
              <option v-for="v in vs" :key="v.n" :value="v.n">v{{ v.n }} · {{ v.triggers.join(", ").replace(/_/g, " ") }}</option>
            </select>
          </span>
        </template>
        <p v-if="vs.length < 2" class="muted small">{{ vs.length ? `v${vs[0].n} is the first plan of the day; changes appear here after the next replan.` : "No plan yet." }}</p>
        <p v-else-if="!d" class="muted small">Loading comparison…</p>
        <p v-else-if="d.first" class="muted small">First plan of the day.</p>
        <div v-else class="grid gap-8">
          <div><strong>Projected late penalty </strong>{{ rm(d.projected_penalty[0]) }} → {{ rm(d.projected_penalty[1]) }} <KindTag kind="forecast" /></div>
          <div v-if="d.newly_at_risk.length"><Chip kind="warning" label="Newly at risk" /> {{ d.newly_at_risk.join(", ") }}</div>
          <div v-if="d.no_longer_at_risk.length"><Chip kind="good" label="Back on track" /> {{ d.no_longer_at_risk.join(", ") }}</div>
          <div v-if="Object.keys(d.overtime).length" class="small">Overtime: {{ Object.entries(d.overtime).map(([k, v]: any) => `${k} ${v[0]} → ${v[1]} min`).join(", ") }}</div>
          <div v-if="d.purchases.length" class="small">Purchases: {{ d.purchases.slice(0, 6).map((p: any) => `${p.material} ${num(p.before)} → ${num(p.after)}${p.expedite ? " (expedite)" : ""}`).join("; ") }}</div>
          <div v-if="d.runs.length" class="small">Production runs changed ({{ d.runs.length }}): {{ d.runs.slice(0, 6).map((r: any) => `${r.station} ${r.order} ${num(r.before)} → ${num(r.after)}`).join("; ") }}</div>
          <p v-if="!d.runs.length && !d.purchases.length && !Object.keys(d.overtime).length" class="muted small">No change to runs, purchases or overtime.</p>
        </div>
      </UiCard>
    </div>

    <UiCard title="Event timeline" sub="inbox messages and order-book changes; message text is untrusted data">
      <div class="toolbar">
        <div class="seg" role="group" aria-label="Filter events">
          <button type="button" :aria-pressed="String(st.cat === 'all')" @click="st.cat = 'all'">All</button>
          <button v-for="c in cats" :key="c" type="button" :aria-pressed="String(st.cat === c)" @click="st.cat = c">{{ CATS[c] || c }}</button>
        </div>
      </div>
      <div v-if="byDay.length" class="timeline">
        <template v-for="g in byDay" :key="g.day">
          <div class="day-label">Day {{ g.day }}</div>
          <template v-for="(i, k) in g.items" :key="k">
            <MessageCard v-if="i.type === 'msg'" :c="i.c" />
            <OrderCard v-else :c="i.c" />
          </template>
        </template>
      </div>
      <EmptyState v-else text="No events yet today." />
    </UiCard>
  </div>
</template>
