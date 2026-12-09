<script setup lang="ts">
const p = defineProps<{ planned: number; capacity: number; overtime: number }>();
const total = computed(() => Math.max(p.capacity + p.overtime, p.planned, 1));
const used = computed(() => Math.min(p.planned, p.capacity));
const ot = computed(() => Math.max(0, p.planned - p.capacity));
const tip = computed(() => `Planned ${num(p.planned)} of ${num(p.capacity)} min available${p.overtime ? ` + ${p.overtime} min overtime` : ""}`);
</script>
<template>
  <div class="bar" :data-tip="tip">
    <div class="fill" :style="{ width: `${(100 * used) / total}%` }" />
    <div v-if="ot > 0" class="fill ot" :style="{ width: `${(100 * ot) / total}%` }" />
  </div>
</template>
