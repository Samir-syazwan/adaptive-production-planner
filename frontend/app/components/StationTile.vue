<script setup lang="ts">
defineProps<{ st: any }>();
</script>
<template>
  <NuxtLink to="/machines" :class="['station', 'station-link', { bottleneck: st.bottleneck }]">
    <div class="station-top"><span class="station-name">{{ st.id }} {{ st.name }}</span><Chip :kind="st.status" /></div>
    <UtilBar :planned="st.planned_min" :capacity="st.capacity_today" :overtime="st.overtime" />
    <div class="muted small">
      {{ mins(st.planned_min) }} planned of {{ mins(st.capacity_today) }}<template v-if="st.overtime"> · OT {{ st.overtime }} min</template><template v-if="st.bottleneck"> · bottleneck</template>
    </div>
  </NuxtLink>
</template>
