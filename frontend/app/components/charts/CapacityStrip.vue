<script setup lang="ts">
// 7-day available capacity (today from the factory; later days estimated from messages).
const p = defineProps<{ strip: { day: number; date?: string; available: number; nominal: number }[] }>();
const bw = 22, gap = 5, Hh = 40;
const w = computed(() => p.strip.length * (bw + gap));
const bars = computed(() => p.strip.map((d, i) => ({ x: i * (bw + gap), ha: Math.round((Hh * d.available) / d.nominal), day: d.day,
  low: d.available < d.nominal, tip: `Day ${d.day}${d.date ? " (" + d.date + ")" : ""}: ${num(d.available)} of ${num(d.nominal)} min${i ? " (estimated)" : ""}` })));
</script>
<template>
  <svg :viewBox="`0 0 ${w} ${Hh + 14}`" :width="w" :height="Hh + 14" role="img">
    <g v-for="(b, i) in bars" :key="i" :data-tip="b.tip">
      <rect :x="b.x" y="0" :width="bw" :height="Hh" rx="3" fill="var(--track)" />
      <rect v-if="b.ha > 0" :x="b.x" :y="Hh - b.ha" :width="bw" :height="b.ha" rx="3" :fill="b.low ? 'var(--warning)' : 'var(--series-1)'" />
      <text :x="b.x + bw / 2" :y="Hh + 12" text-anchor="middle">{{ b.day }}</text>
    </g>
  </svg>
</template>
