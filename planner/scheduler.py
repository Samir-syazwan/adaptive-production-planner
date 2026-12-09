"""Deterministic production scheduling.

- `execute` mirrors the simulator's per-run rules exactly (WIP, 115% start limit, setup, capacity, material, scrap),
  so what we plan is what will run.
- `schedule_day` is a priority list scheduler: station by station (so units flow downstream the same day),
  orders in priority order, runs grouped by product to save setups (last product on the station first).
- `project` rolls the scheduler forward to the end of the scenario to estimate late penalties. It is used to pick
  the priority rule, overtime, and to time-phase material needs.
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field

from . import config

BIG = 10 ** 9


class _All:
    """`free` set meaning every material is unconstrained."""
    def __contains__(self, item):
        return True


ALL = _All()
NONE = frozenset()


def apply_arrivals(state, d):
    for m, q in state.arrivals.get(d, {}).items():
        state.stock[m] = max(0, state.stock.get(m, 0) + q)


def execute(ctx, state, d, s, runs, cap, free=NONE, cons=None):
    """Apply runs [(order_id, qty)] at station s exactly like the simulator. Returns [(order_id, done_qty)] and minutes used."""
    by_id = {o["id"]: o for o in state.orders}
    used, out = 0.0, []
    for oid, want in runs:
        o = by_id[oid]
        p = o["product"]
        route = ctx.m.route[p]
        i = route.index(s)
        ct = ctx.m.ct[p][s]
        avail = math.ceil(o["qty"] * config.MAX_START_FACTOR) - o["done"][s] if i == 0 else o["done"][route[i - 1]] - o["done"][s]
        setup = 0 if state.last.get(s) == p else ctx.m.setup[s]
        left = cap - used
        capq = int((left - setup) // ct) if left > setup else 0
        bom = ctx.bom_at(p, s, d)
        matq = min([int(state.stock.get(m, 0) // q) for m, q, _ in bom if m not in free] or [BIG])
        q = min(want, max(avail, 0), capq, matq)
        if q <= 0:
            out.append((oid, 0))
            continue
        used += setup + q * ct
        state.last[s] = p
        for m, mq, _ in bom:
            state.stock[m] = state.stock.get(m, 0) - mq * q
            if cons is not None:
                cons[m] += mq * q
        good = int(round(q * (1 - ctx.scrap(s, p, d))))
        o["done"][s] += good
        out.append((oid, good))
    return out, used


def _want(ctx, o, s, req, d):
    """Units order o should still process at station s, limited by WIP from the previous station."""
    route = ctx.m.route[o["product"]]
    i = route.index(s)
    avail = math.ceil(o["qty"] * config.MAX_START_FACTOR) - o["done"][s] if i == 0 else o["done"][route[i - 1]] - o["done"][s]
    rem = req[s] - o["done"][s]
    if rem <= 0 or avail <= 0:
        return 0
    return min(avail, math.ceil(rem / (1 - ctx.scrap(s, o["product"], d))))


def schedule_day(ctx, state, d, caps, prio, free=NONE, cons=None, fill=False):
    """Plan and apply one day. `free`: materials treated as unlimited. Returns (runs [(order, station, qty_requested, qty_expected)], minutes used per station)."""
    reqs = {o["id"]: ctx.required_out(o["product"], o["qty"], d) for o in prio}
    runs, used_all = [], {}
    for s in ctx.m.stations:
        cap, used, prods, alloc = caps[s], 0.0, set(), []
        tmp = defaultdict(float)  # tentative material use at this station
        setup_s = ctx.m.setup[s]
        for o in prio:
            p = o["product"]
            if s not in ctx.m.ct[p]:
                continue
            want = _want(ctx, o, s, reqs[o["id"]], d)
            if want <= 0:
                continue
            setup = 0 if (p in prods or p == state.last.get(s)) else setup_s
            left = cap - used
            ct = ctx.m.ct[p][s]
            capq = int((left - setup) // ct) if left > setup else 0
            bom = ctx.bom_at(p, s, d)
            matq = min([int((state.stock.get(m, 0) - tmp[m]) // q) for m, q, _ in bom if m not in free] or [BIG])
            q = min(want, capq, matq)
            if q <= 0:
                continue
            used += setup + q * ct
            prods.add(p)
            for m, mq, _ in bom:
                tmp[m] += mq * q
            alloc.append((o, q))
        groups = list(dict.fromkeys(o["product"] for o, _ in alloc))
        if state.last.get(s) in groups:
            groups.remove(state.last[s])
            groups.insert(0, state.last[s])
        ordered = [(o["id"], q) for g in groups for o, q in alloc if o["product"] == g]
        done, used = execute(ctx, state, d, s, ordered, cap, free, cons)
        used_all[s] = used
        runs += [(oid, s, q, got) for (oid, q), (_, got) in zip(ordered, done) if got > 0]
        if fill:  # opportunistic runs: execute only if the real day has spare capacity (e.g. an earlier run was cut)
            planned = {oid for oid, _ in ordered}
            for o in prio:
                if s in ctx.m.ct[o["product"]] and o["id"] not in planned:
                    bom = ctx.bom_at(o["product"], s, d)
                    w = min([_want(ctx, o, s, reqs[o["id"]], d)] + [int(state.stock.get(m, 0) // q) for m, q, _ in bom if m not in free])
                    if w > 0:
                        runs.append((o["id"], s, w, 0))
    return runs, used_all


# ---------------------------------------------------------------- priority rules
def _work_days(ctx, o, d):
    req = ctx.required_out(o["product"], o["qty"], d)
    return sum(max(0, req[s] - o["done"][s]) * ctx.m.ct[o["product"]][s] / ctx.m.cap[s] for s in ctx.m.route[o["product"]])


RULES = {
    "edd": lambda ctx, o, st, d: (o["due"] > st.last_day, o["due"], -o["penalty"], o["product"]),
    "penalty": lambda ctx, o, st, d: (o["due"] > st.last_day, o["due"] - o["penalty"] / 100.0, o["product"]),
    "slack": lambda ctx, o, st, d: (o["due"] > st.last_day, o["due"] - _work_days(ctx, o, d), -o["penalty"]),
}


@dataclass
class Projection:
    cost: float
    penalty: float
    completion: dict            # order id -> projected completion day (None if not within horizon)
    cons: dict = field(default_factory=dict)   # day -> {material: qty} (unconstrained mode)
    used: dict = field(default_factory=dict)   # first day minutes used per station


def open_orders(state):
    return [o for o in state.orders if o["complete"] is None]


def project(ctx, state, rule, ot_today, caps_today, materials=True):
    """Roll the plan forward from state.day to the last day. Overtime only on the first day.
    materials: True/False, or {material: last day it is limited} (after that, a normal buy placed today can cover it)."""
    st = state.clone()
    today = st.day
    penalty = 0.0
    cons = {}
    used0 = {}
    key = RULES[rule]
    for d in range(today, st.last_day + 1):
        apply_arrivals(st, d)
        caps = dict(caps_today) if d == today else {s: ctx.capacity(s, d, today, st.status) for s in ctx.m.stations}
        if d == today:
            for s, v in ot_today.items():
                caps[s] += v
        oo = open_orders(st)
        if not oo:
            break
        prio = sorted(oo, key=lambda o: key(ctx, o, st, d))
        c = defaultdict(float)
        if isinstance(materials, bool):
            free = NONE if materials else ALL
        else:
            free = {m for m, until in materials.items() if d > until}
        _, used = schedule_day(ctx, st, d, caps, prio, free, c)
        cons[d] = c
        if d == today:
            used0 = used
        for o in oo:
            if o["done"][ctx.m.route[o["product"]][-1]] >= o["qty"]:
                o["complete"] = d
            elif d >= o["due"]:
                penalty += o["penalty"]
    ot_cost = sum(ot_today.values()) * ctx.m.ot_cost
    return Projection(penalty + ot_cost, penalty, {o["id"]: o["complete"] for o in st.orders}, cons, used0)
