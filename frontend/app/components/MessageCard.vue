<script setup lang="ts">
const CATS: Record<string, string> = { breakdown: "Breakdown", supplier_delay: "Supplier delay", ecn: "Engineering change (ECN)", quality_hold: "Quality hold",
  yield_drop: "Yield drop", order_change: "Customer message", other: "Other" };
const p = defineProps<{ c: any }>();
const unconfirmed = computed(() => p.c.certainty && p.c.certainty !== "confirmed");
const action = computed(() => {
  const c = p.c;
  if (c.status === "held") return "Review the message: apply it only if it is genuine.";
  if (c.status === "unusable") return "Check the message and enter the facts manually if needed.";
  const need = (c.flags || []).find((f: string) => f.startsWith("Needs"));
  if (need) return need.replace("Needs human review: ", "Review: ");
  if (unconfirmed.value) return "Confirm the estimate with the sender; the plan already includes a safety margin.";
  return c.status === "info" ? "No action: the order book is already updated." : "No action needed: applied to the plan automatically.";
});
</script>
<template>
  <article class="event">
    <div class="event-head">
      <span class="cat">{{ CATS[c.category] || c.category || "Message" }}</span>
      <Chip :kind="c.status" />
      <KindTag v-if="c.source" :kind="c.source === 'llm' ? 'ai' : 'planned'" :label="c.source === 'llm' ? 'Read by AI' : 'Read by rules'" />
      <Chip v-if="unconfirmed" kind="warning" :label="c.certainty === 'vague' ? 'Unconfirmed: vague' : 'Unconfirmed estimate'" />
      <Chip v-if="c.provisional" kind="info" label="AI review pending" />
      <Chip v-if="c.suspicious" kind="critical" label="Possible manipulation" />
      <span class="muted small">{{ c.id }} · {{ c.sender || "unknown" }} · {{ c.channel || "" }}</span>
    </div>
    <div class="event-body">
      <span class="k">What happened</span>
      <div><div v-if="c.summary && c.status !== 'held'">{{ c.summary }}</div><div class="quote small">{{ c.text }}</div></div>
      <span class="k">What is affected</span>
      <div class="small">{{ c.affected?.length ? c.affected.join(" · ") : c.status === "held" ? "Nothing yet: not used in the plan" : "—" }}</div>
      <span class="k">What changed</span><div class="small">{{ c.effect || "—" }}</div>
      <span class="k">Recommended action</span><div class="small">{{ action }}</div>
    </div>
  </article>
</template>
