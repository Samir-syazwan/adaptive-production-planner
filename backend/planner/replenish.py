"""Deterministic material replenishment (time-phased MRP).

Demand per day = consumption of the projected production schedule (known orders, ECN-aware BOM)
               + forecast use of orders not yet received (history rate).
Supply per day = stock + open POs at their expected arrival (after known supplier delays).
Normal buy: fastest supplier, covering shortages from its arrival day through the next review plus a safety
window (supplier delay quantile from history). Shortages that hit before a normal buy can arrive become
expedite candidates; the engine keeps an expedite only if the projection says it saves more than its premium.
"""
import math

from . import config


def round_qty(opt, qty):
    qty = max(qty, opt["moq"])
    return int(math.ceil(qty / opt["order_multiple"]) * opt["order_multiple"])


def _level(stock, demand, supply, days):
    """Projected end-of-day stock per day (negative = shortage, demand carried forward)."""
    lvl, out = stock, {}
    for d in days:
        lvl += supply.get(d, 0) - demand.get(d, 0)
        out[d] = lvl
    return out


def plan_purchases(ctx, hist, state, cons):
    today, last = state.day, state.last_day
    rates = {d: hist.material_rate(ctx, d) for d in range(today, last + 1)}  # ECN-aware forecast per day
    rate = {k: max(r.get(k, 0) for r in rates.values()) for k in {k for r in rates.values() for k in r}}
    f_end = last - config.FORECAST_STOP_BEFORE_END
    days = list(range(today, last + 1))
    needed = set(rate) | {m for c in cons.values() for m in c}
    buys, expedites, info = [], [], {}
    for m in sorted(needed):
        opts = ctx.m.options(m)
        known = {d: cons.get(d, {}).get(m, 0.0) for d in days}
        demand = {d: known[d] + (rates[d].get(m, 0.0) if today < d <= f_end else 0.0) for d in days}
        supply = {d: state.arrivals.get(d, {}).get(m, 0.0) for d in days}
        stock = state.stock.get(m, 0)
        lvl = _level(stock, demand, supply, days)
        lvl_known = _level(stock, known, supply, days)
        rec = dict(stock=stock, need_known=round(sum(known.values()), 2), need_forecast=round(sum(demand.values()) - sum(known.values()), 2),
                   on_order=[(d, q) for d, q in sorted(supply.items()) if q > 0],
                   first_short=next((d for d in days if lvl_known[d] < -1e-9), None), buy=None, expedite=None,
                   level={d: round(v, 1) for d, v in lvl_known.items()})
        info[m] = rec
        if not opts:
            continue
        normal = min(opts, key=lambda o: (o["lead_days"], o["price_factor"]))
        lead = normal["lead_days"]
        exp_q = 0
        if lead > ctx.m.exp_lead:
            lo, hi = today + ctx.m.exp_lead, min(today + lead - 1, today + ctx.m.exp_lead + config.EXPEDITE_COVER_DAYS - 1, last)
            # only expedite for known orders (forecast demand can wait for the next normal order).
            # Offer one option per cover length (1..N days of shortage); the engine picks the one that pays most.
            levels, seen = [], set()
            needs = [max([-lvl_known[x] for x in range(lo, d + 1)] + [0]) for d in range(lo, hi + 1)]
            # partial quantities too: a small expedite for the most urgent orders can beat covering every late order
            needs = sorted(set(needs + [needs[-1] * k for k in (0.25, 0.5, 0.75)]))
            for need in needs:
                if need <= 1e-9:
                    continue
                best = min(opts, key=lambda o: round_qty(o, need) * o["price_factor"])
                q = round_qty(best, need)
                if q in seen:
                    continue
                seen.add(q)
                premium = q * ctx.m.unit_cost[m] * best["price_factor"] * (ctx.m.exp_factor - 1)
                levels.append(dict(material=m, supplier=best["supplier"], qty=q, expedite=True, premium=round(premium, 2),
                                   arrival=lo, short_qty=math.ceil(need)))
            if levels:
                expedites.append(levels)
        lo = today + lead
        if lo > last:
            continue
        hi = min(lo + config.REVIEW_DAYS + hist.delay_q[normal["supplier"]], last)
        short = max([-lvl[d] for d in range(lo, hi + 1)] + [0])
        if short > 1e-9:
            q = round_qty(normal, short)
            buys.append(dict(material=m, supplier=normal["supplier"], qty=q, expedite=False, arrival=lo, short_qty=math.ceil(short)))
            rec["buy"] = q
    return buys, expedites, info


def add_arrivals(state, purchases):
    st = state.clone()
    for p in purchases:
        a = st.arrivals.setdefault(p["arrival"], {})
        a[p["material"]] = a.get(p["material"], 0) + p["qty"]
    return st
