<script setup lang="ts">
// Where today's run of the LangGraph replanning workflow stands.
const { S } = useKenari();
const W = computed(() => S.value.workflow);
const idx = computed(() => W.value.steps.findIndex((s: any) => s.id === W.value.at));
const stateText = computed(() => ({ waiting: "Paused at the approval gate: waiting for a planner decision", done: "Today's plan is committed", ready: "Plan ready; it is committed shortly before the day ends" } as Record<string, string>)[W.value.state] || "");
function cls(i: number) {
  if (W.value.state === "done" || i < idx.value) return "done";
  if (i === idx.value) return W.value.state === "waiting" ? "waiting" : "current";
  return "";
}
</script>
<template>
  <UiCard title="Planning workflow">
    <template #sub><span class="kind-legend"><span class="tag planned">LangGraph</span><span class="muted small">{{ W.runs }} run(s) this session</span></span></template>
    <ol class="workflow">
      <li v-for="(s, i) in W.steps" :key="s.id" :class="cls(i)" :data-tip="s.note">
        <span class="wf-dot" aria-hidden="true" /><span class="wf-label">{{ s.label }}</span>
      </li>
    </ol>
    <p class="small muted wf-state">{{ stateText }}</p>
  </UiCard>
</template>
