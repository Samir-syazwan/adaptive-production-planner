<script setup lang="ts">
defineProps<{ items: { color: string; label: string; dashed?: boolean }[] }>();
</script>
<template>
  <div class="legend">
    <span v-for="(i, k) in items" :key="k"><span class="sw" :style="{ background: i.color, border: i.dashed ? '1px dashed var(--text-3)' : 'none' }" />{{ i.label }}</span>
  </div>
</template>
