<script setup lang="ts">
const CATS: Record<string, string> = { new: "New order", rush: "Rush order", changed: "Order changed", cancelled: "Cancellation" };
const p = defineProps<{ c: any }>();
const what = computed(() => {
  const c = p.c;
  let w = `${num(c.qty)} × ${c.product}, due day ${c.due}`;
  if (c.changes) w += " · " + Object.entries(c.changes).map(([k, v]: any) => `${k === "qty" ? "quantity" : "due day"} ${v[0]} → ${v[1]}`).join(", ");
  if (c.kind === "new" || c.kind === "rush") w += ` · ${rm(c.penalty)}/day if late`;
  return w;
});
const action = computed(() => p.c.kind === "cancelled" ? "No action: capacity and material go to other orders."
  : /late/.test(p.c.effect || "") ? "Consider priorities or overtime; see the job order queue." : "No action needed.");
</script>
<template>
  <article class="event">
    <div class="event-head">
      <span class="cat">{{ CATS[c.kind] || c.kind }}</span>
      <Chip :kind="c.kind === 'rush' || c.kind === 'cancelled' ? 'warning' : 'info'" :label="c.order" />
      <KindTag kind="actual" label="Order book" />
    </div>
    <div class="event-body">
      <span class="k">What happened</span><div class="small">{{ what }}</div>
      <span class="k">What changed</span><div class="small">{{ c.effect || "—" }}</div>
      <span class="k">Recommended action</span><div class="small">{{ action }}</div>
    </div>
  </article>
</template>
