<script setup lang="ts">
defineProps<{ progress: { station: string; done: number }[]; qty: number }>();
</script>
<template>
  <div class="route">
    <div v-for="p in progress" :key="p.station" class="st" :data-tip="`${p.station}: ${num(p.done)} of ${num(qty)} good units done (actual)`">
      <div class="lbl">{{ p.station }}</div>
      <div class="bar"><div class="fill" :style="{ width: `${Math.min(100, (100 * p.done) / Math.max(1, qty))}%` }" /></div>
    </div>
  </div>
</template>
