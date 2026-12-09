<script setup lang="ts">
const p = defineProps<{ m: any }>();
const projection = computed(() => [
  { name: "Projected stock after today's purchases (forecast)", color: "var(--series-1)", points: p.m.level.map((l: any) => ({ x: l.day, y: l.value })) },
  { name: "Without today's purchases (forecast)", color: "var(--text-3)", dashed: true, points: p.m.level.map((l: any) => ({ x: l.day, y: l.before })) },
]);
</script>
<template>
  <div class="detail">
    <div class="grid g-2">
      <div>
        <h4>Projected stock (units)</h4>
        <ChartsLineChart v-if="m.level.length" :series="projection" :height="170" :target="0" target-label="Zero stock (below = shortage)">
          <template #empty><EmptyState text="No projection available." /></template>
        </ChartsLineChart>
        <EmptyState v-else text="No projection available." />
      </div>
      <div class="grid">
        <div>
          <h4>Purchasing recommendation</h4>
          <ul v-if="m.reasons.length" class="list">
            <li v-for="(r, i) in m.reasons" :key="i" class="alert-row">
              <Chip :kind="r.expedite ? 'warning' : 'info'" :label="r.expedite ? 'Expedite' : 'Purchase'" />
              <span class="txt">{{ r.text }}</span><span class="small muted nowrap">Est. RM {{ num(r.est_cost) }}</span>
            </li>
          </ul>
          <p v-else class="muted small">No purchase today: stock and open orders cover the projected need.</p>
        </div>
        <div><h4>Affected orders</h4><p class="small">{{ m.used_by.length ? m.used_by.join(", ") : "No open orders use this material." }}</p></div>
      </div>
    </div>
    <div class="grid g-2">
      <div>
        <h4>Incoming: promised vs estimated arrival</h4>
        <table v-if="m.on_order.length" class="t">
          <thead><tr><th>PO</th><th>Supplier</th><th>Quantity</th><th>Promised arrival</th><th>Estimated arrival</th></tr></thead>
          <tbody>
            <tr v-for="po in m.on_order" :key="po.id">
              <td>{{ po.id }}</td><td>{{ po.supplier }}</td><td class="num">{{ num(po.qty) }}</td><td>Day {{ po.promised }}</td>
              <td>Day {{ po.expected }} <Chip v-if="po.delayed" kind="warning" :label="`${po.expected - po.promised} d late (from messages)`" /><Chip v-else kind="good" label="On time" /></td>
            </tr>
          </tbody>
        </table>
        <EmptyState v-else text="No open purchase orders." />
      </div>
      <div>
        <h4>Supplier options</h4>
        <table v-if="m.suppliers.length" class="t">
          <thead><tr><th>Supplier</th><th>Lead time</th><th>MOQ</th><th>Order multiple</th><th>Unit price</th></tr></thead>
          <tbody>
            <tr v-for="o in m.suppliers" :key="o.supplier">
              <td>{{ o.supplier }}</td><td>{{ o.lead_days }} working days</td><td class="num">{{ num(o.moq) }}</td><td class="num">{{ num(o.multiple) }}</td><td class="num">RM {{ num(o.unit_price, 2) }}</td>
            </tr>
          </tbody>
        </table>
        <EmptyState v-else text="No supplier options." />
      </div>
    </div>
  </div>
</template>
