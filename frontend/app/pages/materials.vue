<script setup lang="ts">
// 3. Material & inventory: stock, demand, incoming, projected balance, purchase decisions; click a row for details.
const { S, ui } = useKenari();
const st = computed(() => ui.value.materials);
const rows = computed(() => {
  const q = (st.value.q || "").toLowerCase();
  return S.value.materials.filter((m: any) => (!st.value.only || m.short_after || m.buys.length || m.on_order.some((p: any) => p.delayed) || m.phase_out)
    && (!q || `${m.id} ${m.name}`.toLowerCase().includes(q)));
});
const COLS = ["Material", "Current stock", "Demand (orders + forecast)", "Incoming (on order)", "Projected balance (min / end)", "Shortage risk", "Purchase decision"];
function toggle(id: string) { st.value.open = st.value.open === id ? null : id; }
</script>
<template>
  <UiCard title="Material & inventory">
    <template #sub><span class="kind-legend"><KindTag kind="actual" label="Stock: actual" /><KindTag kind="forecast" label="Demand & balance: forecast" /></span></template>
    <div class="toolbar">
      <input v-model="st.q" type="search" placeholder="Search code or name" aria-label="Search materials">
      <label class="small"><input v-model="st.only" type="checkbox"> Only shortage risks, purchases and delays</label>
      <span class="muted small">Click a row for the projection, suppliers and the reason for each purchase.</span>
    </div>
    <div class="table-wrap">
      <table class="t">
        <thead><tr><th v-for="(c, i) in COLS" :key="c" :class="{ num: i && i < 5 }">{{ c }}</th></tr></thead>
        <tbody>
          <template v-for="m in rows" :key="m.id">
            <tr :class="['row-click', { open: st.open === m.id }]" :aria-expanded="String(st.open === m.id)" @click="toggle(m.id)">
              <td><strong>{{ m.id }}</strong><div class="muted small">{{ m.name }}</div><span v-if="m.phase_out" class="tag">Phasing out (ECN)</span></td>
              <td class="num">{{ units(m.stock) }}</td>
              <td class="num">{{ num(m.need_known) }} + {{ num(m.need_forecast) }}</td>
              <td class="num">{{ units(m.incoming) }}</td>
              <td class="num">{{ num(m.min_balance) }} / {{ num(m.end_balance) }}</td>
              <td>
                <Chip v-if="m.short_after" kind="critical" :label="m.short_after[0] === m.short_after[1] ? `Short day ${m.short_after[0]}` : `Short days ${m.short_after[0]}–${m.short_after[1]}`" />
                <Chip v-else-if="m.first_short !== null" kind="good" label="Fixed by today's buys" />
                <Chip v-else kind="good" label="Covered" />
              </td>
              <td class="small">
                <template v-if="m.buys.length"><div v-for="(b, i) in m.buys" :key="i">{{ b.expedite ? "Expedite" : "Buy" }} {{ num(b.qty) }} · {{ b.supplier }} → day {{ b.arrival }}</div></template>
                <template v-else>—</template>
              </td>
            </tr>
            <tr v-if="st.open === m.id"><td colspan="7"><MaterialDetail :m="m" /></td></tr>
          </template>
          <tr v-if="!rows.length"><td colspan="7"><EmptyState text="No materials match. Clear the filter to see all materials." /></td></tr>
        </tbody>
      </table>
    </div>
  </UiCard>
</template>
