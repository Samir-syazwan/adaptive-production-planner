<script setup lang="ts">
// App shell: sidebar navigation, top bar with live status, banners, decisions pop-up.
const k = useKenari();
const { S, me, connected, fetchedAt, lastError, actionError, now, modalOpen } = k;
const route = useRoute();
const page = computed(() => PAGES.find((p) => p.path === route.path) || PAGES[0]);
useHead(() => ({ title: `Kenari Planner · ${page.value.label}` }));

const theme = ref("light"), collapsed = ref(false), menuOpen = ref(false);
function setTheme(t: string) { theme.value = t; document.documentElement.dataset.theme = t; localStorage.setItem("kp-theme", t); }
function setCollapsed(c: boolean) { collapsed.value = c; localStorage.setItem("kp-collapsed", c ? "1" : "0"); }
onMounted(() => {
  setTheme(localStorage.getItem("kp-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  setCollapsed(localStorage.getItem("kp-collapsed") === "1");
  startLive();
});
onBeforeUnmount(stopLive);
watch(() => route.path, () => { menuOpen.value = false; window.scrollTo(0, 0); });

const badges = computed(() => (S.value?.ready ? { events: S.value.pending, production: S.value.kpis.late_orders } : {}) as Record<string, number>);
const H = computed(() => S.value?.header);
const planText = computed(() => {
  const h = H.value;
  if (!h) return "—";
  if (h.committed) return `v${h.committed.version || "?"} committed`;
  if (h.require_approval && S.value.approvals.length && !h.approved) return `v${h.version} awaiting approval`;
  return `v${h.version} draft`;
});
const banner = computed(() => {
  if (actionError.value) return { cls: "bad", text: actionError.value };
  const age = fetchedAt.value ? (now.value - fetchedAt.value) / 1000 : 0;
  if (lastError.value && !S.value) return { cls: "bad", text: `Cannot load plant data: ${lastError.value}. Retrying…` };
  if (!connected.value && S.value && fetchedAt.value && now.value - fetchedAt.value > 6000)
    return { cls: "bad", text: `Live connection lost. Showing data from ${new Date(fetchedAt.value).toLocaleTimeString()}; retrying every 5 s.` };
  const c = H.value?.clock || {};
  if (S.value && age > 90 && c.mode === "auto" && !c.paused && !H.value?.finished) return { cls: "warn", text: `Data may be stale: no update for ${num(age, 0)} s.` };
  return null;
});
</script>

<template>
  <div :class="['app', { collapsed, 'menu-open': menuOpen }]">
    <aside class="sidebar" aria-label="Main navigation">
      <div class="brand">
        <div class="logo-mark" aria-hidden="true">K</div>
        <div class="brand-text"><div class="brand-name">Kenari Planner</div><div class="brand-sub">Manufacturing Control Tower</div></div>
      </div>
      <nav class="nav">
        <NuxtLink v-for="p in PAGES" :key="p.id" :to="p.path" class="nav-item" :title="p.label" :aria-current="p.path === route.path ? 'page' : undefined">
          <Icon :name="p.id" /><span class="label">{{ p.label }}</span>
          <span v-if="badges[p.id]" class="badge" :aria-label="`${badges[p.id]} need attention`">{{ badges[p.id] }}</span>
        </NuxtLink>
      </nav>
      <div class="sidebar-foot">
        <button id="btn-theme" class="nav-item" type="button" @click="setTheme(theme === 'dark' ? 'light' : 'dark')">
          <Icon :name="theme === 'dark' ? 'sun' : 'moon'" /><span class="label">{{ theme === "dark" ? "Light mode" : "Dark mode" }}</span>
        </button>
        <button class="nav-item" type="button" @click="setCollapsed(!collapsed)">
          <Icon :name="collapsed ? 'expand' : 'collapse'" /><span class="label">{{ collapsed ? "Expand menu" : "Collapse menu" }}</span>
        </button>
        <div class="company">Kenari Electronics Sdn Bhd</div>
      </div>
    </aside>

    <div class="main">
      <header class="topbar">
        <button class="icon-btn menu-btn" type="button" aria-label="Open navigation" @click="menuOpen = !menuOpen"><Icon name="menu" /></button>
        <div class="page-title"><h1>{{ page.label }}</h1><p class="muted">{{ page.sub }}</p></div>
        <div v-if="S?.ready" class="status-strip" aria-live="polite">
          <div class="stat" data-tip="Simulation working day and calendar date"><span class="k">Day</span><span class="v">{{ H.day }} / {{ H.last_day }}{{ H.date ? " · " + H.date : "" }}</span></div>
          <div class="stat" data-tip="Auto clock: the plan is committed shortly before the day ends"><span class="k">Clock</span><span class="v">{{ clockText(S, fetchedAt, now) }}</span></div>
          <div class="stat" :data-tip="`Last change: ${H.triggers.join(', ').replace(/_/g, ' ')}`"><span class="k">Plan</span><span class="v">{{ planText }}</span></div>
          <div class="stat" :data-tip="H.ai.reason || (H.ai.model ? `Model ${H.ai.model} via LangChain` : '')"><span class="k">AI</span><span class="v">{{ H.ai.available ? "On" : H.ai.enabled ? "Rules only" : "Off" }}</span></div>
          <div class="stat" data-tip="Time of the last data refresh"><span class="k">Updated</span><span class="v">{{ fetchedAt ? new Date(fetchedAt).toLocaleTimeString() : "—" }}</span></div>
        </div>
        <div class="top-actions">
          <button v-if="S?.pending" class="btn decisions-btn" type="button" aria-haspopup="dialog" @click="modalOpen = true">Decisions ({{ S.pending }})</button>
          <span :class="['conn', connected ? 'ok' : 'bad']">{{ connected ? "Live" : "Connecting…" }}</span>
          <span class="who">{{ me?.user }} · {{ me?.role === "approver" ? "Approver" : "Viewer" }}</span>
          <button class="btn ghost" type="button" @click="k.logout()">Log out</button>
        </div>
      </header>
      <div v-if="banner" :class="['banner', banner.cls]" role="status"><Icon name="alert" /><span>{{ banner.text }}</span></div>
      <main class="view" tabindex="-1">
        <template v-if="!S">
          <div class="kpis"><div v-for="i in 5" :key="i" class="skeleton" /></div>
          <p class="muted">Loading plant data…</p>
        </template>
        <EmptyState v-else-if="!S.ready" text="Waiting for the first plan. The planner is reading today's briefing from the factory." />
        <slot v-else />
      </main>
    </div>
  </div>
  <DecisionsModal />
</template>
