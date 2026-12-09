"""Event-driven planner service: listens to GET /events/stream and replans whenever something changes.
Each replan is one run of the LangGraph workflow in graph.py (read briefing -> understand messages -> optimise ->
validate -> explain -> approval gate); a run that waits for a human decision is paused with interrupt() and resumed
when the planner approves or rejects.

- Listener thread: server-sent events with automatic reconnect (a reconnect triggers a full replan).
- Worker thread: one replan at a time; bursts of events are coalesced into a single replan (load management).
- Commit policy: manual clock -> submit as soon as the plan is ready (unless approval is required);
  auto clock -> keep improving a draft and submit it COMMIT_MARGIN before the day ends (the simulator accepts one
  plan per day), so a message arriving mid-day is still reflected in that day's plan.
- Every replan is stored as a version with a before/after diff and its latency (event received -> plan ready).
Target response time: < 2 s from event to re-optimised plan (p95).

Usage: python -m planner.service [--url URL] [--scenario practice1.json] [--day-seconds 10] [--no-llm] [--require-approval]
"""
import argparse
import json
import os
import queue
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import config
from .api import SimClient, SimError
from .graph import ReplanGraph
from .explain import AIExplainer, facts_for, template_explanation
from .facts_store import FactStore
from .llm import LLMExtractor
from .model import History, Master

TARGET_MS = 2000
REPLAN_EVENTS = {"startup", "reconnect", "day_started", "event_injected", "reset", "manual", "facts_changed", "fact_approved", "fact_rejected", "plan_approved",
                 "decision_rejected", "decision_restored"}  # first "hello" = connected only


def commit_margin(day_seconds):
    """Seconds before the end of the day at which the draft is committed."""
    return max(1.5, min(60.0, 0.15 * day_seconds))


def _run_map(plan):
    return {(r["station"], r["order"]): r["qty"] for r in plan["runs"]}


def plan_diff(prev, new):
    """Before/after of two plan versions for the planner view."""
    if prev is None:
        return dict(first=True)
    a, b = _run_map(prev["plan"]), _run_map(new["plan"])
    runs = [dict(station=k[0], order=k[1], before=a.get(k, 0), after=b.get(k, 0)) for k in sorted(set(a) | set(b)) if a.get(k, 0) != b.get(k, 0)]
    pk = lambda p: {(x["material"], x["supplier"], x["expedite"]): x["qty"] for x in p["plan"]["purchases"]}
    pa, pb = pk(prev), pk(new)
    buys = [dict(material=k[0], supplier=k[1], expedite=k[2], before=pa.get(k, 0), after=pb.get(k, 0)) for k in sorted(set(pa) | set(pb)) if pa.get(k, 0) != pb.get(k, 0)]
    oa, ob = prev["plan"]["overtime"], new["plan"]["overtime"]
    ot = {s: (oa.get(s, 0), ob.get(s, 0)) for s in sorted(set(oa) | set(ob)) if oa.get(s, 0) != ob.get(s, 0)}
    ra, rb = {r["order"] for r in prev["at_risk"]}, {r["order"] for r in new["at_risk"]}
    return dict(runs=runs, purchases=buys, overtime=ot, newly_at_risk=sorted(rb - ra), no_longer_at_risk=sorted(ra - rb),
                projected_penalty=(prev["projected_penalty"], new["projected_penalty"]))


