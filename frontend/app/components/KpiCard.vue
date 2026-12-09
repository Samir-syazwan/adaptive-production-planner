<script setup lang="ts">
const p = defineProps<{ label: string; value: string; sub?: string; kind?: string; to?: string; tip?: string }>();
</script>
<template>
  <NuxtLink v-if="to" :to="to" class="kpi" :data-tip="tip">
    <span class="label"><span>{{ label }}</span><KindTag v-if="kind" :kind="kind" /></span>
    <span class="value">{{ value }}</span><span class="sub">{{ sub }}</span>
  </NuxtLink>
  <div v-else class="kpi" :data-tip="tip">
    <span class="label"><span>{{ label }}</span><KindTag v-if="kind" :kind="kind" /></span>
    <span class="value">{{ value }}</span><span class="sub">{{ sub }}</span>
  </div>
</template>
