<script setup lang="ts">
// Vertical bars (e.g. replan time per replan) with an optional target line.
type P = { label: string; y: number; color?: string | null; tip?: string };
const p = withDefaults(defineProps<{ points: P[]; height?: number; width?: number; yFmt?: (v: number) => string; target?: number;
  targetLabel?: string; color?: string; xLabel?: string }>(), { height: 180, width: 640, yFmt: (v: number) => num(v), color: "var(--series-1)" });
const L = 52, R = 10, T = 12, B = 26;
const g = computed(() => {
  if (!p.points.length) return null;
  const y1 = Math.max(...p.points.map((q) => q.y), isNum(p.target) ? p.target : 0) * 1.1 || 1;
  const bw = (p.width - L - R) / p.points.length;
  const Y = (y: number) => T + (1 - y / y1) * (p.height - T - B);
  const every = Math.max(1, Math.ceil(p.points.length / 14));
  return {
    ticks: [0, 1, 2, 3, 4].map((i) => ({ y: Y((y1 * i) / 4), label: p.yFmt((y1 * i) / 4) })),
    bars: p.points.map((q, i) => ({ x: L + i * bw + Math.min(2, bw * 0.15), y: Y(q.y), w: Math.max(1, bw - Math.min(4, bw * 0.3)),
      h: Math.max(1, Y(0) - Y(q.y)), rx: Math.min(3, bw / 4), fill: q.color || p.color, tip: q.tip || `${q.label}: ${p.yFmt(q.y)}`,
      lx: L + i * bw + bw / 2, label: i % every === 0 ? q.label : "" })),
    ty: isNum(p.target) ? Y(p.target) : null,
  };
});
</script>
<template>
  <svg v-if="g" :viewBox="`0 0 ${width} ${height}`" width="100%" role="img" preserveAspectRatio="xMidYMid meet">
    <g v-for="(t, i) in g.ticks" :key="'t' + i">
      <line :x1="L" :x2="width - R" :y1="t.y" :y2="t.y" stroke="var(--grid)" />
      <text :x="L - 6" :y="t.y + 3" text-anchor="end">{{ t.label }}</text>
    </g>
    <g v-for="(b, i) in g.bars" :key="'b' + i">
      <rect :x="b.x" :y="b.y" :width="b.w" :height="b.h" :rx="b.rx" :fill="b.fill" :data-tip="b.tip" />
      <text v-if="b.label" :x="b.lx" :y="height - 10" text-anchor="middle">{{ b.label }}</text>
    </g>
    <text v-if="xLabel" :x="width - R" :y="height - 0.5" text-anchor="end">{{ xLabel }}</text>
    <template v-if="g.ty !== null">
      <line :x1="L" :x2="width - R" :y1="g.ty" :y2="g.ty" stroke="var(--critical)" stroke-dasharray="4 4" />
      <text :x="width - R" :y="g.ty - 4" text-anchor="end" class="lbl-strong">{{ targetLabel || "Target" }}</text>
    </template>
  </svg>
  <slot v-else name="empty" />
</template>
