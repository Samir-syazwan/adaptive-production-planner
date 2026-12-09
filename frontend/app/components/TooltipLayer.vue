<script setup lang="ts">
// One tooltip for every element with a data-tip attribute (text only).
const text = ref(""), x = ref(0), y = ref(0), show = ref(false);
const el = ref<HTMLElement | null>(null);
function move(e: MouseEvent) {
  const t = (e.target as HTMLElement)?.closest?.("[data-tip]");
  const tip = t?.getAttribute("data-tip");
  if (!tip) { show.value = false; return; }
  text.value = tip;
  show.value = true;
  const w = el.value?.offsetWidth || 200, h = el.value?.offsetHeight || 30;
  x.value = Math.min(e.clientX + 12, window.innerWidth - w - 8);
  y.value = Math.min(e.clientY + 14, window.innerHeight - h - 8);
}
onMounted(() => document.addEventListener("mousemove", move));
onBeforeUnmount(() => document.removeEventListener("mousemove", move));
</script>
<template>
  <div ref="el" :class="['tooltip', { hidden: !show }]" role="tooltip" :style="{ left: x + 'px', top: y + 'px' }">{{ text }}</div>
</template>
