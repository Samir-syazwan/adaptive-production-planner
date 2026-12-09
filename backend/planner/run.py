"""Run the planner day by day against the simulator.
Usage: python -m planner.run [--url URL] [--scenario practice1.json] [--quiet] [--no-llm]
--scenario resets the simulator to that practice scenario first (needs ALLOW_RESET=1 on the server)."""
import argparse
import json
import os

from . import config
from .api import SimClient
from .engine import make_plan
from .facts_store import FactStore
from .llm import LLMExtractor
from .model import Ctx, History, Master

CHANGE_KEYS = ("id", "day", "source", "category", "certainty", "status", "effect", "flags", "errors", "summary", "fact")


def run(client, scenario=None, quiet=False, check=True, use_llm=True):
    if scenario:
        client.reset_manual(scenario)
    master = Master(client.master())
    llm = LLMExtractor(master) if use_llm else None
    if llm and not llm.available() and not quiet:
        print(f"[note] {llm.reason}; using the rule extractor")
    store = FactStore(master, llm)
    hist = History()
    name = (scenario or "live").replace(".json", "")
    os.makedirs(config.OUTPUT_DIR, exist_ok=True)
    log = open(os.path.join(config.OUTPUT_DIR, f"{name}_plans.jsonl"), "w")
    times, mismatches = [], 0
    while True:
        b = client.briefing()
        if b["finished"]:
            break
        changes = store.process(b)
        ctx = Ctx(master, store.facts)          # fresh per day: facts may have changed
        plan, expl = make_plan(ctx, hist, b)
        expl["changes"] = [{k: c.get(k) for k in CHANGE_KEYS} for c in changes]
        expl["approvals"] += [f"{c['id']}: {fl}" for c in changes for fl in c["flags"] if fl.startswith(("Needs", "Possible", "Repair"))]
        expl["extract_ms"] = changes[0]["extract_ms"] if changes else 0
        times.append(expl["plan_ms"] + expl["extract_ms"])
        if check:  # server-side dry run: compare what the simulator would do with what we expect
            dry = client.dry_run(plan)
            exp = {(r["order"], r["station"]): r["qty"] for r in expl["expected_runs"]}
            got = {}
            for r in dry.get("runs", []):
                got[(r["order"], r["station"])] = got.get((r["order"], r["station"]), 0) + r.get("done", 0)
            diff = {f"{k[0]}/{k[1]}": (exp.get(k, 0), got.get(k, 0)) for k in set(exp) | set(got) if exp.get(k, 0) != got.get(k, 0)}
            expl["dry_run_diff"] = diff
            mismatches += bool(diff)
        res = client.submit(plan)
        log.write(json.dumps(dict(plan=plan, explanation=expl, result=res), default=str) + "\n")
        if not quiet:
            print(f"day {b['day']:2d} rule={expl['rule']:8s} runs={len(plan['runs']):3d} buys={len(plan['purchases']):2d} "
                  f"ot={sum(plan['overtime'].values()):4d} at_risk={len(expl['at_risk']):2d} {expl['plan_ms']:7.1f} ms "
                  f"cost={res.get('cost_so_far')}")
            for c in changes:
                print(f"        {c['id']} [{c['source']}/{c['category']}/{c['status']}] {c.get('effect')}")
    log.close()
    rep = client.report()
    rep["plan_ms"] = dict(avg=round(sum(times) / max(1, len(times)), 1), max=max(times or [0]))
    rep["dry_run_mismatch_days"] = mismatches
    rep["messages"] = dict(total=len(store.records), by_source={s: sum(1 for r in store.records.values() if r.get("source") == s) for s in ("llm", "rules")},
                           held=len(store.pending), unusable=sum(1 for r in store.records.values() if r.get("status") == "unusable"))
    if llm:
        rep["llm"] = dict(llm.totals, model=llm.model, available=llm.client is not None, reason=llm.reason)
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None)
    ap.add_argument("--scenario", default=None)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--no-llm", action="store_true", help="rule extractor only")
    a = ap.parse_args()
    print(json.dumps(run(SimClient(a.url), a.scenario, a.quiet, use_llm=not a.no_llm), indent=1))


if __name__ == "__main__":
    main()
