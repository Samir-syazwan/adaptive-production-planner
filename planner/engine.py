"""Daily planning engine: briefing (+ facts) -> validated plan + structured explanation.

Steps: time-phased material needs -> normal buys -> pick priority rule by projected cost -> keep only expedites
that pay for themselves -> greedy overtime by projected cost -> final schedule for today (+ opportunistic fill runs)
-> trim overtime to minutes actually needed -> validate. Any failure falls back to a plain EDD plan.
"""
import math
import time

from . import config
from .model import build_state
from .replenish import add_arrivals, plan_purchases
from .scheduler import RULES, apply_arrivals, open_orders, project, schedule_day
from .validate import validate


def _caps_today(ctx, st):
    return {s: ctx.capacity(s, st.day, st.day, st.status) for s in ctx.m.stations}


def _mat_horizon(ctx, st):
    """Per material: last day it is limited by what is on hand/on order. From the day a normal buy placed today
    would arrive, later decisions can still cover it, so the projection stops limiting it."""
    out = {}
    for m in ctx.m.materials:
        opts = ctx.m.options(m)
        out[m] = st.day + min(o["lead_days"] for o in opts) - 1 if opts else st.last_day
    return out


def _total(ctx, st, rule, caps, sel, mat_until):
    p = project(ctx, add_arrivals(st, sel), rule, {}, caps, mat_until)
    return p.cost + sum(k["premium"] for k in sel), p


def _choose_expedites(ctx, st, rule, caps, cands, mat_until, deadline=None):
    """Pick expedites whose projected saving beats their premium.
    Forward greedy (per material, best cover option) plus joint sets (all smallest / all largest options) pruned
    backwards, because materials of the same product only help together. Lowest projected total wins.
    Anytime: biggest shortages first; past `deadline` (time.perf_counter()) the best choice found so far is kept,
    so a replan stays within the response-time target even on the heaviest day."""
    late = lambda: deadline is not None and time.perf_counter() > deadline
    none_total, none_p = _total(ctx, st, rule, caps, [], mat_until)
    if not cands:
        return [], none_p
    cands = sorted(cands, key=lambda lv: -lv[-1]["short_qty"] * ctx.m.unit_cost.get(lv[-1]["material"], 1))
    results = []
    keep, best_total, best_p = [], none_total, none_p
    for levels in cands:
        if late():
            break
        choice = None
        for opt in levels:
            t, p = _total(ctx, st, rule, caps, keep + [opt], mat_until)
            if t < best_total - 1e-6:
                choice, best_total, best_p = opt, t, p
        if choice:
            keep = keep + [choice]
    results.append((best_total, keep, best_p))
    for pick in (0, -1):
        if late():
            break
        sel = [lv[pick] for lv in cands]
        t, p = _total(ctx, st, rule, caps, sel, mat_until)
        for c in sorted(list(sel), key=lambda c: -c["premium"]):
            if late():
                break
            trial = [k for k in sel if k is not c]
            t2, p2 = _total(ctx, st, rule, caps, trial, mat_until)
            if t2 <= t:
                sel, t, p = trial, t2, p2
        results.append((t, sel, p))
    t, sel, p = min(results, key=lambda r: r[0])
    return (sel, p) if t < none_total - 1e-6 else ([], none_p)


def _choose_overtime(ctx, st, rule, caps, base, mat_until):
    ot, best = {}, base
    while True:
        cand = None
        for s in ctx.m.stations:
            if st.status.get(s) == "DOWN" or ot.get(s, 0) >= ctx.m.ot_max:
                continue
            if best.used.get(s, 0) < caps[s] + ot.get(s, 0) - 1:   # station not full today: overtime cannot help
                continue
            trial = dict(ot, **{s: min(ctx.m.ot_max, ot.get(s, 0) + config.OT_STEP)})
            p = project(ctx, st, rule, trial, caps, mat_until)
            if p.cost < best.cost - 1e-6 and (cand is None or p.cost < cand[1].cost):
                cand = (trial, p)
        if not cand:
            return ot, best
        ot, best = cand


