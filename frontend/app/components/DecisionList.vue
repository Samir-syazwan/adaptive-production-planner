<script setup lang="ts">
// Decisions that need a human: approve / reject each plan decision, apply / reject held messages, undo a rejection.
// Shared by the AI Planner page and the Overview pop-up.
const { S, isApprover, actions } = useKenari();
const H = computed(() => S.value.header);
const locked = computed(() => !!H.value.committed);
const TYPE: Record<string, string> = { expedite: "Expedite", overtime: "Overtime", purchases: "Purchases" };
const pendingDecisions = computed(() => S.value.approvals.filter((a: any) => a.kind === "decision" && a.status === "pending").length);
</script>
<template>
  <div class="grid gap-10">
    <ul v-if="S.approvals.length" class="list">
      <li v-for="a in S.approvals" :key="a.id || a.msg_id || a.text" class="alert-row decision">
        <template v-if="a.kind === 'decision'">
          <Chip v-if="a.status === 'approved'" kind="good" label="Approved" />
          <Chip v-else kind="warning" :label="TYPE[a.type] || 'Decision'" />
        </template>
        <Chip v-else-if="a.kind === 'fact'" kind="warning" label="Held message" />
        <Chip v-else kind="info" label="Check" />
        <span class="txt">
          <span>{{ a.text }}</span>
          <span v-if="a.kind === 'decision' && a.status !== 'approved' && a.reject_effect" class="muted small block">Reject: {{ a.reject_effect }}.</span>
        </span>
        <span v-if="a.kind === 'decision' && isApprover && !locked && a.status !== 'approved'" class="actions">
          <button class="btn sm approve" type="button" @click="actions.decide(a.id, 'approve')">Approve</button>
          <button class="btn sm danger" type="button" :data-tip="a.reject_effect" @click="actions.decide(a.id, 'reject')">Reject</button>
        </span>
        <span v-else-if="a.kind === 'fact' && isApprover" class="actions">
          <button class="btn sm" type="button" data-tip="Use this message's facts in the plan" @click="actions.fact(a.msg_id, 'approve')">Apply fact</button>
          <button class="btn sm danger" type="button" data-tip="Discard the message; the plan does not use it" @click="actions.fact(a.msg_id, 'reject')">Reject</button>
        </span>
      </li>
    </ul>
    <p v-else class="muted small">Nothing needs a human decision right now.</p>
    <div v-if="S.rejected?.length">
      <div class="muted small rejected-head">Rejected today (removed from the plan)</div>
      <ul class="list">
        <li v-for="r in S.rejected" :key="r.id" class="alert-row decision">
          <Chip kind="unavailable" label="Rejected" />
          <span class="txt"><span>{{ r.text }}</span><span class="muted small block">{{ r.reject_effect ? `${r.reject_effect}.` : "" }}</span></span>
          <span v-if="isApprover && !locked" class="actions">
            <button class="btn sm" type="button" data-tip="Put this decision back into today's plan" @click="actions.decide(r.id, 'restore')">Undo</button>
          </span>
        </li>
      </ul>
    </div>
    <div v-if="isApprover && !locked && pendingDecisions" class="toolbar flush">
      <button class="btn approve" type="button" @click="actions.approve()">Approve all ({{ pendingDecisions }})</button>
      <span class="muted small">{{ H.require_approval ? "The plan is held at the approval gate until every decision is approved or rejected." : "Auto-commit is on: approval is advisory in this run." }}</span>
    </div>
    <p v-if="locked && pendingDecisions" class="muted small">Today's plan is already committed; these decisions can no longer be changed.</p>
  </div>
</template>
