"""Message pipeline: new inbox messages -> extraction (LLM, rules fallback) -> validation -> deterministic conversion
into planner Facts, with uncertainty buffers, a change log, and approval holds for suspicious messages."""
import math
import time

from . import config
from .extract_rules import extract as rules_extract
from .extract_schema import MessageFacts, looks_like_injection, validate_fields
from .model import Facts


# Fields whose disagreement between the AI and the rules is worth a human look (they change the plan directly).
KEY_FIELDS = {"breakdown": ("station", "start_day"), "ecn": ("product", "remove_material", "add_material", "add_qty"),
              "supplier_delay": ("supplier", "delay_days"), "quality_hold": ("material", "qty"), "yield_drop": ("station",)}


def breakdown_losses(f, cap, last_day, msg_day=None):
    """Day -> minutes lost. Estimates get one extra day at RISK_BUFFER_SHARE of the daily loss, unless the outage
    already ended before the message (a report about the past has no uncertain future)."""
    daily = f.lost_minutes if f.lost_minutes is not None else (f.loss_fraction if f.loss_fraction is not None else 1.0) * cap
    dur = f.duration_days
    vague = dur is None
    if vague:
        dur = config.DEFAULT_OUTAGE_DAYS
    full, frac = int(math.floor(dur + 1e-9)), dur - math.floor(dur + 1e-9)
    out, d = {}, f.start_day
    for _ in range(full):
        out[d] = daily
        d += 1
    if frac > 1e-6:
        out[d] = daily * frac
        d += 1
    if f.certainty != "confirmed" and dur > 0 and (msg_day is None or d > msg_day):
        out[d] = out.get(d, 0) + daily * config.RISK_BUFFER_SHARE
    return {k: min(cap, round(v)) for k, v in out.items() if k <= last_day}, vague


def _ecn_station(m, f):
    for p_mat, _, st in m.base_bom.get(f.product, []):
        if p_mat == f.remove_material:
            return st
    return None


def _guess_removed(m, f):
    """ECN that names only the new part: replace the BOM line of the same family (prefix before the first '-')."""
    fam = f.add_material.split("-")[0]
    cands = [mat for mat, _, _ in m.base_bom.get(f.product, []) if mat.split("-")[0] == fam and mat != f.add_material]
    return cands[0] if len(cands) == 1 else None