def _final_schedule(ctx, st, rule, caps, ot):
    day_st = st.clone()
    apply_arrivals(day_st, st.day)
    c = dict(caps)
    for s, v in ot.items():
        c[s] += v
    prio = sorted(open_orders(day_st), key=lambda o: RULES[rule](ctx, o, day_st, st.day))
    runs, used = schedule_day(ctx, day_st, st.day, c, prio, fill=True)
    trimmed = {s: min(v, math.ceil(max(0.0, used[s] - caps[s]) - 1e-6)) for s, v in ot.items()}
    return runs, {s: v for s, v in trimmed.items() if v > 0}, used


def _risk_reason(ctx, st, o, done, info, incoming):
    """Plain reason for a late order: a short material, else the station with the most work left for it."""
    worst = None  # the BOM material whose shortage lasts longest (that one holds the order back)
    for mat, _, _ in ctx.bom(o["product"], st.day):
        v = info.get(mat)
        if not v or v["first_short"] is None or (done is not None and v["first_short"] > done):
            continue
        lvl, run, back = v.get("level", {}), 0, None
        for d in sorted(lvl):  # include today's buys / expedites
            run += incoming.get((mat, d), 0)
            if d > v["first_short"] and lvl[d] + run >= 0:
                back = d
                break
        key = back if back is not None else 10 ** 6
        if worst is None or key > worst[0]:
            worst = (key, mat, v["first_short"], back)
    if worst:
        _, mat, fs, back = worst
        return f"waiting for {mat} (short from day {fs}" + (f", covered from day {back})" if back else ", not covered within the scenario)")
    req = ctx.required_out(o["product"], o["qty"], st.day)
    load = {s: max(0, req[s] - o["done"][s]) * ctx.m.ct[o["product"]][s] for s in ctx.m.route[o["product"]]}
    s = max(load, key=load.get)
    return f"capacity: {load[s]:.0f} min of work left on {s}, queued behind earlier-due orders"


def _explain(ctx, st, rule, proj, buys, exps, ot, info, base_cost, caps, used):
    orders = {o["id"]: o for o in st.orders}
    at_risk, warnings = [], []
    incoming = {}
    for p in buys + exps:
        incoming[(p["material"], p["arrival"])] = incoming.get((p["material"], p["arrival"]), 0) + p["qty"]
    for oid, done in proj.completion.items():
        o = orders[oid]
        if o["due"] <= st.last_day and (done is None or done > o["due"]):
            at_risk.append(dict(order=oid, product=o["product"], due=o["due"], projected=done, penalty_per_day=o["penalty"],
                                reason=_risk_reason(ctx, st, o, done, info, incoming)))
    decisions, approvals, items = [], [], []   # items: structured decisions a human can approve or reject
    for b in buys:
        decisions.append(f"Buy {b['qty']} {b['material']} from {b['supplier']} (arrives day {b['arrival']}), covers a shortage of {b['short_qty']}.")
    for e in exps:
        decisions.append(f"EXPEDITE {e['qty']} {e['material']} from {e['supplier']} (arrives day {e['arrival']}, premium RM {e['premium']:.0f}).")
        if e["premium"] >= config.APPROVE_EXPEDITE_RM:
            approvals.append(f"Expedite {e['material']} premium RM {e['premium']:.0f}")
            items.append(dict(id=f"expedite:{e['material']}", type="expedite", material=e["material"], cost=round(e["premium"]),
                              text=f"Expedite {e['qty']:,} {e['material']} from {e['supplier']} (arrives day {e['arrival']}), premium RM {e['premium']:,.0f}",
                              reject_effect=f"No expedite of {e['material']} today; the plan is redone without it"))
    for s, v in ot.items():
        decisions.append(f"Overtime {v} min on {s} (RM {v * ctx.m.ot_cost:.0f}).")
    ot_rm = sum(ot.values()) * ctx.m.ot_cost
    if ot_rm >= config.APPROVE_OVERTIME_RM:
        approvals.append(f"Overtime total RM {ot_rm:.0f}")
        items.append(dict(id="overtime", type="overtime", cost=round(ot_rm),
                          text="Overtime " + ", ".join(f"{s} {v} min" for s, v in ot.items()) + f" (RM {ot_rm:,.0f})",
                          reject_effect="No overtime today; the plan is redone within normal capacity"))
    spend = sum(b["qty"] * ctx.m.unit_cost[b["material"]] for b in buys)
    if spend >= config.APPROVE_PURCHASE_RM:
        approvals.append(f"Purchase value RM {spend:.0f}")
        items.append(dict(id="purchases", type="purchases", cost=round(spend),
                          text=f"{len(buys)} normal purchase(s) worth RM {spend:,.0f}",
                          reject_effect="Today's normal purchases are held; they are proposed again tomorrow"))
    for r in at_risk:
        if r["projected"] is None:
            warnings.append(f"{r['order']} ({r['product']}) projected not to finish by day {st.last_day}")
    shortages = {m: v for m, v in info.items() if v["first_short"] is not None}
    return dict(day=st.day, rule=rule, projected_penalty=proj.penalty, projected_cost_without_ot=base_cost,
                at_risk=sorted(at_risk, key=lambda r: r["due"]), shortages=shortages, decisions=decisions, approvals=approvals,
                approval_items=items,
                warnings=warnings, completion=proj.completion, materials=info, caps_today=caps, station_use=used, overtime=ot,
                purchase_details=[{k: p.get(k) for k in ("material", "supplier", "qty", "expedite", "arrival", "short_qty", "premium")}
                                  for p in buys + exps])


