<script setup lang="ts">
// Status chip: colour is never the only signal (dot + label).
const STATUS: Record<string, [string, string]> = {
  UP: ["good", "Up"], DEGRADED: ["warning", "Degraded"], DOWN: ["critical", "Down"],
  late: ["critical", "Late"], at_risk: ["warning", "At risk"], ok: ["good", "On track"],
  applied: ["good", "Applied"], approved: ["good", "Approved"], held: ["warning", "Held for review"],
  info: ["unavailable", "Information"], unusable: ["critical", "Needs review"], rejected: ["unavailable", "Rejected"],
};
const p = defineProps<{ kind: string; label?: string }>();
const cls = computed(() => (STATUS[p.kind] || [p.kind, p.kind])[0]);
const text = computed(() => p.label || (STATUS[p.kind] || [p.kind, p.kind])[1]);
</script>
<template>
  <span :class="['chip', cls]"><span class="dot" aria-hidden="true" />{{ text }}</span>
</template>