class FactStore:
    def __init__(self, master, llm=None):
        self.m = master
        self.llm = llm
        self.facts = Facts()
        self.records = {}        # msg id -> record
        self.pending = {}        # msg id -> (kind, payload) awaiting human approval
        self.llm_meta = []
        self.deferred = []       # messages waiting for a background LLM pass

    # ------------------------------------------------------------ public
    def process(self, briefing, defer_llm=False):
        """Extract and apply facts from new inbox messages. With defer_llm, rule facts are applied now and the new
        messages are left in self.deferred for a background LLM pass (see refine), so replanning never waits."""
        today, last = briefing["day"], briefing["last_day"]
        new = [x for x in briefing.get("inbox", []) if x["id"] not in self.records]
        self.deferred = []
        if not new:
            return []
        t0 = time.perf_counter()
        llm_out, meta = ({}, None)
        if self.llm is not None and defer_llm and self.llm.available():
            self.deferred = [dict(x, day=x.get("day", today)) for x in new]
        elif self.llm is not None:
            llm_out, meta = self.llm.extract(new, today, last)
            self.llm_meta.append(meta)
        rules = {f.id: f for f in rules_extract(new, self.m, today, last)}
        changes = [self._handle(x, llm_out.get(x["id"]), rules[x["id"]], today, last) for x in new]
        for c in changes:
            c["provisional"] = bool(self.deferred)
        self._rebuild()
        ms = round((time.perf_counter() - t0) * 1000, 1)
        for c in changes:
            c["extract_ms"] = ms
        return changes

    def refine(self, llm_out, today, last):
        """Apply a background LLM result. Returns the records whose applied fact changed (those need a replan)."""
        changed = []
        for mid, llm_f in llm_out.items():
            rec = self.records.get(mid)
            if rec is None:
                continue
            msg = dict(id=mid, day=rec["day"], from_=rec["sender"], channel=rec["channel"], text=rec["text"])
            rule_f = MessageFacts(**rec["rule_extraction"])
            before = (rec.get("status"), rec.get("fact"))
            new = self._handle(msg, llm_f, rule_f, today, last)
            new["provisional"] = False
            if (new.get("status"), new.get("fact")) != before:
                new["flags"].append("Updated after AI review (was rule-based)")
                changed.append(new)
        self._rebuild()
        return changed

    def approve(self, msg_id):
        """Human approval of a held fact (used by the dashboard)."""
        if msg_id in self.pending:
            self.pending.pop(msg_id)
            self.records[msg_id]["status"] = "approved"
            self._rebuild()
            return True
        return False

    def reject(self, msg_id):
        if self.pending.pop(msg_id, None):
            self.records[msg_id]["status"] = "rejected"
            self._rebuild()
            return True
        return False

    def _rebuild(self):
        """Facts are always derived from the records, in arrival order, so a refined or approved message
        replaces its earlier effect instead of adding to it."""
        self.facts = Facts()
        for rec in self.records.values():
            if rec.get("status") in ("applied", "approved"):
                self._apply(rec["kind"], rec["fact"])

    # ------------------------------------------------------------ internals
    def _handle(self, msg, llm_f, rule_f, today, last):
        text = msg["text"]
        day = msg.get("day", today)
        rec = dict(id=msg["id"], day=day, sender=msg.get("from_"), channel=msg.get("channel"), text=text, flags=[], errors=[],
                   rule_extraction=rule_f.model_dump())
        self.pending.pop(msg["id"], None)
        f, source = (llm_f, "llm") if llm_f is not None else (rule_f, "rules")
        if f.category != rule_f.category and llm_f is not None:
            rec["flags"].append(f"LLM says {llm_f.category}, rules say {rule_f.category}")
        errs = validate_fields(f, self.m, today, last, text)
        if errs and llm_f is not None:  # invalid / ungrounded LLM output -> try the rule result
            rec["errors"] += [f"llm: {e}" for e in errs]
            if not validate_fields(rule_f, self.m, today, last, text):
                f, source, errs = rule_f, "rules", []
        if source == "llm" and rule_f.category == f.category and not validate_fields(rule_f, self.m, today, last, text):
            norm = lambda k, v: (1.0 if v is None else v) if k == "add_qty" else v  # unstated quantity = 1 per unit
            diff = [(k, getattr(f, k), getattr(rule_f, k)) for k in KEY_FIELDS.get(f.category, ())
                    if getattr(rule_f, k) is not None and norm(k, getattr(f, k)) != norm(k, getattr(rule_f, k))]
            if diff:  # two independent readings disagree on a field that drives the plan
                rec["flags"].append("Needs human review: AI and rules disagree on " +
                                    ", ".join(f"{k} (AI {a}, rules {b})" for k, a, b in diff))
        suspicious = f.suspicious or looks_like_injection(text)
        rec.update(source=source, category=f.category, certainty=f.certainty, summary=f.summary, extraction=f.model_dump(), suspicious=suspicious)
        if errs:
            rec["errors"] += errs
            rec.update(status="unusable", effect="Could not extract valid facts; planner unchanged.")
            rec["flags"].append("Needs human review: extraction failed validation")
            self.records[msg["id"]] = rec
            return rec
        kind, payload, effect, notes = self._to_fact(f, day, last)
        rec["flags"] += notes
        rec.update(kind=kind, fact=payload, effect=effect)
        if kind is None:
            rec["status"] = "info"
        elif suspicious and not config.AUTO_APPLY_SUSPICIOUS:
            self.pending[msg["id"]] = (kind, payload)
            rec["status"] = "held"
            rec["flags"].append("Possible prompt injection: fact held for human approval")
        else:
            rec["status"] = "applied"
        self.records[msg["id"]] = rec
        return rec

    def _to_fact(self, f, day, last):
        m, notes = self.m, []
        c = f.category
        if c == "breakdown" and f.station and f.start_day is not None:
            losses, vague = breakdown_losses(f, m.cap[f.station], last, day)
            if vague:
                notes.append(f"Repair time unknown for {f.station}: assumed {config.DEFAULT_OUTAGE_DAYS:g} day + buffer, confirm with maintenance")
            eff = f"{f.station} capacity loss (min/day): {losses or 'none from today'}"
            return "breakdown", dict(station=f.station, losses=losses, msg_day=day), eff, notes
        if c == "ecn" and f.product and f.add_material:
            rem = f.remove_material or _guess_removed(m, f)
            if rem is None:
                return None, None, "ECN: replaced part unclear; not applied", ["Needs human review: ECN without a clear replaced part"]
            st = _ecn_station(m, f.model_copy(update={"remove_material": rem})) or next((s for _, _, s in m.base_bom[f.product]), None)
            e = dict(product=f.product, effective_day=f.effective_day or day, remove={"material": rem},
                     add={"material": f.add_material, "qty": f.add_qty or 1.0, "station": st})
            return "ecn", e, f"{f.product}: {rem} -> {f.add_qty or 1:g} x {f.add_material} from day {e['effective_day']}", notes
        if c == "supplier_delay" and f.supplier and f.delay_days:
            e = dict(supplier=f.supplier, arr_from=f.arr_from if f.arr_from is not None else day,
                     arr_to=f.arr_to if f.arr_to is not None else last, delay_days=int(math.ceil(f.delay_days)), announce_day=day,
                     material=f.material)
            return "supplier_delay", e, f"{f.supplier} arrivals day {e['arr_from']}-{e['arr_to']} +{e['delay_days']} days", notes
        if c == "quality_hold" and f.material and f.qty:
            e = dict(material=f.material, qty=f.qty, day=f.start_day or day)
            return "quality_hold", e, f"{f.qty:g} {f.material} removed from stock on day {e['day']}", notes
        if c == "yield_drop" and f.station and f.scrap_rate is not None and f.days:
            e = dict(station=f.station, product=f.product, scrap=f.scrap_rate, days=list(f.days))
            return "yield_drop", e, f"{f.station} scrap {f.scrap_rate:.0%} for {f.product or 'all products'} days {f.days}", notes
        if c in ("order_change", "other"):
            return None, None, "Information only (order book is updated automatically).", notes
        return None, None, f"{c}: missing details; not applied", ["Needs human review: incomplete message details"]

    def _apply(self, kind, e):
        F = self.facts
        if kind == "breakdown":  # newer information replaces this station's losses from the message day on
            s = e["station"]
            for k in [k for k in F.station_loss if k[0] == s and k[1] >= e["msg_day"]]:
                del F.station_loss[k]
            for d, v in e["losses"].items():
                F.station_loss[(s, d)] = v
        elif kind == "ecn":
            F.ecns = [x for x in F.ecns if not (x["product"] == e["product"] and x["remove"]["material"] == e["remove"]["material"])] + [e]
        elif kind == "supplier_delay":
            F.supplier_delays.append(e)
        elif kind == "quality_hold":
            F.holds.append(e)
        elif kind == "yield_drop":
            F.yield_drops.append(e)