def make_plan(ctx, hist, briefing, constraints=None):
    """Return (plan, explanation). Never raises: falls back to an EDD plan without purchases on error.
    constraints: decisions a planner rejected today: {no_expedite: {materials}, no_overtime: bool, no_purchases: bool}."""
    c = constraints or {}
    t0 = time.perf_counter()
    st = build_state(ctx, briefing, hist)
    caps = _caps_today(ctx, st)
    try:
        need = project(ctx, st, "edd", {}, caps, materials=False)
        buys, exp_cands, info = plan_purchases(ctx, hist, st, need.cons)
        if c.get("no_purchases"):
            buys = []
        exp_cands = [lv for lv in exp_cands if lv[0]["material"] not in c.get("no_expedite", ())]
        st_b = add_arrivals(st, buys)
        mat_until = _mat_horizon(ctx, st)
        projs = {r: project(ctx, st_b, r, {}, caps, mat_until) for r in RULES}
        rule = min(projs, key=lambda r: projs[r].cost)
        exps, base = _choose_expedites(ctx, st_b, rule, caps, exp_cands, mat_until, t0 + config.EXPEDITE_BUDGET_S)
        st_e = add_arrivals(st_b, exps)
        ot, proj = ({}, base) if c.get("no_overtime") else _choose_overtime(ctx, st_e, rule, caps, base, mat_until)
        runs, ot, used = _final_schedule(ctx, st_e, rule, caps, ot)
        expl = _explain(ctx, st, rule, proj, buys, exps, ot, info, base.cost, caps, used)
        purchases = [{k: p[k] for k in ("material", "supplier", "qty", "expedite")} for p in buys + exps]
    except Exception as e:  # graceful fallback
        rule, ot, purchases = "edd", {}, []
        day_st = st.clone()
        apply_arrivals(day_st, st.day)
        prio = sorted(open_orders(day_st), key=lambda o: RULES["edd"](ctx, o, day_st, st.day))
        runs, _ = schedule_day(ctx, day_st, st.day, caps, prio)
        expl = dict(day=st.day, rule="fallback-edd", error=repr(e), decisions=[], approvals=["Planner fell back to EDD rule"], at_risk=[],
                    shortages={}, warnings=[], completion={}, materials={}, caps_today=caps, station_use={}, overtime={},
                    purchase_details=[], approval_items=[])
    plan = {"day": st.day, "runs": [{"order": o, "station": s, "qty": int(q)} for o, s, q, _ in runs],
            "overtime": {s: int(v) for s, v in ot.items()}, "purchases": purchases}
    plan, errors = validate(ctx, briefing, plan)
    expl["validation_errors"] = errors
    expl["expected_runs"] = [dict(order=o, station=s, qty=g) for o, s, q, g in runs if g > 0]
    expl["plan_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return plan, expl
