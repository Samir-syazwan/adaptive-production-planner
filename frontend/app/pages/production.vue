<script setup lang="ts">
// 2. Production planning: job order queue, station Gantt, bottlenecks.
const { S, ui } = useKenari();
const route = useRoute();
const st = computed(() => ui.value.production);
watch(() => route.query.filter, (f) => { if (typeof f === "string") st.value.filter = f; }, { immediate: true });
const RISK: Record<string, number> = { late: 0, at_risk: 1, ok: 2 };
const SORTS: Record<string, (a: any, b: any) => number> = {
  risk: (a, b) => RISK[a.status] - RISK[b.status] || a.due - b.due || b.penalty - a.penalty,
  due: (a, b) => a.due - b.due, penalty: (a, b) => b.penalty - a.penalty, remaining: (a, b) => b.remaining - a.remaining,
  order: (a, b) => a.id.localeCompare(b.id), product: (a, b) => a.product.localeCompare(b.product), qty: (a, b) => b.qty - a.qty,
  finish: (a, b) => (a.projected ?? 99) - (b.projected ?? 99),
};
const match = (o: any, f: string) => f === "all" || (f === "rush" ? o.rush : o.status === f);
const rows = computed(() => {
  const q = (st.value.q || "").toLowerCase();
  return S.value.orders.filter((o: any) => match(o, st.value.filter) && (!q || `${o.id} ${o.product} ${o.product_name}`.toLowerCase().includes(q)))
    .sort(SORTS[st.value.sort] || SORTS.risk);
});
const count = (f: string) => S.value.orders.filter((o: any) => match(o, f)).length;
const FILTERS = [["all", "All"], ["late", "Late"], ["at_risk", "At risk"], ["ok", "On track"], ["rush", "Rush"]];
const COLS: [string, string, string?][] = [["Risk", "risk"], ["Order", "order"], ["Product", "product"], ["Qty", "qty", "num"], ["Remaining", "remaining", "num"],
  ["Due", "due"], ["Late penalty", "penalty", "num"], ["Work in progress by station", ""], ["Projected finish", "finish"], ["Planned today", ""], ["Why", ""]];
const bottlenecks = computed(() => S.value.stations.filter((x: any) => x.bottleneck));
const unfinished = computed(() => S.value.orders.filter((o: any) => !isNum(o.projected)));
</script>
<template>
  <UiCard title="Job order queue" :sub="`${rows.length} of ${S.orders.length} open orders`">
    <div class="toolbar">
      <input v-model="st.q" type="search" placeholder="Search order or product" aria-label="Search orders">
      <div class="seg" role="group" aria-label="Filter orders">
        <button v-for="[k, l] in FILTERS" :key="k" type="button" :aria-pressed="String(st.filter === k)" @click="st.filter = k">{{ l }} ({{ count(k) }})</button>
      </div>
      <label class="muted small">Sort
        <select v-model="st.sort">
          <option value="risk">Delivery risk</option><option value="due">Due day</option><option value="penalty">Late penalty</option><option value="remaining">Remaining units</option>
        </select>
      </label>
    </div>
    <div class="table-wrap">
      <table class="t">
        <thead><tr>
          <th v-for="[label, key, cls] in COLS" :key="label" :class="[cls, { sortable: key }]" :aria-sort="st.sort === key ? 'descending' : undefined" @click="key && (st.sort = key)">
            {{ label }}{{ st.sort === key ? " ▾" : "" }}
          </th>
        </tr></thead>
        <tbody>
          <tr v-for="o in rows" :key="o.id">
            <td><Chip :kind="o.status" /></td>
            <td class="nowrap"><strong>{{ o.id }}</strong> <span v-if="o.rush" class="tag">Rush</span></td>
            <td :data-tip="o.product_name">{{ o.product }}</td>
            <td class="num">{{ num(o.qty) }}</td><td class="num">{{ num(o.remaining) }}</td>
            <td class="nowrap">{{ o.days_left < 0 ? `Day ${o.due} · ${-o.days_left} d overdue` : `Day ${o.due} · ${o.days_left} d left` }}</td>
            <td class="num">{{ rm(o.penalty) }}/day</td>
            <td><RouteBars :progress="o.progress" :qty="o.qty" /></td>
            <td class="nowrap">{{ isNum(o.projected) ? `Day ${o.projected}` : "Not within scenario" }}</td>
            <td class="small minw-150">{{ o.today.length ? o.today.map((r: any) => `${r.station} ${num(r.expected)}`).join(", ") : "—" }}</td>
            <td class="why small">{{ o.reason || (o.status === "late" ? "Past due date" : "") }}</td>
          </tr>
          <tr v-if="!rows.length"><td colspan="11"><EmptyState text="No orders match this filter." /></td></tr>
        </tbody>
      </table>
    </div>
  </UiCard>
  <UiCard :title="`Station schedule for day ${S.header.day}`">
    <template #sub><span class="kind-legend"><KindTag kind="planned" /><span>Runs execute in station order; units flow downstream the same day</span></span></template>
    <ChartsGanttChart :stations="S.stations" />
  </UiCard>
  <UiCard title="Bottlenecks and scheduling issues">
    <ul v-if="bottlenecks.length || unfinished.length || S.dryrun?.n_differences" class="list">
      <li v-for="b in bottlenecks" :key="b.id" class="alert-row"><Chip kind="warning" label="Bottleneck" />
        <span class="txt">{{ b.id }} {{ b.name }}: {{ mins(b.planned_min) }} planned, no spare capacity today{{ b.overtime ? ` (with ${b.overtime} min overtime)` : "" }}.</span></li>
      <li v-if="unfinished.length" class="alert-row"><Chip kind="critical" label="Incomplete" />
        <span class="txt">{{ unfinished.length }} order(s) not projected to finish within the scenario: {{ unfinished.slice(0, 6).map((o: any) => o.id).join(", ") }}.</span></li>
      <li v-if="S.dryrun?.ok && S.dryrun.n_differences" class="alert-row"><Chip kind="warning" label="Conflict" />
        <span class="txt">The simulator dry run differs from the plan on {{ S.dryrun.n_differences }} run(s) (see AI Planner & Events).</span></li>
    </ul>
    <EmptyState v-else text="No bottlenecks or conflicts in today's plan." />
  </UiCard>
</template>