class PlannerService:
    def __init__(self, client, use_llm=True, auto_commit=True, require_approval=False, log=print, llm=None):
        self.client, self.log = client, log
        self.master = Master(client.master())
        self.llm = llm if llm is not None else (LLMExtractor(self.master) if use_llm else None)
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="llm")
        self.inflight = 0              # background LLM extractions running
        self.explainer = AIExplainer(self.llm) if self.llm is not None else None
        self.hist = History()
        self.auto_commit, self.require_approval = auto_commit, require_approval
        self.q = queue.Queue(maxsize=10000)
        self.lock = threading.RLock()
        self.running = False
        self.subscribers = []          # callables(event_name, payload): the dashboard pushes updates with these
        self.metrics = []              # one record per replan
        self.alerts = []
        os.makedirs(config.OUTPUT_DIR, exist_ok=True)
        self.trace = open(os.path.join(config.OUTPUT_DIR, "live_versions.jsonl"), "a")
        self.graph = ReplanGraph(self)
        self.paused = None             # LangGraph config of a run waiting at the approval gate
        self._reset_state()

    # ------------------------------------------------------------------ state
    def _reset_state(self):
        with self.lock:
            self.store = FactStore(self.master, self.llm)
            self.prev_orders = None    # order book at the last replan (for "what changed")
            self.last_completion = {}  # projected completion day per order at the last replan
            self.done_count = None     # orders completed so far (from /report), to tell completions from cancellations
            self.day = None
            self.versions = []         # versions for the current day
            self.committed = None      # commit record for the current day
            self.approved = False
            self.deadline = None       # time.monotonic() at which to commit (auto clock)
            self.clock, self.clock_at = {}, time.time()
            self.report = None         # latest GET /report (actual cost and KPIs so far)
            self.history = []          # one snapshot per completed day (kept by the planner, not the simulator)
            self.last_result = None    # what the simulator returned for the last committed plan (manual clock only)
            self.dryrun = None         # last on-demand dry-run validation
            self._new_day_decisions()
            self.finished = False
            self.last_briefing = None

    def snapshot(self):
        """JSON-able view of the current state (for dashboards and the CLI)."""
        with self.lock:
            v = self.versions[-1] if self.versions else None
            return dict(day=self.day, clock=self.clock, finished=self.finished, committed=self.committed, approved=self.approved,
                        require_approval=self.require_approval, versions=len(self.versions), latest=v, alerts=self.alerts[-20:],
                        facts=dict(records=list(self.store.records.values())[-50:], pending=list(self.store.pending)),
                        latency=self.latency_stats())

    def latency_stats(self):
        ms = [m["latency_ms"] for m in self.metrics]
        if not ms:
            return {}
        ms_sorted = sorted(ms)
        p95 = ms_sorted[min(len(ms) - 1, int(0.95 * len(ms)))]
        return dict(replans=len(ms), p50=round(statistics.median(ms), 1), p95=round(p95, 1), max=round(max(ms), 1),
                    target_ms=TARGET_MS, within_target=sum(x <= TARGET_MS for x in ms))

    def _notify(self, name, payload):
        for cb in list(self.subscribers):
            try:
                cb(name, payload)
            except Exception:
                pass

    # ------------------------------------------------------------------ threads
    def start(self):
        self.running = True
        self.q.put(("startup", {}, time.perf_counter()))
        self.threads = [threading.Thread(target=self._listen, daemon=True), threading.Thread(target=self._work, daemon=True)]
        for t in self.threads:
            t.start()

    def stop(self):
        self.running = False

    def trigger(self, reason="manual"):
        """Ask for a replan now (e.g. the planner pressed 'replan' or approved held facts)."""
        self.q.put((reason, {}, time.perf_counter()))

    def _listen(self):
        backoff = 0.5
        first = True
        while self.running:
            try:
                for event, data in self.client.stream():
                    if not first and event == "hello":
                        event = "reconnect"
                    first = False
                    backoff = 0.5
                    self.q.put((event, data, time.perf_counter()))
                    if not self.running:
                        return
            except Exception as e:
                first = False  # the next "hello" is a reconnect: state may have moved on, so replan
                if self.running:
                    self.alerts.append(dict(ts=time.time(), kind="stream", text=f"event stream lost ({e.__class__.__name__}); reconnecting"))
            time.sleep(backoff)
            backoff = min(10.0, backoff * 2)

    def _work(self):
        while self.running:
            try:
                batch = [self.q.get(timeout=0.2)]
            except queue.Empty:
                batch = []
            while True:  # coalesce a burst into one replan
                try:
                    batch.append(self.q.get_nowait())
                except queue.Empty:
                    break
            try:
                self._handle(batch)
                self._maybe_commit()
            except Exception as e:
                self.alerts.append(dict(ts=time.time(), kind="error", text=f"{e.__class__.__name__}: {e}"))
                self.log(f"[error] {e.__class__.__name__}: {e}")
                time.sleep(0.5)

    # ------------------------------------------------------------------ events
    def _handle(self, batch):
        if not batch:
            return
        names = [b[0] for b in batch]
        if "reset" in names:
            self._reset_state()
            self.log("[reset] scenario restarted; state cleared")
        for name, data, ts in batch:
            if name == "resume":
                self._resume(data)
            elif name == "llm_refined":
                with self.lock:
                    changed = self.store.refine(data["out"], data["day"], data["last"])
                meta = data.get("meta") or {}
                self.log(f"[ai] {len(data['out'])} message(s) reviewed in {meta.get('latency_ms', '?')} ms"
                         + (f", error: {meta['error']}" if meta.get("error") else "") + f"; {len(changed)} fact(s) changed")
                if changed:
                    batch.append(("facts_changed", {}, ts))
            elif name == "explained" and data.get("res"):
                with self.lock:
                    for v in self.versions:
                        if v["day"] == data["day"] and v["n"] == data["n"]:
                            v["explanation"] = data["res"]
                self._notify("explained", data)
            elif name == "clock":
                self._set_deadline(data)
            elif name == "plan_missed":
                self.alerts.append(dict(ts=time.time(), kind="plan_missed", text=f"day {data.get('day')}: no plan received, factory ran idle"))
                self.log(f"[ALERT] plan missed for day {data.get('day')}")
        replan = [b for b in batch if b[0] in REPLAN_EVENTS]
        if replan and not self.finished:
            self.replan([b[0] for b in replan], min(b[2] for b in replan))

    def _set_deadline(self, clock):
        with self.lock:
            self.clock = clock or {}
            self.clock_at = time.time()
            left = self.clock.get("seconds_left_in_day")
            if self.clock.get("mode") == "auto" and left is not None:
                self.deadline = time.monotonic() + left - commit_margin(self.clock.get("day_seconds", 1800))
            else:
                self.deadline = None

    # ------------------------------------------------------------------ graph runs
    def replan(self, triggers, t_event):
        """One run of the LangGraph replanning workflow. Returns the new plan version (None if the scenario ended)."""
        n_before = len(self.versions)
        out, cfg = self.graph.run(triggers, t_event)
        self._set_paused(cfg)
        return self.versions[-1] if len(self.versions) > n_before else None

    def _resume(self, decision):
        if self.paused is None:
            return
        cfg, self.paused = self.paused, None
        out, cfg2 = self.graph.resume(cfg, decision)
        self._set_paused(cfg2)
        if out.get("status") == "approved":
            with self.lock:
                self.approved = True
            self._notify("approved", {"day": self.day})

    def _set_paused(self, cfg):
        if self.paused is not None and self.paused is not cfg:
            self.graph.drop(self.paused)  # a newer run replaces the one waiting for approval
        self.paused = cfg
        if cfg is not None:
            self.log(f"[approval] day {self.day} v{len(self.versions)} waiting for a planner decision")

    # ------------------------------------------------------------------ helpers used by the graph nodes
    def _finish(self):
        with self.lock:
            self.finished = True
        rep = self.client.report()
        with self.lock:
            if self.versions:
                self._snapshot(self.day, rep)
            self.report = rep
        self._notify("finished", rep)
        self.log("[done] scenario finished")

    def _start_day(self, b):
        """Bookkeeping when the briefing is read: day change, latest report, commit deadline."""
        new_day = b["day"] != self.day
        rep = None
        if new_day or self.report is None:
            try:
                rep = self.client.report()
            except Exception:
                rep = None
        with self.lock:
            if rep is not None:
                if new_day and self.day is not None and self.versions:
                    self._snapshot(self.day, rep)       # costs and KPIs at the end of the day that just finished
                self.report = rep
            if new_day:
                self.day, self.versions, self.committed, self.approved = b["day"], [], None, False
                self.dryrun = None
                self._new_day_decisions()
            self._set_deadline(b.get("clock"))
            self.last_briefing = b

    def _blocking(self, ver):
        return [i for i in ver.get("approval_items", []) if self.decisions.get(i["id"]) != "approved"]

    def _add_version(self, b, plan, expl, changes, order_changes, triggers, t_event):
        """Store a plan version (diff, template explanation, latency), push it to the dashboard, start the AI passes."""
        with self.lock:
            approvals = expl["approvals"] + [f"{c['id']}: {fl}" for c in changes for fl in c["flags"] if fl.startswith(("Needs", "Possible", "Repair"))]
            ver = dict(n=len(self.versions) + 1, day=b["day"], ts=time.time(), triggers=sorted(set(triggers)), plan=plan,
                       changes=[{k: c.get(k) for k in ("id", "source", "category", "certainty", "status", "effect", "flags", "summary")} for c in changes],
                       at_risk=expl["at_risk"], decisions=expl["decisions"], approvals=approvals, rule=expl["rule"],
                       projected_penalty=expl.get("projected_penalty"), shortages=expl.get("shortages", {}),
                       validation_errors=expl["validation_errors"], plan_ms=expl["plan_ms"], warnings=expl.get("warnings", []),
                       expected_runs=expl["expected_runs"], completion=expl.get("completion", {}), materials=expl.get("materials", {}),
                       caps_today=expl.get("caps_today", {}), station_use=expl.get("station_use", {}),
                       purchase_details=expl.get("purchase_details", []), approval_items=expl.get("approval_items", []),
                       advisory=self.committed is not None)  # after commit: shows the effect, cannot change today
            ver["order_changes"] = order_changes
            ver["diff"] = plan_diff(self.versions[-1] if self.versions else None, ver)
            ver["explanation"] = template_explanation(facts_for(ver))
            ver["latency_ms"] = round((time.perf_counter() - t_event) * 1000, 1)
            self.versions.append(ver)
            self.prev_orders = {o["id"]: o for o in b["orders"]}
            self.last_completion = dict(expl.get("completion", {}))
            self.metrics.append(dict(day=b["day"], triggers=ver["triggers"], latency_ms=ver["latency_ms"], plan_ms=ver["plan_ms"]))
            self.trace.write(json.dumps(ver, default=str) + "\n")
            self.trace.flush()
        flag = " ADVISORY(after commit)" if ver["advisory"] else ""
        self.log(f"[replan] day {b['day']} v{ver['n']} triggers={ver['triggers']} {ver['latency_ms']:.0f} ms runs={len(plan['runs'])} "
                 f"buys={len(plan['purchases'])} ot={sum(plan['overtime'].values())} at_risk={len(ver['at_risk'])}{flag}")
        for c in ver["changes"]:
            self.log(f"         {c['id']} [{c['source']}/{c['category']}/{c['status']}] {c['effect']}")
        self._notify("replan", ver)
        if self.store.deferred:
            self._launch_llm(self.store.deferred, b["day"], b["last_day"])
        if self.explainer is not None and self.llm.available():
            f = facts_for(ver)
            self.pool.submit(self.explainer.explain, f).add_done_callback(
                lambda fut, d=ver["day"], n=ver["n"]: self.q.put(("explained", dict(day=d, n=n, res=fut.result() if not fut.exception() else None), time.perf_counter())))
        return ver

    def _order_changes(self, b):
        """New, rush, changed and cancelled orders since the last replan (the order book changes without messages)."""
        cur = {o["id"]: o for o in b["orders"]}
        prev, out = self.prev_orders, []
        if prev is None:  # first plan: nothing to compare yet; remember how many orders are already done
            try:
                self.done_count = self.client.report()["kpi"]["orders_done"]
            except Exception:
                pass
            return out
        for oid, o in cur.items():
            p = prev.get(oid)
            if p is None:
                out.append(dict(kind="rush" if o.get("rush") else "new", order=oid, product=o["product"], qty=o["qty"], due=o["due"],
                                penalty=o["penalty_per_day"]))
            else:
                ch = {k: [p[k], o[k]] for k in ("qty", "due") if p[k] != o[k]}
                if ch:
                    out.append(dict(kind="changed", order=oid, product=o["product"], qty=o["qty"], due=o["due"], penalty=o["penalty_per_day"], changes=ch))
        gone = [oid for oid in prev if oid not in cur]
        if gone:  # finished or cancelled? compare with the simulator's completed-order count
            try:
                done = self.client.report()["kpi"]["orders_done"]
            except Exception:
                done = None
            finished = (done - self.done_count) if (done is not None and self.done_count is not None) else len(gone)
            # the orders the plan expected to finish are the likely completions; the rest were cancelled
            gone.sort(key=lambda oid: (self.last_completion.get(oid) or 10 ** 6))
            for oid in gone[max(0, finished):]:
                p = prev[oid]
                out.append(dict(kind="cancelled", order=oid, product=p["product"], qty=p["qty"], due=p["due"], penalty=p["penalty_per_day"]))
            self.done_count = done
        return out

    @staticmethod
    def _order_effects(changes, expl, day):
        """Attach the effect on the plan: projected finish and lateness for each new or changed order."""
        risk = {r["order"]: r for r in expl.get("at_risk", [])}
        comp = expl.get("completion", {})
        for c in changes:
            if c["kind"] == "cancelled":
                c["effect"] = "removed from the plan; its capacity and material go to other orders"
                continue
            fin = comp.get(c["order"])
            if fin is None:
                c["effect"] = "not projected to finish within the scenario"
            elif fin > c["due"]:
                c["effect"] = f"projected finish day {fin}, {fin - c['due']} day(s) late" + (f": {risk[c['order']]['reason']}" if c["order"] in risk and risk[c["order"]].get("reason") else "")
            else:
                c["effect"] = f"projected finish day {fin}, on time"

    def _launch_llm(self, msgs, day, last):
        """Background AI pass over messages already applied with rule-based facts."""
        with self.lock:
            self.inflight += 1

        def done(fut):
            with self.lock:
                self.inflight -= 1
            try:
                out, meta = fut.result()
            except Exception as e:
                out, meta = {}, dict(error=f"{e.__class__.__name__}: {e}")
            self.q.put(("llm_refined", dict(out=out, meta=meta, day=day, last=last), time.perf_counter()))

        self.pool.submit(self.llm.extract, msgs, day, last).add_done_callback(done)

    # ------------------------------------------------------------------ commit
    def _snapshot(self, day, rep):
        """Record the finished day's actual results (from /report) with the plan's own projection and replan times."""
        lat = [v["latency_ms"] for v in self.versions]
        k = rep.get("kpi", {})
        snap = dict(day=day, total_cost=rep.get("total_cost"), cost=rep.get("cost", {}), on_time_pct=k.get("on_time_pct"),
                    orders_done=k.get("orders_done"), open_orders=k.get("open_orders"), late_days=k.get("late_days"),
                    shortage_events=k.get("shortage_events"), projected_penalty=self.versions[-1].get("projected_penalty"),
                    replans=len(self.versions), replan_max_ms=max(lat) if lat else None,
                    committed_version=(self.committed or {}).get("version"))
        self.history = [h for h in self.history if h["day"] != day] + [snap]
        try:
            with open(os.path.join(config.OUTPUT_DIR, "history.json"), "w") as f:
                json.dump(dict(scenario=rep.get("scenario"), days=self.history), f, indent=1)
        except OSError:
            pass

    def dry_run_latest(self):
        """Validate the latest draft with the simulator's own dry run and compare it with what the planner expects."""
        with self.lock:
            if not self.versions:
                return dict(error="no plan yet")
            ver = self.versions[-1]
            plan = ver["plan"]
        res = self.client.dry_run(plan)
        if "error" in res:
            out = dict(day=ver["day"], version=ver["n"], ok=False, error=res["error"], ts=time.time())
        else:
            exp = {(r["order"], r["station"]): r["qty"] for r in ver.get("expected_runs", [])}
            got = {}
            for r in res.get("runs", []):
                got[(r["order"], r["station"])] = got.get((r["order"], r["station"]), 0) + (r.get("done") or 0)
            diffs = [dict(order=k[0], station=k[1], planned=exp.get(k, 0), simulated=got.get(k, 0))
                     for k in sorted(set(exp) | set(got)) if exp.get(k, 0) != got.get(k, 0)]
            cut = [dict(order=r["order"], station=r["station"], requested=r["requested"], done=r.get("done", 0), reason=r["limited_by"])
                   for r in res.get("runs", []) if r.get("limited_by") and (r.get("done") or 0) > 0]
            out = dict(day=ver["day"], version=ver["n"], ok=True, ts=time.time(), differences=diffs[:30], n_differences=len(diffs),
                       capacity=res.get("capacity_used", {}), warnings=res.get("warnings", []), partial_runs=cut[:20],
                       purchases=len(res.get("purchases", [])))
        with self.lock:
            self.dryrun = out
        self._notify("dryrun", out)
        return out

    def _new_day_decisions(self):
        """Approvals and rejections apply to one working day."""
        self.decisions = {}            # decision id -> "approved" | "rejected"
        self.rejected = {}             # decision id -> the item as it was when rejected (for the log and undo)
        self.constraints = dict(no_expedite=set(), no_overtime=False, no_purchases=False)

    def decide(self, item_id, action):
        """Planner approves, rejects or restores one plan decision. Reject/restore re-optimise the plan."""
        with self.lock:
            if action == "restore":
                item = self.rejected.pop(item_id, None)
                if item is None:
                    return dict(ok=False, error="not a rejected decision")
                self.decisions.pop(item_id, None)
                self._constrain(item, False)
            else:
                cur = {i["id"]: i for i in (self.versions[-1].get("approval_items", []) if self.versions else [])}
                if item_id not in cur:
                    return dict(ok=False, error="decision not in the current plan")
                if self.committed is not None:
                    return dict(ok=False, error="today's plan is already committed")
                self.decisions[item_id] = "approved" if action == "approve" else "rejected"
                if action == "reject":
                    self.rejected[item_id] = cur[item_id]
                    self._constrain(cur[item_id], True)
        if self.paused is not None:   # a graph run is waiting at the approval gate: resume it with this decision
            self.q.put(("resume", dict(id=item_id, action=action), time.perf_counter()))
        elif action in ("reject", "restore"):
            self.trigger("decision_rejected" if action == "reject" else "decision_restored")
        self._notify("decision", dict(id=item_id, action=action))
        return dict(ok=True)

    def _constrain(self, item, on):
        if item["type"] == "expedite":
            (self.constraints["no_expedite"].add if on else self.constraints["no_expedite"].discard)(item["material"])
        elif item["type"] == "overtime":
            self.constraints["no_overtime"] = on
        elif item["type"] == "purchases":
            self.constraints["no_purchases"] = on

    def approve(self):
        """Approve all decisions in the current plan."""
        with self.lock:
            self.approved = True
            for i in (self.versions[-1].get("approval_items", []) if self.versions else []):
                self.decisions.setdefault(i["id"], "approved")
        if self.paused is not None:
            self.q.put(("resume", dict(action="approve_all"), time.perf_counter()))
        self._notify("approved", {"day": self.day})

    def approve_fact(self, msg_id):
        """Planner approves a held (suspicious) message: its fact is applied and the plan re-optimised."""
        with self.lock:
            ok = self.store.approve(msg_id)
        if ok:
            self.trigger("fact_approved")
        return ok

    def reject_fact(self, msg_id):
        with self.lock:
            ok = self.store.reject(msg_id)
        if ok:
            self.trigger("fact_rejected")
        return ok

    def _maybe_commit(self):
        """Auto clock: commit at the deadline with the best plan so far. Manual clock: commit once no AI review is
        still running (it may change facts), unless the planner must approve first."""
        with self.lock:
            if self.committed is not None or not self.versions or not self.auto_commit:
                return
            if self.clock.get("mode") == "auto":
                due = self.deadline is not None and time.monotonic() >= self.deadline
            else:
                due = self.inflight == 0 and not self.versions[-1]["advisory"]
        if due:
            self.commit()

    def commit(self):
        with self.lock:
            if self.committed is not None or not self.versions:
                return None
            ver = self.versions[-1]
            plan = ver["plan"]
            note = None
            blocking = [i for i in ver.get("approval_items", []) if self.decisions.get(i["id"]) != "approved"]
            if self.require_approval and blocking and not self.approved:
                if self.clock.get("mode") != "auto":
                    return None  # manual clock: wait for the planner
                # deadline reached without approval: drop expedites (the decisions that need sign-off), keep the rest
                plan = dict(plan, purchases=[p for p in plan["purchases"] if not p["expedite"]])
                note = "not approved by deadline: expedites removed"
            try:
                check = self.client.dry_run(plan)  # last validation against the simulator itself
                if "error" in check:
                    raise SimError(400, check["error"])
                res = self.client.submit(plan)
            except SimError as e:
                self.alerts.append(dict(ts=time.time(), kind="commit", text=str(e)))
                self.log(f"[commit-failed] day {self.day}: {e}")
                if e.status == 409:
                    self.committed = dict(day=self.day, version=None, note="already submitted")
                return None
            left = None
            if self.deadline is not None:  # real time left now, not the value from the last briefing
                left = self.deadline + commit_margin(self.clock.get("day_seconds", 1800)) - time.monotonic()
            self.committed = dict(day=ver["day"], version=ver["n"], ts=time.time(), note=note, accepted=res.get("accepted", True))
            if "capacity_used" in res:  # manual clock: the simulator returns what really ran
                self.last_result = dict(day=ver["day"], capacity_used=res["capacity_used"],
                                        runs=[{k: r.get(k) for k in ("order", "station", "requested", "done", "limited_by")} for r in res.get("runs", [])])
        self.log(f"[commit] day {ver['day']} v{ver['n']}" + (f" ({note})" if note else "") + (f" {left:.1f}s before day end" if left is not None else ""))
        self._notify("commit", self.committed)
        return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--scenario", default=None, help="reset to this practice scenario first")
    ap.add_argument("--day-seconds", type=float, default=None, help="practice: switch the simulator to auto clock")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--require-approval", action="store_true")
    ap.add_argument("--max-seconds", type=float, default=None, help="stop after this long")
    a = ap.parse_args()
    client = SimClient(a.url)
    if a.scenario:
        client.reset(a.scenario)
    if a.day_seconds:
        client.set_clock(mode="auto", day_seconds=a.day_seconds, paused=False)
    svc = PlannerService(client, use_llm=not a.no_llm, require_approval=a.require_approval)
    svc.start()
    t0 = time.time()
    try:
        while not svc.finished and (a.max_seconds is None or time.time() - t0 < a.max_seconds):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    svc.stop()
    rep = client.report()
    rep["latency"] = svc.latency_stats()
    rep["alerts"] = svc.alerts
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
