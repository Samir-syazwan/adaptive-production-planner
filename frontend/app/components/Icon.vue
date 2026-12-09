<script setup lang="ts">
// Simple line icons (paths only; colour comes from CSS).
const ICONS: Record<string, string> = {
  overview: "M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 3v6h8V3z",
  production: "M3 6h18M3 12h12M3 18h7M18 15l3 3-3 3",
  materials: "M21 8l-9-5-9 5 9 5 9-5zM3 8v8l9 5 9-5V8M12 13v8",
  machines: "M4 20h16M6 20V9l4 3V9l4 3V5h4v15",
  events: "M12 3v3M12 18v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M3 12h3M18 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1M9 12a3 3 0 106 0 3 3 0 10-6 0",
  reports: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  sun: "M12 4V2M12 22v-2M4 12H2M22 12h-2M5 5l-1.4-1.4M20.4 20.4L19 19M5 19l-1.4 1.4M20.4 3.6L19 5M8 12a4 4 0 108 0 4 4 0 10-8 0",
  moon: "M20 14.5A8 8 0 019.5 4 7 7 0 1020 14.5z",
  collapse: "M15 6l-6 6 6 6",
  expand: "M9 6l6 6-6 6",
  menu: "M3 6h18M3 12h18M3 18h18",
  alert: "M12 9v4M12 17h.01M10.3 3.9L2 18a2 2 0 001.7 3h16.6a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z",
  graph: "M5 5h4v4H5zM15 5h4v4h-4zM10 15h4v4h-4zM7 9v3h10V9M12 12v3",
};
defineProps<{ name: string }>();
</script>
<template>
  <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path :d="ICONS[name] || ''" /></svg>
</template>
