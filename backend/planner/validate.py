"""Plan validation before submission: schema, references and limits. Invalid entries are dropped and reported,
so a bad entry never reaches the simulator and the rest of the plan still runs."""

MAX_PURCHASE_QTY = 100000


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def validate(ctx, briefing, plan):
    errors = []
    day = briefing["day"]
    clean = {"day": day, "runs": [], "overtime": {}, "purchases": []}
    if plan.get("day") != day:
        errors.append(f"plan day {plan.get('day')} != briefing day {day}; corrected")
    orders = {o["id"]: o for o in briefing["orders"]}
    for r in plan.get("runs", []):
        o = orders.get(r.get("order"))
        if not o:
            errors.append(f"run for unknown/closed order dropped: {r}")
        elif r.get("station") not in ctx.m.ct[o["product"]]:
            errors.append(f"run on station not in routing dropped: {r}")
        elif not _int(r.get("qty")) or r["qty"] <= 0 or r["qty"] > o["qty"] * 2:
            errors.append(f"run with bad qty dropped: {r}")
        else:
            clean["runs"].append({"order": r["order"], "station": r["station"], "qty": r["qty"]})
    for s, v in plan.get("overtime", {}).items():
        if s not in ctx.m.cap or not _int(v) or not 0 <= v <= ctx.m.ot_max:
            errors.append(f"bad overtime dropped: {s}={v}")
        elif v > 0:
            clean["overtime"][s] = v
    for p in plan.get("purchases", []):
        sup = {o["supplier"] for o in ctx.m.options(p.get("material"))}
        if p.get("supplier") not in sup:
            errors.append(f"purchase with unknown material/supplier dropped: {p}")
        elif not _int(p.get("qty")) or not 0 < p["qty"] <= MAX_PURCHASE_QTY:
            errors.append(f"purchase with bad qty dropped: {p}")
        elif not isinstance(p.get("expedite", False), bool):
            errors.append(f"purchase with bad expedite flag dropped: {p}")
        else:
            clean["purchases"].append({k: p[k] for k in ("material", "supplier", "qty")} | {"expedite": p.get("expedite", False)})
    return clean, errors
