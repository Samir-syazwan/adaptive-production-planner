"""Builds the Kenari Planner dashboard data (one JSON document) from the service state.

Everything comes from the simulator API (master, briefing, report, clock, plan dry runs) and the planner's own
results and history. Values are tagged by kind where it matters: actual (simulator), planned (today's plan),
forecast (planner projection) and AI-estimated (facts read from messages)."""
import json
import os
import time

from . import config

HORIZON = 7  # days shown in capacity strips


def _arrival(m, p, day):
    opt = next((o for o in m.options(p["material"]) if o["supplier"] == p["supplier"]), None)
    if p["expedite"]:
        return day + m.exp_lead
    return day + opt["lead_days"] if opt else None


def _baseline(scenario):
    """Offline evaluation results (output/evaluation.json, else benchmark.json) for this scenario, if any."""
    for fn in ("evaluation.json", "benchmark.json"):
        path = os.path.join(config.OUTPUT_DIR, fn)
        try:
            data = json.load(open(path))
        except (OSError, ValueError):
            continue
        if fn == "evaluation.json" and scenario in data:
            b, p = data[scenario]["baseline"], data[scenario]["planner"]
        elif f"{scenario}/baseline" in data and f"{scenario}/planner" in data:
            b, p = data[f"{scenario}/baseline"], data[f"{scenario}/planner"]
        else:
            continue
        pick = lambda r: dict(total_cost=r["total_cost"], cost=r["cost"], on_time_pct=r["kpi"]["on_time_pct"],
                              orders_done=r["kpi"]["orders_done"], shortage_events=r["kpi"]["shortage_events"], late_days=r["kpi"]["late_days"])
        return dict(source=fn, scenario=scenario, baseline=pick(b), planner=pick(p))
    return None


def _gantt(m, s, runs, last_product, ct_of):
    """Planned timeline of one station today: setup and run segments in execution order (minutes from shift start)."""
    t, segs, prev, setups = 0.0, [], last_product, 0
    for r in runs:
        p = r["product"]
        if p != prev:
            segs.append(dict(kind="setup", product=p, start=round(t, 1), end=round(t + m.setup[s], 1)))
            t += m.setup[s]
            setups += 1
        dur = r["qty"] * ct_of(p, s)
        segs.append(dict(kind="run", order=r["order"], product=p, qty=r["qty"], start=round(t, 1), end=round(t + dur, 1)))
        t += dur
        prev = p
    return segs, setups


def _affected(rec, b, m, facts):
    """Plain list of what a message affects, from its applied fact."""
    k, f = rec.get("kind"), rec.get("fact") or {}
    if k == "breakdown":
        orders = [o["id"] for o in b["orders"] if f.get("station") in m.route[o["product"]]]
        return [f"Station {f.get('station')}"] + ([f"{len(orders)} open orders use {f.get('station')}"] if orders else [])
    if k == "ecn":
        orders = [o["id"] for o in b["orders"] if o["product"] == f.get("product")]
        return [f"Product {f.get('product')}", f"Material {f['remove']['material']} → {f['add']['material']}"] + \
               ([f"Orders {', '.join(orders[:6])}"] if orders else [])
    if k == "supplier_delay":
        pos = [p["id"] for p in b["purchase_orders"] if p["supplier"] == f.get("supplier") and facts.expected_arrival(p) > p["promised_arrival"]]
        return [f"Supplier {f.get('supplier')}"] + ([f"{len(pos)} purchase orders arrive later"] if pos else [])
    if k == "quality_hold":
        orders = [o["id"] for o in b["orders"] if any(mm == f.get("material") for mm, _, _ in m.base_bom[o["product"]])]
        return [f"Material {f.get('material')} (−{f.get('qty'):g} units)"] + ([f"{len(orders)} open orders use it"] if orders else [])
    if k == "yield_drop":
        return [f"Station {f.get('station')}", f"Product {f.get('product') or 'all products'}"]
    return []


