<script setup lang="ts">
defineProps<{ title: string; sub?: string }>();
</script>
<template>
  <section class="card">
    <div class="card-head">
      <h2>{{ title }}</h2>
      <slot name="sub"><span v-if="sub" class="muted">{{ sub }}</span></slot>
    </div>
    <slot />
  </section>
</template>
