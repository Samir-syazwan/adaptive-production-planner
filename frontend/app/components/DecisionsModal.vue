<script setup lang="ts">
// Overview pop-up: opens by itself for approvers when there are new decisions; "Later" remembers the dismissal.
const { S, me, modalOpen, pendingKeys, fetchedAt, now } = useKenari();
const route = useRoute();
const dismissed = ref<Set<string>>(new Set());
onMounted(() => { dismissed.value = new Set(JSON.parse(sessionStorage.getItem("kp-dismissed") || "[]")); });

function close(remember = true) {
  if (remember) {
    pendingKeys.value.forEach((k: string) => dismissed.value.add(k));
    sessionStorage.setItem("kp-dismissed", JSON.stringify([...dismissed.value].slice(-200)));
  }
  modalOpen.value = false;
}
const done = computed(() => !pendingKeys.value.length);
watch([() => S.value?.seq, () => route.path], () => {
  if (!S.value?.ready) return;
  if (modalOpen.value && done.value && !(S.value.rejected || []).length) { modalOpen.value = false; return; }
  if (route.path !== "/" || modalOpen.value || me.value?.role !== "approver" || S.value.header.committed) return;
  if (pendingKeys.value.some((k: string) => !dismissed.value.has(k))) modalOpen.value = true;
}, { immediate: true });
function onKey(e: KeyboardEvent) { if (e.key === "Escape" && modalOpen.value) close(); }
onMounted(() => document.addEventListener("keydown", onKey));
onBeforeUnmount(() => document.removeEventListener("keydown", onKey));
</script>
<template>
  <div v-if="modalOpen && S?.ready" class="modal-root">
    <div class="modal-backdrop" @click="close()" />
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">
      <div class="modal-head">
        <div>
          <h2 id="modal-title">{{ done ? "All decisions handled for today" : `Decisions need your approval (${S.pending})` }}</h2>
          <p class="muted small">Day {{ S.header.day }}{{ S.header.date ? " · " + S.header.date : "" }} · plan v{{ S.header.version }} · {{ clockText(S, fetchedAt, now) }}</p>
        </div>
        <button class="icon-btn" type="button" aria-label="Close" @click="close()">✕</button>
      </div>
      <div class="modal-body"><DecisionList /></div>
      <div class="modal-foot">
        <button class="btn" type="button" @click="close(); navigateTo('/events')">Review details →</button>
        <button :class="done ? 'btn primary' : 'btn ghost'" type="button" @click="close()">{{ done ? "Close" : "Later" }}</button>
      </div>
    </div>
  </div>
</template>
