<script setup lang="ts">
// Station timeline for today (planned): runs, setups, capacity limit and overtime window.
const p = defineProps<{ stations: any[] }>();
const GW = 1180, rowH = 34, L = 190, R = 14, T = 22;
const g = computed(() => {
  const maxMin = Math.max(...p.stations.map((st) => Math.max(st.capacity_today + st.overtime, st.planned_min, st.nominal)), 60);
  const X = (m: number) => L + (m / maxMin) * (GW - L - R);
  const height = T + p.stations.length * rowH + 22;
  const grid: { x: number; label: string }[] = [];
  for (let m = 0; m <= maxMin; m += 120) grid.push({ x: X(m), label: String(m) });
  const rows = p.stations.map((st, i) => {
    const y = T + i * rowH;
    return {
      y, label: `${st.id} ${st.name.length > 24 ? st.name.slice(0, 23) + "…" : st.name}`, capX: X(st.capacity_today), x0: X(0),
      capTip: `${st.id}: ${num(st.capacity_today)} min available today${st.status !== "UP" ? " (estimated, station " + st.status.toLowerCase() + ")" : ""}`,
      ot: st.overtime ? { x: X(st.capacity_today), w: X(st.capacity_today + st.overtime) - X(st.capacity_today), tip: `Overtime window: ${st.overtime} min (RM 3/min)` } : null,
      segs: st.gantt.map((s: any) => {
        const w = Math.max(1.5, X(s.end) - X(s.start));
        return s.kind === "setup"
          ? { setup: true, x: X(s.start), w, tip: `Setup for ${s.product}: ${num(s.end - s.start)} min (product change)` }
          : { setup: false, x: X(s.start) + 0.5, w: Math.max(1, w - 1), label: w > 46 ? s.order : "", tip: `${s.order} · ${s.product}: ${num(s.qty)} units, minute ${num(s.start)}–${num(s.end)}` };
      }),
    };
  });
  return { height, grid, rows };
});
</script>
<template>
  <div>
    <svg :viewBox="`0 0 ${GW} ${g.height}`" width="100%" role="img" preserveAspectRatio="xMidYMid meet">
      <g v-for="(m, i) in g.grid" :key="'g' + i">
        <line :x1="m.x" :x2="m.x" :y1="T - 6" :y2="g.height - 20" stroke="var(--grid)" />
        <text :x="m.x" :y="g.height - 6" text-anchor="middle">{{ m.label }}</text>
      </g>
      <text :x="GW - R" y="12" text-anchor="end">minutes from shift start</text>
      <g v-for="(r, i) in g.rows" :key="'r' + i">
        <text x="8" :y="r.y + 20" class="lbl-strong">{{ r.label }}</text>
        <rect :x="r.x0" :y="r.y + 6" :width="r.capX - r.x0" height="20" rx="4" fill="var(--track)" :data-tip="r.capTip" />
        <rect v-if="r.ot" :x="r.ot.x" :y="r.y + 6" :width="r.ot.w" height="20" fill="none" stroke="var(--text-3)" stroke-dasharray="3 3" rx="4" :data-tip="r.ot.tip" />
        <template v-for="(s, j) in r.segs" :key="j">
          <rect v-if="s.setup" :x="s.x" :y="r.y + 9" :width="s.w" height="14" fill="var(--unavailable)" rx="2" :data-tip="s.tip" />
          <template v-else>
            <rect :x="s.x" :y="r.y + 6" :width="s.w" height="20" rx="3" fill="var(--series-1)" :data-tip="s.tip" />
            <text v-if="s.label" :x="s.x + 4.5" :y="r.y + 20" class="on-bar">{{ s.label }}</text>
          </template>
        </template>
        <line :x1="r.capX" :x2="r.capX" :y1="r.y + 3" :y2="r.y + 29" stroke="var(--text)" stroke-width="1.5" />
      </g>
    </svg>
    <ChartsChartLegend :items="[{ color: 'var(--series-1)', label: 'Production run (planned)' }, { color: 'var(--unavailable)', label: 'Setup (product change)' },
      { color: 'var(--track)', label: 'Available capacity today' }, { color: 'transparent', label: '┆ Overtime window', dashed: true }, { color: 'var(--text)', label: 'Capacity limit' }]" />
  </div>
</template>
