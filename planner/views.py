"""Builds the planner dashboard data (one JSON document) from the service state.
Panels: material needs, job order queue (+ plan per station), machine status, what changed (+ before/after)."""
import time

HORIZON = 7  # days shown in capacity strips


def _arrival(m, p, day):
    opt = next((o for o in m.options(p["material"]) if o["supplier"] == p["supplier"]), None)
    if p["expedite"]:
        return day + m.exp_lead
    return day + opt["lead_days"] if opt else None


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
    if b is None or ver is None:
        return dict(ready=False, generated=time.time())
    day, last = b["day"], b["last_day"]
    cal = m.raw.get("calendar", {})
    plan = ver["plan"]
    exp_runs = {(r["order"], r["station"]): r["qty"] for r in ver.get("expected_runs", [])}
    risk = {r["order"]: r for r in ver["at_risk"]}
    completion = ver.get("completion", {})

    # ---------------- job order queue
    orders = []
    for o in b["orders"]:
        route = m.route[o["product"]]
        lastst = route[-1]
        done = o["wip"]
        proj = completion.get(o["id"])
        if o["due"] < day:
            status = "late"
        elif o["id"] in risk:
            status = "at_risk"
        else:
            status = "ok"
        orders.append(dict(
            id=o["id"], product=o["product"], qty=o["qty"], due=o["due"], due_date=cal.get(str(o["due"])), days_left=o["due"] - day,
            penalty=o["penalty_per_day"], rush=o.get("rush", False), received=o.get("received_day"),
            progress=[dict(station=s, done=done.get(s, 0)) for s in route], complete_pct=round(100 * done.get(lastst, 0) / max(1, o["qty"])),
            projected=proj, status=status, reason=risk.get(o["id"], {}).get("reason"),
            today=[dict(station=r["station"], qty=r["qty"], expected=exp_runs.get((o["id"], r["station"]), 0))
                   for r in plan["runs"] if r["order"] == o["id"] and exp_runs.get((o["id"], r["station"]), 0) > 0]))
    rank = {"late": 0, "at_risk": 1, "ok": 2}
    orders.sort(key=lambda x: (rank[x["status"]], x["due"], -x["penalty"]))

    # ---------------- machine status
    caps, use, ot = ver.get("caps_today", {}), ver.get("station_use", {}), plan["overtime"]
    prod_of = {o["id"]: o["product"] for o in b["orders"]}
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
        stations.append(dict(
            id=s, name=m.raw["stations"][s]["name"], status=st, nominal=nominal, capacity_today=round(caps.get(s, nominal)),
            planned_min=round(use.get(s, 0)), overtime=ot.get(s, 0),
            left_today=round(max(0, caps.get(s, nominal) + ot.get(s, 0) - use.get(s, 0))),
            strip=strip, back_day=back if (st != "UP" or affected) else None,
            estimate=(src or {}).get("certainty") if affected or st != "UP" else None,
            last_product=b["last_product_on_station"].get(s), runs=runs))

    # ---------------- material needs
    info = ver.get("materials", {})
    users = {}
    for o in b["orders"]:
        for mat, _, _ in m.base_bom[o["product"]]:
            users.setdefault(mat, []).append(o["id"])
    for e in facts.ecns:  # orders affected by ECN materials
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
    obsolete = {e["remove"]["material"] for e in facts.ecns if e["remove"]["material"] != e["add"]["material"]}
    materials = []
    for mat in sorted(set(info) | set(b["stock"]) | set(pos)):
        i = info.get(mat, {})
        lvl = {int(d): v for d, v in i.get("level", {}).items()}
        add = {}
        for bu in buys.get(mat, []):  # projection after today's decisions
            if bu["arrival"] is not None:
                add[bu["arrival"]] = add.get(bu["arrival"], 0) + bu["qty"]
        after, run = {}, 0
        for d in sorted(lvl):
            run += add.get(d, 0)
            after[d] = round(lvl[d] + run, 1)
        short_days = [d for d in sorted(after) if after[d] < -1e-6]
        materials.append(dict(
            id=mat, name=m.materials.get(mat, {}).get("name", mat), stock=b["stock"].get(mat, 0),
            need_known=i.get("need_known", 0), need_forecast=i.get("need_forecast", 0), used_by=sorted(set(users.get(mat, [])))[:12],
            on_order=sorted(pos.get(mat, []), key=lambda x: x["expected"]), first_short=i.get("first_short"),
            buys=buys.get(mat, []), level=[dict(day=d, value=after[d], before=lvl[d]) for d in sorted(after)],
            short_after=[short_days[0], short_days[-1]] if short_days else None,
            phase_out=mat in obsolete))
    materials.sort(key=lambda x: (x["short_after"] is None, (x["short_after"] or [99])[0], x["first_short"] is None, x["first_short"] or 99, x["id"]))

    # ---------------- what changed
    changes = [dict(id=r["id"], day=r["day"], sender=r.get("sender"), channel=r.get("channel"), text=r["text"], category=r.get("category"),
                    source=r.get("source"), certainty=r.get("certainty"), status=r.get("status"), effect=r.get("effect"),
                    flags=r.get("flags", []), provisional=r.get("provisional", False), suspicious=r.get("suspicious", False))
               for r in reversed(records)][:40]
    order_changes = [dict(c, version=v["n"]) for v in reversed(vers) for c in v.get("order_changes", [])]
    versions = [dict(n=v["n"], ts=v["ts"], triggers=v["triggers"], latency_ms=v["latency_ms"], projected_penalty=v["projected_penalty"],
                     at_risk=len(v["at_risk"]), advisory=v["advisory"]) for v in vers]
    approvals = [dict(kind="plan", text=t) for t in ver["approvals"] if not t.split(":")[0] in pending]
    approvals += [dict(kind="fact", msg_id=r["id"], text=f"{r['id']} from {r.get('sender')}: {r.get('effect')}") for r in records if r["id"] in pending]

    return dict(
        ready=True, generated=time.time(),
        header=dict(day=day, last_day=last, date=cal.get(str(day)), clock=clock, cost_so_far=b.get("cost_so_far"), version=ver["n"],
                    triggers=ver["triggers"], committed=committed, advisory=ver["advisory"], approved=svc.approved,
                    require_approval=svc.require_approval, latency=svc.latency_stats(), finished=svc.finished, rule=ver["rule"],
                    projected_penalty=ver["projected_penalty"], ai=dict(enabled=llm is not None, available=bool(llm and llm.available()),
                                                                        reason=getattr(llm, "reason", None), model=getattr(llm, "model", None))),
        approvals=approvals, decisions=ver["decisions"], explanation=ver.get("explanation"), warnings=ver.get("warnings", []), alerts=svc.alerts[-10:],
        orders=orders, stations=stations, materials=materials, changes=changes, order_changes=order_changes, versions=versions, diff=ver["diff"])
