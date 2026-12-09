<script setup lang="ts">
definePageMeta({ layout: false });
useHead({ title: "Kenari Planner · Sign in" });
const { login } = useKenari();
const token = ref(""), error = ref(""), busy = ref(false);
onMounted(() => {
  const t = localStorage.getItem("kp-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.dataset.theme = t;
});
async function submit() {
  error.value = "";
  busy.value = true;
  try {
    await login(token.value);
    token.value = "";
    await navigateTo("/");
  } catch (e: any) {
    error.value = e.status === 429 ? "Too many attempts. Wait 5 minutes." : "That token was not accepted.";
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="login">
    <div class="login-brand">
      <div class="logo-mark" aria-hidden="true">K</div>
      <h1>Kenari Planner</h1>
      <p class="login-sub">Intelligent Manufacturing Control Tower</p>
      <p class="login-tag">Track orders, spot shortages and review today’s production plan.</p>
      <p class="login-co">Kenari Electronics Sdn Bhd</p>
    </div>
    <form class="login-card" autocomplete="off" @submit.prevent="submit">
      <h2>Sign in</h2>
      <p class="muted">Use the access token issued to you by the planning office.</p>
      <label for="token">Access token</label>
      <input id="token" v-model="token" type="password" required minlength="12" autocomplete="off">
      <button type="submit" class="btn primary" :disabled="busy">Sign in</button>
      <p class="error" role="alert">{{ error }}</p>
    </form>
  </div>
</template>
