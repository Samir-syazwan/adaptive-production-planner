<script setup lang="ts">
// Parts of a whole (e.g. cost by category) with a legend carrying the values.
const p = withDefaults(defineProps<{ items: { label: string; color: string; value: number }[]; fmt?: (v: number) => string }>(), { fmt: (v: number) => rm(v) });
const W = 640;
const total = computed(() => p.items.reduce((a, i) => a + (i.value || 0), 0));
const segs = computed(() => {
  let x = 0;
  return p.items.filter((i) => i.value).map((i) => {
    const w = (W * i.value) / total.value;
    const s = { x: x + 1, w: Math.max(0, w - 2), color: i.color, tip: `${i.label}: ${p.fmt(i.value)} (${num((100 * i.value) / total.value, 1)}%)` };
    x += w;
    return s;
  });
});
</script>
<template>
  <div>
    <svg :viewBox="`0 0 ${W} 34`" width="100%" role="img" preserveAspectRatio="xMidYMid meet">
      <rect v-if="!total" x="0" y="6" :width="W" height="22" rx="4" fill="var(--track)" />
      <rect v-for="(s, i) in segs" :key="i" :x="s.x" y="6" :width="s.w" height="22" rx="4" :fill="s.color" :data-tip="s.tip" />
    </svg>
    <ChartsChartLegend :items="items.map((i) => ({ color: i.color, label: `${i.label} ${fmt(i.value)}` }))" />
  </div>
</template>
