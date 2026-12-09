<script setup lang="ts">
// 1. Overview: alert briefing, KPIs, cost, factory status, today's plan.
const { S, modalOpen } = useKenari();
const K = computed(() => S.value.kpis);
const H = computed(() => S.value.header);
type Alert = { kind: "critical" | "warning"; text: string; to?: string; open?: boolean; label?: string };
const alerts = computed<Alert[]>(() => {
  const s = S.value, rows: Alert[] = [];
  for (const a of s.approvals.filter((x: any) => x.status === "pending"))
    rows.push({ kind: "warning", text: a.kind === "fact" ? `Held message needs review: ${a.text}` : `Needs approval: ${a.text}`, open: true, label: "Review decision" });
  const late = s.orders.filter((o: any) => o.status === "late");
  if (late.length) rows.push({ kind: "critical", text: `${plural(late.length, "overdue order")}: ${late.slice(0, 4).map((o: any) => o.id).join(", ")}${late.length > 4 ? "…" : ""}`, to: "/production?filter=late", label: "View overdue orders" });
  const short = s.materials.filter((m: any) => m.short_after);
  if (short.length) rows.push({ kind: "warning", text: `${plural(short.length, "material")} projected to run short: ${short.slice(0, 4).map((m: any) => m.id).join(", ")}`, to: "/materials", label: "Check materials" });
  for (const st of s.stations.filter((x: any) => x.status !== "UP"))
    rows.push({ kind: st.status === "DOWN" ? "critical" : "warning", text: `${st.id} ${st.name} is ${st.status.toLowerCase()}${st.back_day ? `, full capacity expected day ${st.back_day}` : ""}`, to: "/machines", label: "Check stations" });
  for (const a of (s.alerts || []).filter((x: any) => x.kind === "plan_missed").slice(-2)) rows.push({ kind: "critical", text: a.text });
  if (s.header.ai.enabled && !s.header.ai.available) rows.push({ kind: "warning", text: "AI message reading is unavailable; the rule-based reader is in use." });
  return rows.sort((a, b) => Number(b.kind === "critical") - Number(a.kind === "critical"));
});
const priority = computed(() => alerts.value[0]);
const others = computed(() => alerts.value.slice(1));
function act(a: Alert) { if (a.open) modalOpen.value = true; else if (a.to) navigateTo(a.to); }
const costTrend = computed(() => [{ name: "Total cost (actual)", color: "var(--series-1)", points: (S.value.history || []).map((x: any) => ({ x: x.day, y: x.total_cost })) }]);
const rec = computed(() => S.value.explanation);
</script>
<template>
  <section class="briefing" aria-labelledby="briefing-title">
    <div class="briefing-head" :data-level="priority?.kind || 'clear'">
      <Icon :name="priority ? 'alert' : 'machines'" />
      <div class="briefing-copy">
        <p>{{ dayTxt(H.day) }} · {{ priority ? (priority.kind === "critical" ? "Critical alert" : "Warning") : "Factory briefing" }}</p>
        <h2 id="briefing-title">{{ priority?.text || "No active alerts" }}</h2>
      </div>
      <button v-if="priority && (priority.to || priority.open)" class="briefing-action" type="button" @click="act(priority)">{{ priority.label }}</button>
    </div>
    <ul v-if="others.length" class="list" aria-label="Other active alerts">
      <li v-for="(a, i) in others" :key="i" class="alert-row">
        <Chip :kind="a.kind" :label="a.kind === 'critical' ? 'Critical' : 'Warning'" />
        <span class="txt">{{ a.text }}</span>
        <button v-if="a.to || a.open" class="link" type="button" @click="act(a)">{{ a.label }}</button>
      </li>
    </ul>
  </section>
  <div class="kpis">
    <KpiCard label="Total cost to date" :value="rm(K.total_cost)" kind="actual" to="/reports" :sub="`Projected late penalty ${rm(H.projected_penalty)} (forecast)`"
      tip="Late penalties + overtime + expedite + holding + waste, reported by the simulator" />
    <KpiCard label="On-time delivery" :value="pct(K.on_time_pct)" kind="actual" to="/reports" :sub="isNum(K.orders_total) ? `of ${num(K.orders_total)} orders received` : 'No orders completed yet'"
      tip="Orders completed by their due day, as a share of all orders" />
    <KpiCard label="Completed orders" :value="num(K.orders_done)" kind="actual" to="/reports" :sub="isNum(K.late_days) ? `${plural(K.late_days, 'late day')} so far` : NA" />
    <KpiCard label="Open orders" :value="num(K.open_orders)" to="/production?filter=all" :sub="`${K.late_orders} late · ${K.at_risk_orders} at risk`" tip="View all open orders in the production queue" />
    <KpiCard label="Shortage risks" :value="num(K.shortage_risks)" kind="forecast" to="/materials" sub="materials projected to run short after purchases" tip="Materials projected to run out even after today's purchases" />
  </div>
  <div class="grid g-2">
    <UiCard title="Operating cost breakdown">
      <template #sub><span class="kind-legend"><KindTag kind="actual" /><span>RM, to date</span></span></template>
      <ChartsStackedBar :items="costItems(K.cost)" />
    </UiCard>
    <UiCard title="Cost trend" sub="RM at the end of each working day">
      <ChartsLineChart :series="costTrend" :height="170" :y-fmt="(v: number) => 'RM ' + num(v / 1000, 0) + 'k'">
        <template #empty><EmptyState text="The trend appears after the first working day is completed." /></template>
      </ChartsLineChart>
    </UiCard>
  </div>
  <UiCard title="Factory status">
    <template #sub><NuxtLink to="/machines" class="btn sm ghost">Machine monitoring →</NuxtLink></template>
    <div class="stations"><StationTile v-for="st in S.stations" :key="st.id" :st="st" /></div>
  </UiCard>
  <UiCard title="Today’s plan">
    <template #sub><span class="kind-legend"><KindTag :kind="rec?.source === 'ai' ? 'ai' : 'planned'" :label="rec?.source === 'ai' ? 'AI summary' : 'Planner summary'" /></span></template>
    <div v-if="rec" class="summary"><h3>{{ rec.headline }}</h3><ul><li v-for="(b, i) in rec.bullets.slice(0, 7)" :key="i">{{ b }}</li></ul></div>
    <EmptyState v-else text="No plan yet." />
    <div v-if="S.decisions.length" class="toolbar flush top-gap">
      <span class="muted small">{{ S.decisions.length }} decision(s) in today's plan.</span>
      <NuxtLink to="/events" class="btn sm">Review in AI Planner & Events →</NuxtLink>
    </div>
  </UiCard>
</template>
