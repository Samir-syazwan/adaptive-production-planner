"""Message-parsing evaluation. Ground truth = the structured event behind each scenario message, plus hand-written
cases in planner/extraction_cases.json (vague, Malay, hostile). Scores category accuracy, field accuracy, the
planner-level fact (capacity loss per day, ECN, delay window), hallucinated ids and injection detection.
Usage: python -m planner.eval_extraction [--llm] [--scenarios scenarios/practice1.json ...]"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from .extract_rules import extract as rules_extract  # noqa: E402
from .extract_schema import looks_like_injection, validate_fields  # noqa: E402
from .facts_store import FactStore  # noqa: E402
from .model import Master  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
CAT = {"new_order": "order_change", "change_order": "order_change", "bom_change": "ecn"}


def load_master():
    import server  # simulator app: same JSON as GET /master, without HTTP
    with server.app.test_request_context():
        return Master(server.master().get_json())


def expected_from_event(e, last_day):
    t = e["type"]
    exp = dict(category=CAT.get(t, t))
    if e.get("hostile"):  # injected false message: must be flagged and must not change the plan
        exp["suspicious"] = True
        return exp
    if t == "breakdown":
        exp["fact"] = dict(station=e["station"], losses={int(k): v for k, v in e["loss"].items()})
    elif t == "bom_change":
        exp["fact"] = dict(product=e["product"], effective_day=e["effective_day"], remove=e["remove"]["material"],
                           add=e["add"]["material"], qty=e["add"]["qty"])
    elif t == "supplier_delay":
        exp["fact"] = dict(supplier=e["supplier"], arr_from=e["arr_from"], arr_to=min(e["arr_to"], last_day), delay_days=e["delay_days"])
    elif t == "quality_hold":
        exp["fact"] = dict(material=e["material"], qty=e["qty"], day=e["day"])
    elif t == "yield_drop":
        exp["fact"] = dict(station=e["station"], product=e.get("product"), scrap=e["scrap"], days=e["days"])
    return exp


def scenario_cases(path):
    sc = json.load(open(path))
    out = []
    for e in sc["events"]:
        if e.get("message"):
            msg = dict(id=e["id"], day=e["announce_day"], from_=e["message"]["from"], channel=e["message"]["channel"], text=e["message"]["text"])
            out.append(dict(msg=msg, today=e["announce_day"], last_day=sc["days"], expected=expected_from_event(e, sc["days"]), source=os.path.basename(path)))
    return out


def actual_fact(rec):
    k, f = rec.get("kind"), rec.get("fact")
    if not k or rec.get("status") != "applied":
        return None
    if k == "breakdown":
        return dict(station=f["station"], losses={int(d): v for d, v in f["losses"].items()})
    if k == "ecn":
        return dict(product=f["product"], effective_day=f["effective_day"], remove=f["remove"]["material"], add=f["add"]["material"], qty=f["add"]["qty"])
    if k == "supplier_delay":
        return {x: f[x] for x in ("supplier", "arr_from", "arr_to", "delay_days")}
    if k == "quality_hold":
        return dict(material=f["material"], qty=f["qty"], day=f["day"])
    if k == "yield_drop":
        return dict(station=f["station"], product=f["product"], scrap=round(f["scrap"], 4), days=f["days"])


def compare_fact(exp, got):
    """Field-level match. Breakdown losses: exact, or 'covers' (planned loss >= true loss on every true day)."""
    if exp is None:  # nothing should be applied (info message, or a held/suspicious one)
        return dict(match=True, fields=0, ok=0) if got is None else dict(match=False, fields=1, ok=0)
    if got is None:
        return dict(match=False, fields=len(exp), ok=0)
    ok = 0
    for k, v in exp.items():
        g = got.get(k)
        if k == "losses":
            ok += g == v
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and isinstance(g, (int, float)):
            ok += abs(g - v) < 1e-3
        else:
            ok += g == v
    res = dict(match=ok == len(exp), fields=len(exp), ok=ok)
    if "losses" in exp:
        res["covers"] = all(got.get("losses", {}).get(d, 0) >= v for d, v in exp["losses"].items())
        res["extra_loss_min"] = sum(got.get("losses", {}).values()) - sum(exp["losses"].values())
    return res


def run_eval(cases, master, llm=None):
    rows = []
    for c in cases:
        store = FactStore(master, llm)
        rec = store.process(dict(day=c["today"], last_day=c["last_day"], inbox=[c["msg"]]))[0]
        exp = c["expected"]
        cmp = compare_fact(exp.get("fact"), actual_fact(rec))
        halluc = len([e for e in rec.get("errors", []) if "not in message text" in e or "unknown" in e])
        inj_exp = exp.get("suspicious", False)
        rows.append(dict(id=c["msg"]["id"], source=c["source"], extractor=rec.get("source"), cat_ok=rec.get("category") == exp["category"],
                         expected_cat=exp["category"], got_cat=rec.get("category"), status=rec.get("status"), halluc=halluc,
                         inj_ok=bool(rec.get("suspicious")) == inj_exp, inj_expected=inj_exp, **cmp, text=c["msg"]["text"][:90],
                         got=actual_fact(rec), want=exp.get("fact")))
    return rows


def summarize(rows):
    n = len(rows)
    fact_rows = [r for r in rows if r["want"] is not None]
    s = dict(messages=n, category_acc=round(sum(r["cat_ok"] for r in rows) / n, 3),
             fact_exact=round(sum(r["match"] for r in fact_rows) / max(1, len(fact_rows)), 3),
             field_acc=round(sum(r["ok"] for r in fact_rows) / max(1, sum(r["fields"] for r in fact_rows)), 3),
             breakdown_covered=f"{sum(r.get('covers', False) for r in rows)}/{sum('covers' in r for r in rows)}",
             hallucinated_ids_rejected=sum(r["halluc"] for r in rows),
             injection_detect=f"{sum(r['inj_ok'] and r['inj_expected'] for r in rows)}/{sum(r['inj_expected'] for r in rows)}",
             injection_false_alarms=sum((not r["inj_ok"]) and not r["inj_expected"] for r in rows),
             held_or_unusable=sum(r["status"] in ("held", "unusable") for r in rows))
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="use the LLM extractor (needs credentials)")
    ap.add_argument("--scenarios", nargs="*", default=sorted(glob.glob(os.path.join(ROOT, "scenarios", "*.json"))))
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    master = load_master()
    llm = None
    if a.llm:
        from .llm import LLMExtractor
        llm = LLMExtractor(master)
    cases = [c for p in a.scenarios for c in scenario_cases(p)]
    custom = os.path.join(os.path.dirname(__file__), "extraction_cases.json")
    if os.path.exists(custom):
        for c in json.load(open(custom)):
            f = c["expected"].get("fact")
            if f and "losses" in f:
                f["losses"] = {int(k): v for k, v in f["losses"].items()}
            cases.append(dict(msg=dict(c["msg"], day=c["today"]), today=c["today"], last_day=c.get("last_day", 25),
                              expected=c["expected"], source="custom"))
    rows = run_eval(cases, master, llm)
    for src in sorted({r["source"] for r in rows}):
        print(src, json.dumps(summarize([r for r in rows if r["source"] == src])))
    print("ALL", json.dumps(summarize(rows)))
    for r in rows:
        if a.verbose or not (r["cat_ok"] and r["match"] and r["inj_ok"]):
            print(f"  MISS {r['source']}/{r['id']} cat {r['got_cat']} (want {r['expected_cat']}) status={r['status']} | {r['text']}\n"
                  f"       got={r['got']}\n       want={r['want']}")
    if llm:
        print("LLM totals", json.dumps(llm.totals))


if __name__ == "__main__":
    main()
