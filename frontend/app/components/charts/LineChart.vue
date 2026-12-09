<script setup lang="ts">
// Line chart over days. series: [{name, color, points:[{x, y}], dashed}]
type Series = { name: string; color: string; points: { x: number; y: number | null }[]; dashed?: boolean };
const p = withDefaults(defineProps<{ series: Series[]; height?: number; width?: number; yFmt?: (v: number) => string; yMin?: number;
  target?: number; targetLabel?: string; xLabel?: string; integer?: boolean }>(),
  { height: 200, width: 640, yFmt: (v: number) => num(v), xLabel: "Working day", integer: false });
const L = 56, R = 12, T = 12, B = 30;
const g = computed(() => {
  const pts = p.series.flatMap((s) => s.points.filter((q) => isNum(q.y))) as { x: number; y: number }[];
  if (!pts.length) return null;
  const xs = pts.map((q) => q.x), ys = pts.map((q) => q.y).concat(isNum(p.target) ? [p.target] : []);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const y0 = isNum(p.yMin) ? p.yMin : Math.min(0, ...ys);
  let y1 = Math.max(...ys) * 1.08 || 1;
  if (p.integer) y1 = Math.max(4, Math.ceil(y1 / 4) * 4);
  const X = (x: number) => L + ((x - x0) / Math.max(1, x1 - x0)) * (p.width - L - R);
  const Y = (y: number) => T + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (p.height - T - B);
  const yTicks = [0, 1, 2, 3, 4].map((i) => { const v = y0 + ((y1 - y0) * i) / 4; return { y: Y(v), label: p.yFmt(v) }; });
  const step = Math.max(1, Math.ceil((x1 - x0) / 12));
  const xTicks: { x: number; label: string }[] = [];
  for (let x = x0; x <= x1; x += step) xTicks.push({ x: X(x), label: String(x) });
  const lines = p.series.map((s) => {
    const q = s.points.filter((r) => isNum(r.y)) as { x: number; y: number }[];
    return { ...s, d: q.map((r, i) => `${i ? "L" : "M"}${X(r.x).toFixed(1)},${Y(r.y).toFixed(1)}`).join(""),
      dots: q.map((r) => ({ cx: X(r.x), cy: Y(r.y), tip: `${s.name}, day ${r.x}: ${p.yFmt(r.y)}` })) };
  });
  return { yTicks, xTicks, lines, ty: isNum(p.target) ? Y(p.target) : null };
});
</script>
<template>
  <div v-if="g">
    <svg :viewBox="`0 0 ${width} ${height}`" width="100%" role="img" preserveAspectRatio="xMidYMid meet">
      <g v-for="(t, i) in g.yTicks" :key="'y' + i">
        <line :x1="L" :x2="width - R" :y1="t.y" :y2="t.y" stroke="var(--grid)" />
        <text :x="L - 6" :y="t.y + 3" text-anchor="end">{{ t.label }}</text>
      </g>
      <text v-for="(t, i) in g.xTicks" :key="'x' + i" :x="t.x" :y="height - 12" text-anchor="middle">{{ t.label }}</text>
      <text :x="width - R" :y="height - 1" text-anchor="end">{{ xLabel }}</text>
      <template v-if="g.ty !== null">
        <line :x1="L" :x2="width - R" :y1="g.ty" :y2="g.ty" stroke="var(--critical)" stroke-dasharray="4 4" />
        <text :x="width - R" :y="g.ty - 4" text-anchor="end" class="lbl-strong">{{ targetLabel || "Target" }}</text>
      </template>
      <g v-for="(s, i) in g.lines" :key="'s' + i">
        <path :d="s.d" fill="none" :stroke="s.color" stroke-width="2" :stroke-dasharray="s.dashed ? '5 4' : undefined" stroke-linejoin="round" />
        <circle v-for="(d, j) in s.dots" :key="j" :cx="d.cx" :cy="d.cy" r="3.5" :fill="s.color" stroke="var(--surface)" stroke-width="2" :data-tip="d.tip" />
      </g>
    </svg>
    <ChartsChartLegend v-if="series.length > 1" :items="series.map((s) => ({ color: s.color, label: s.name, dashed: s.dashed }))" />
  </div>
  <slot v-else name="empty" />
</template>
