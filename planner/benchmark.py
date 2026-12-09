"""Compare the planner with baseline_client.py on practice scenarios (simulator must run with ALLOW_RESET=1).
Usage: python -m planner.benchmark [--url URL] [--scenarios practice1.json practice2.json] [--skip-baseline]"""
import argparse
import json
import os
import subprocess
import sys

from . import config
from .api import SimClient
from .run import run

ROOT = os.path.join(os.path.dirname(__file__), "..")


def row(name, who, rep):
    c, k = rep["cost"], rep["kpi"]
    ms = rep.get("plan_ms", {})
    return (f"{name:10s} {who:8s} {rep['total_cost']:>10.0f} {c['late_penalty']:>9.0f} {c['overtime']:>7.0f} {c['expedite']:>8.0f} "
            f"{c['holding']:>7.0f} {c['waste'] + c['obsolete']:>7.0f} {k['on_time_pct']:>6.1f} {k['late_days']:>5d} "
            f"{k['shortage_events']:>5d} {ms.get('avg', '-'):>7} {ms.get('max', '-'):>7}")


def run_baseline(url):
    """Run the provided baseline client against the current scenario; show its error instead of hiding it."""
    p = subprocess.run([sys.executable, os.path.join(ROOT, "baseline_client.py"), url], capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("baseline_client.py failed:\n" + "\n".join(p.stderr.strip().splitlines()[-6:]))
    return json.loads(p.stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=config.SIM_URL)
    ap.add_argument("--scenarios", nargs="+", default=["practice1.json", "practice2.json"])
    ap.add_argument("--skip-baseline", action="store_true")
    ap.add_argument("--no-llm", action="store_true")
    a = ap.parse_args()
    client = SimClient(a.url)
    lines, results = [], {}
    for sc in a.scenarios:
        name = sc.replace(".json", "")
        if not a.skip_baseline:
            client.reset_manual(sc)
            base = run_baseline(a.url)
            results[(name, "baseline")] = base
            lines.append(row(name, "baseline", base))
        ours = run(client, sc, quiet=True, use_llm=not a.no_llm)
        results[(name, "planner")] = ours
        lines.append(row(name, "planner", ours))
    print(f"{'scenario':10s} {'client':8s} {'total RM':>10s} {'late':>9s} {'OT':>7s} {'expedite':>8s} {'holding':>7s} {'waste':>7s} "
          f"{'ontime%':>6s} {'lateD':>5s} {'short':>5s} {'avg ms':>7s} {'max ms':>7s}")
    print("\n".join(lines))
    os.makedirs(config.OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(config.OUTPUT_DIR, "benchmark.json"), "w") as f:
        json.dump({f"{k[0]}/{k[1]}": v for k, v in results.items()}, f, indent=1)


if __name__ == "__main__":
    main()
