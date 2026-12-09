<script setup lang="ts">
// 6. Reports & analytics: KPIs, cost, trends, replanning time, comparison with the baseline client.
const { S } = useKenari();
const K = computed(() => S.value.kpis);
const L = computed(() => S.value.header.latency || {});
const base = computed(() => S.value.baseline);
const hist = computed(() => S.value.history || []);
const series = (name: string, key: string) => [{ name, color: "var(--series-1)", points: hist.value.map((x: any) => ({ x: x.day, y: x[key] })) }];
const lat = computed(() => (S.value.metrics || []).slice(-60).map((m: any) => ({ label: `D${m.day}`, y: m.latency_ms,
  tip: `Day ${m.day}, ${m.triggers.join(", ").replace(/_/g, " ")}: ${num(m.latency_ms)} ms` })));
const noHist = "History builds up as working days are completed.";
const baseRows = computed(() => {
  if (!base.value) return [];
  const b = base.value.baseline, p = base.value.planner;
  return [["Total cost", rm(b.total_cost), rm(p.total_cost), b.total_cost ? `${num(100 * (1 - p.total_cost / b.total_cost))}% lower` : NA],
    ["On-time delivery", pct(b.on_time_pct), pct(p.on_time_pct), isNum(b.on_time_pct) ? `${p.on_time_pct >= b.on_time_pct ? "+" : ""}${num(p.on_time_pct - b.on_time_pct, 1)} points` : NA],
    ["Completed orders", num(b.orders_done), num(p.orders_done), ""], ["Late days", num(b.late_days), num(p.late_days), ""],
    ["Shortage events", num(b.shortage_events), num(p.shortage_events), ""],
    ...COST_CATS.map(([k, label]) => [`  ${label}`, rm(b.cost[k]), rm(p.cost[k]), ""])];
});
</script>
<template>
  <div class="kpis">
    <KpiCard label="Total cost" :value="rm(K.total_cost)" kind="actual" :sub="K.scenario ? `Scenario ${K.scenario}` : ''" />
    <KpiCard label="On-time delivery" :value="pct(K.on_time_pct)" kind="actual" :sub="`${num(K.orders_done)} completed`" />
    <KpiCard label="Late days" :value="num(K.late_days)" kind="actual" sub="summed over completed orders" />
    <KpiCard label="Shortage events" :value="num(K.shortage_events)" kind="actual" sub="runs cut for missing material" />
    <KpiCard label="Replan time (95th percentile)" :value="isNum(L.p95) ? `${num(L.p95)} ms` : NA" :sub="isNum(L.replans) ? `${L.within_target}/${L.replans} within 2 s target` : ''" />
  </div>
  <div class="grid g-2">
    <UiCard title="Cost breakdown">
      <template #sub><span class="kind-legend"><KindTag kind="actual" /><span>RM, to date</span></span></template>
      <ChartsStackedBar :items="costItems(K.cost)" />
    </UiCard>
    <UiCard title="Replanning time" sub="milliseconds from event to new plan">
      <ChartsBarChart :points="lat" :y-fmt="(v: number) => num(v) + ' ms'" :target="2000" target-label="Target 2,000 ms" x-label="replans (latest 60)">
        <template #empty><EmptyState text="No replans yet." /></template>
      </ChartsBarChart>
    </UiCard>
  </div>
  <div class="grid g-2">
    <UiCard title="Total cost by day" sub="RM, actual">
      <ChartsLineChart :series="series('Total cost', 'total_cost')" :y-fmt="(v: number) => 'RM ' + num(v / 1000, 0) + 'k'"><template #empty><EmptyState :text="noHist" /></template></ChartsLineChart>
    </UiCard>
    <UiCard title="On-time delivery by day" sub="% of orders, actual">
      <ChartsLineChart :series="series('On-time delivery', 'on_time_pct')" :y-fmt="(v: number) => num(v) + '%'" :y-min="0"><template #empty><EmptyState :text="noHist" /></template></ChartsLineChart>
    </UiCard>
  </div>
  <div class="grid g-2">
    <UiCard title="Completed orders by day" sub="count, actual">
      <ChartsLineChart :series="series('Completed orders', 'orders_done')" integer><template #empty><EmptyState :text="noHist" /></template></ChartsLineChart>
    </UiCard>
    <UiCard title="Shortage events by day" sub="cumulative, actual">
      <ChartsLineChart :series="series('Shortage events', 'shortage_events')" integer><template #empty><EmptyState :text="noHist" /></template></ChartsLineChart>
    </UiCard>
  </div>
  <UiCard title="Comparison with the baseline client" :sub="base ? `from the last offline evaluation (${base.source}), scenario ${base.scenario}` : undefined">
    <div v-if="base" class="table-wrap">
      <table class="t">
        <thead><tr><th>Measure</th><th class="num">Baseline client</th><th class="num">Kenari Planner</th><th class="num">Difference</th></tr></thead>
        <tbody><tr v-for="(r, i) in baseRows" :key="i"><td>{{ r[0] }}</td><td class="num">{{ r[1] }}</td><td class="num">{{ r[2] }}</td><td class="num">{{ r[3] }}</td></tr></tbody>
      </table>
    </div>
    <EmptyState v-else text="No baseline result for this scenario yet. Run `python -m planner.benchmark` or `planner.evaluate` to add one." />
  </UiCard>
</template>
