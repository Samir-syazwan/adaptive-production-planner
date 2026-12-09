<script setup lang="ts">
// Data-kind tag: Actual (simulator), Planned (today's plan), Forecast (projection), AI-estimated (read from messages).
const KIND: Record<string, string> = { actual: "Actual", planned: "Planned", forecast: "Forecast", ai: "AI-estimated" };
const TIP: Record<string, string> = {
  actual: "Reported by the factory simulator", planned: "Today's plan from Kenari Planner",
  forecast: "Projected by the planner to the end of the scenario", ai: "Read by AI from inbox messages; may be an estimate",
};
defineProps<{ kind: string; label?: string }>();
</script>
<template>
  <span :class="['tag', kind]" :data-tip="TIP[kind]">{{ label || KIND[kind] || kind }}</span>
</template>
