<script setup lang="ts">
// 4. Machine monitoring: status, capacity, workload and the 7-day capacity outlook per station.
const { S } = useKenari();
const workload = computed(() => S.value.stations.map((st: any) => ({ label: st.id, y: st.planned_min, color: st.bottleneck ? "var(--warning)" : null,
  tip: `${st.id}: ${num(st.planned_min)} min planned of ${num(st.capacity_today + st.overtime)} available` })));
</script>
<template>
  <div class="kind-legend"><KindTag kind="planned" /><span>today's plan · </span><KindTag kind="ai" /><span>capacity loss read from messages · </span><KindTag kind="actual" /><span>executed results</span></div>
  <div class="stations">
    <div v-for="st in S.stations" :key="st.id" :class="['station', { bottleneck: st.bottleneck }]">
      <div class="station-top"><span class="station-name">{{ st.id }} {{ st.name }}</span><Chip :kind="st.status" /></div>
      <UtilBar :planned="st.planned_min" :capacity="st.capacity_today" :overtime="st.overtime" />
      <div class="metrics">
        <div class="metric" :data-tip="st.status !== 'UP' ? 'Estimated: the exact loss comes from messages' : 'Nominal capacity'"><div class="k">Available today</div><div class="v">{{ mins(st.capacity_today) }}</div></div>
        <div class="metric" data-tip="Today's plan"><div class="k">Planned</div><div class="v">{{ mins(st.planned_min) }}{{ isNum(st.utilization) ? ` (${st.utilization}%)` : "" }}</div></div>
        <div class="metric"><div class="k">Remaining</div><div class="v">{{ mins(st.left_today) }}</div></div>
        <div class="metric" data-tip="RM 3 per minute, max 120 min"><div class="k">Overtime</div><div class="v">{{ st.overtime ? mins(st.overtime) : "None" }}</div></div>
        <div class="metric" data-tip="Setup time is charged when the product changes"><div class="k">Setups planned</div><div class="v">{{ st.setups_planned }} × {{ st.setup_min }} min</div></div>
        <div class="metric"><div class="k">Nominal capacity</div><div class="v">{{ mins(st.nominal) }}</div></div>
      </div>
      <div>
        <div class="muted small">Available capacity, next 7 days (today from the factory; later days estimated from messages)</div>
        <ChartsCapacityStrip :strip="st.strip" />
      </div>
      <div class="small">{{ st.back_day ? `Full capacity again: day ${st.back_day}${st.estimate && st.estimate !== "confirmed" ? " (estimate)" : ""}` : st.status !== "UP" ? "Return to service: not known yet" : "No capacity loss expected" }}</div>
      <div class="small muted"><KindTag kind="actual" /> {{ st.actual ? `Day ${st.actual.day} executed: ${mins(st.actual.used)} used of ${mins(st.actual.capacity)}` : "Executed minutes are reported only with the manual clock" }}</div>
    </div>
  </div>
  <UiCard title="Station workload today" sub="planned minutes; amber = no spare capacity">
    <ChartsBarChart :points="workload" :height="220" :width="1180" x-label="minutes planned today" />
  </UiCard>
</template>