def build(svc):
    with svc.lock:
        b, store, m = svc.last_briefing, svc.store, svc.master
        vers = list(svc.versions)
        ver = vers[-1] if vers else None
        facts = store.facts
        records = list(store.records.values())
        pending = set(store.pending)
        clock, committed = dict(svc.clock), svc.committed
        if clock.get("seconds_left_in_day") is not None:  # age the server value to "now"
            clock["seconds_left_in_day"] = max(0.0, clock["seconds_left_in_day"] - (time.time() - svc.clock_at))
        llm = svc.llm
        report, history, last_result, dryrun = svc.report, list(svc.history), svc.last_result, svc.dryrun
        decided, rejected = dict(getattr(svc, "decisions", {})), list(getattr(svc, "rejected", {}).items())
    if b is None or ver is None:
        return dict(ready=False, generated=time.time())
    day, last = b["day"], b["last_day"]
    cal = m.raw.get("calendar", {})
    plan = ver["plan"]
    exp_runs = {(r["order"], r["station"]): r["qty"] for r in ver.get("expected_runs", [])}
    risk = {r["order"]: r for r in ver["at_risk"]}
    completion = ver.get("completion", {})
    ct_of = lambda p, s: m.ct[p][s]

    # ---------------- job order queue
    orders = []
    for o in b["orders"]:
        route = m.route[o["product"]]
        lastst = route[-1]
        done = o["wip"]
        proj = completion.get(o["id"])
        status = "late" if o["due"] < day else ("at_risk" if o["id"] in risk else "ok")
        orders.append(dict(
            id=o["id"], product=o["product"], product_name=m.raw["products"][o["product"]]["name"], qty=o["qty"], due=o["due"],
            due_date=cal.get(str(o["due"])), days_left=o["due"] - day, penalty=o["penalty_per_day"], rush=o.get("rush", False),
            received=o.get("received_day"), remaining=max(0, o["qty"] - done.get(lastst, 0)),
            progress=[dict(station=s, done=done.get(s, 0)) for s in route], complete_pct=round(100 * done.get(lastst, 0) / max(1, o["qty"])),
            projected=proj, status=status, reason=risk.get(o["id"], {}).get("reason"),
            today=[dict(station=r["station"], qty=r["qty"], expected=exp_runs.get((o["id"], r["station"]), 0))
                   for r in plan["runs"] if r["order"] == o["id"] and exp_runs.get((o["id"], r["station"]), 0) > 0]))
    rank = {"late": 0, "at_risk": 1, "ok": 2}
    orders.sort(key=lambda x: (rank[x["status"]], x["due"], -x["penalty"]))

    # ---------------- machines (planned + estimated capacity; actual from the last executed day when reported)
    caps, use, ot = ver.get("caps_today", {}), ver.get("station_use", {}), plan["overtime"]
    prod_of = {o["id"]: o["product"] for o in b["orders"]}
    actual = (last_result or {}).get("capacity_used", {})
    stations = []
    for s in m.stations:
        nominal = m.cap[s]
        strip = []
        for d in range(day, min(last, day + HORIZON - 1) + 1):
            loss = facts.station_loss.get((s, d), 0)
            avail = caps.get(s, nominal) if d == day else max(0, nominal - loss)
            strip.append(dict(day=d, date=cal.get(str(d)), available=round(avail), nominal=nominal))
        back = next((x["day"] for x in strip if x["available"] >= nominal), None)
        st = b["station_status"][s]
        affected = any(x["available"] < nominal for x in strip)
        src = next((r for r in reversed(records) if r.get("kind") == "breakdown" and r.get("fact", {}).get("station") == s), None)
        runs = [dict(order=r["order"], product=prod_of.get(r["order"]), qty=exp_runs.get((r["order"], s), 0))
                for r in plan["runs"] if r["station"] == s and exp_runs.get((r["order"], s), 0) > 0]
        segs, setups = _gantt(m, s, runs, b["last_product_on_station"].get(s), ct_of)
        cap_today, planned = caps.get(s, nominal), use.get(s, 0)
        avail_total = cap_today + ot.get(s, 0)
        stations.append(dict(
            id=s, name=m.raw["stations"][s]["name"], status=st, nominal=nominal, capacity_today=round(cap_today),
            planned_min=round(planned), overtime=ot.get(s, 0), left_today=round(max(0, avail_total - planned)),
            utilization=round(100 * planned / avail_total) if avail_total else None,
            bottleneck=bool(avail_total) and planned >= avail_total - 5, setup_min=m.setup[s], setups_planned=setups,
            setup_planned_min=setups * m.setup[s], strip=strip, back_day=back if (st != "UP" or affected) else None,
            estimate=(src or {}).get("certainty") if affected or st != "UP" else None,
            last_product=b["last_product_on_station"].get(s), runs=runs, gantt=segs,
            actual=dict(day=last_result["day"], used=actual[s]["used"], capacity=actual[s]["capacity"]) if s in actual else None))

    # ---------------- materials
    info = ver.get("materials", {})
    users = {}
    for o in b["orders"]:
        for mat, _, _ in m.base_bom[o["product"]]:
            users.setdefault(mat, []).append(o["id"])
    for e in facts.ecns:
        for o in b["orders"]:
            if o["product"] == e["product"]:
                users.setdefault(e["add"]["material"], []).append(o["id"])
    pos = {}
    for p in b["purchase_orders"]:
        exp = facts.expected_arrival(p)
        pos.setdefault(p["material"], []).append(dict(id=p["id"], supplier=p["supplier"], qty=p["qty"], promised=p["promised_arrival"],
                                                       expected=exp, delayed=exp > p["promised_arrival"]))
    buys = {}
    for p in plan["purchases"]:
        buys.setdefault(p["material"], []).append(dict(p, arrival=_arrival(m, p, day)))
    why = {}
    for d in ver.get("purchase_details", []):
        why.setdefault(d["material"], []).append(d)
    obsolete = {e["remove"]["material"] for e in facts.ecns if e["remove"]["material"] != e["add"]["material"]}
    materials = []
    for mat in sorted(set(info) | set(b["stock"]) | set(pos)):
        i = info.get(mat, {})
        unit = m.unit_cost.get(mat, 0)
        lvl = {int(d): v for d, v in i.get("level", {}).items()}
        add = {}
        for bu in buys.get(mat, []):
            if bu["arrival"] is not None:
                add[bu["arrival"]] = add.get(bu["arrival"], 0) + bu["qty"]
        after, run = {}, 0
        for d in sorted(lvl):
            run += add.get(d, 0)
            after[d] = round(lvl[d] + run, 1)
        short_days = [d for d in sorted(after) if after[d] < -1e-6]
        reasons = []
        for d in why.get(mat, []):
            opt = next((o for o in m.options(mat) if o["supplier"] == d["supplier"]), {})
            cost = d["qty"] * unit * opt.get("price_factor", 1) * (m.exp_factor if d["expedite"] else 1)
            txt = (f"Expedite {d['qty']:,} from {d['supplier']} to arrive day {d['arrival']}: covers a shortage of "
                   f"{d.get('short_qty') or 0:,} units for known orders; premium RM {d.get('premium') or 0:,.0f}, "
                   f"kept because the projected late penalty saved is larger." if d["expedite"] else
                   f"Buy {d['qty']:,} from {d['supplier']} (arrives day {d['arrival']}): covers {d.get('short_qty') or 0:,} units "
                   f"projected short from that day (open orders plus forecast demand); rounded to MOQ / order multiple.")
            reasons.append(dict(text=txt, est_cost=round(cost), expedite=d["expedite"]))
        materials.append(dict(
            id=mat, name=m.materials.get(mat, {}).get("name", mat), unit_cost=unit, stock=b["stock"].get(mat, 0),
            need_known=i.get("need_known", 0), need_forecast=i.get("need_forecast", 0), used_by=sorted(set(users.get(mat, [])))[:12],
            on_order=sorted(pos.get(mat, []), key=lambda x: x["expected"]), incoming=sum(p["qty"] for p in pos.get(mat, [])),
            first_short=i.get("first_short"), buys=buys.get(mat, []), reasons=reasons,
            level=[dict(day=d, value=after[d], before=lvl[d]) for d in sorted(after)],
            end_balance=after[max(after)] if after else None, min_balance=min(after.values()) if after else None,
            short_after=[short_days[0], short_days[-1]] if short_days else None, phase_out=mat in obsolete,
            suppliers=[dict(supplier=o["supplier"], lead_days=o["lead_days"], moq=o["moq"], multiple=o["order_multiple"],
                            unit_price=round(unit * o["price_factor"], 2)) for o in m.options(mat)]))
    materials.sort(key=lambda x: (x["short_after"] is None, (x["short_after"] or [99])[0], x["first_short"] is None, x["first_short"] or 99, x["id"]))

    # ---------------- events (messages + order-book changes)
    changes = [dict(id=r["id"], day=r["day"], sender=r.get("sender"), channel=r.get("channel"), text=r["text"], category=r.get("category"),
                    source=r.get("source"), certainty=r.get("certainty"), status=r.get("status"), effect=r.get("effect"),
                    flags=r.get("flags", []), provisional=r.get("provisional", False), suspicious=r.get("suspicious", False),
                    summary=r.get("summary"), affected=_affected(r, b, m, facts) if r.get("status") in ("applied", "approved") else [])
               for r in reversed(records)][:60]
    order_changes = [dict(c, version=v["n"], day=v["day"]) for v in reversed(vers) for c in v.get("order_changes", [])]
    versions = [dict(n=v["n"], ts=v["ts"], triggers=v["triggers"], latency_ms=v["latency_ms"], projected_penalty=v["projected_penalty"],
                     at_risk=len(v["at_risk"]), advisory=v["advisory"]) for v in vers]
    # decisions a human can approve or reject; held messages (apply / reject); other review notes (information)
    items = ver.get("approval_items", [])
    approvals = [dict(kind="decision", id=i["id"], type=i["type"], text=i["text"], cost=i.get("cost"), reject_effect=i.get("reject_effect"),
                      status=decided.get(i["id"], "pending")) for i in items if decided.get(i["id"]) != "rejected"]  # gone at once, before the replan lands
    approvals += [dict(kind="fact", msg_id=r["id"], text=f"{r['id']} from {r.get('sender')}: {r.get('effect')}", status="pending")
                  for r in records if r["id"] in pending]
    engine_texts = ("Expedite ", "Overtime total", "Purchase value", "Planner fell back")
    approvals += [dict(kind="review", text=t, status="info") for t in ver["approvals"]
                  if not t.startswith(engine_texts) and t.split(":")[0] not in pending]
    rejected_items = [dict(id=k, text=v["text"], reject_effect=v.get("reject_effect")) for k, v in rejected]

    # ---------------- KPIs (actual from /report; shortage risk is the planner's forecast)
    k = (report or {}).get("kpi", {})
    kpis = dict(total_cost=(report or {}).get("total_cost", b.get("cost_so_far")), cost=(report or {}).get("cost"),
                on_time_pct=k.get("on_time_pct"), orders_done=k.get("orders_done"), open_orders=k.get("open_orders", len(b["orders"])),
                orders_total=k.get("orders_total"), late_days=k.get("late_days"), shortage_events=k.get("shortage_events"),
                shortage_risks=sum(1 for x in materials if x["short_after"]), late_orders=sum(1 for o in orders if o["status"] == "late"),
                at_risk_orders=sum(1 for o in orders if o["status"] == "at_risk"), scenario=(report or {}).get("scenario"))

    return dict(
        ready=True, generated=time.time(), plan_ts=ver["ts"],
        header=dict(day=day, last_day=last, date=cal.get(str(day)), clock=clock, cost_so_far=b.get("cost_so_far"), version=ver["n"],
                    triggers=ver["triggers"], committed=committed, advisory=ver["advisory"], approved=svc.approved,
                    require_approval=svc.require_approval, latency=svc.latency_stats(), finished=svc.finished, rule=ver["rule"],
                    projected_penalty=ver["projected_penalty"], ai=dict(enabled=llm is not None, available=bool(llm and llm.available()),
                                                                        reason=getattr(llm, "reason", None), model=getattr(llm, "model", None))),
        kpis=kpis, history=history, baseline=_baseline(kpis["scenario"]) if kpis["scenario"] else None,
        metrics=[dict(day=x["day"], latency_ms=x["latency_ms"], triggers=x["triggers"]) for x in svc.metrics[-200:]],
        approvals=approvals, rejected=rejected_items,
        pending=sum(1 for a in approvals if a["status"] == "pending"), decisions=ver["decisions"], explanation=ver.get("explanation"), warnings=ver.get("warnings", []),
        alerts=svc.alerts[-10:], dryrun=dryrun if dryrun and dryrun.get("day") == day else None,
        last_result=dict(day=last_result["day"]) if last_result else None,
        orders=orders, stations=stations, materials=materials, changes=changes, order_changes=order_changes, versions=versions, diff=ver["diff"],
        workflow=_workflow(svc, ver, committed))


WORKFLOW_STEPS = [("read_briefing", "Read briefing", "GET /briefing from the simulator"),
                  ("understand_messages", "Understand messages", "Rules now; AI (LangChain) refines in the background"),
                  ("optimise", "Optimise", "Deterministic scheduler, MRP and expedite search"),
                  ("validate", "Validate", "Every plan checked against the simulator's rules"),
                  ("explain", "Explain", "Template now; AI summary follows, number-checked"),
                  ("approval_gate", "Approval gate", "Pauses (interrupt) for a human decision when required"),
                  ("commit", "Commit", "Dry run, then POST /plan before the day ends")]


def _workflow(svc, ver, committed):
    """Where today's run of the LangGraph workflow stands, for the AI Planner page."""
    paused = getattr(svc, "paused", None) is not None
    at = "commit" if committed else ("approval_gate" if paused else ("commit" if ver else "read_briefing"))
    state = "done" if committed else ("waiting" if paused else "ready")
    return dict(framework="LangGraph", steps=[dict(id=i, label=l, note=n) for i, l, n in WORKFLOW_STEPS], at=at, state=state,
                runs=getattr(getattr(svc, "graph", None), "seq", 0))
