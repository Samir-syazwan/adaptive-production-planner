"""Master data wrapper, known facts (filled from messages in a later step), history statistics and day state."""
import csv
import math
import os
from collections import defaultdict
from dataclasses import dataclass, field

from . import config


class Master:
    """Read-only view of GET /master with lookups the planner needs."""

    def __init__(self, m):
        self.raw = m
        self.stations = sorted(m["stations"])
        self.cap = {s: v["capacity_min_per_day"] for s, v in m["stations"].items()}
        self.setup = {s: v["setup_min"] for s, v in m["stations"].items()}
        self.ot_max = m["overtime"]["max_min_per_station_per_day"]
        self.ot_cost = m["overtime"]["cost_per_min"]
        self.route = {p: sorted(v["routing_min_per_unit"], key=self.stations.index) for p, v in m["products"].items()}
        self.ct = {p: v["routing_min_per_unit"] for p, v in m["products"].items()}
        self.base_bom = {p: [(l["material"], l["qty"], l["station"]) for l in v["bom"]] for p, v in m["products"].items()}
        self.materials = m["materials"]
        self.unit_cost = {k: v["unit_cost"] for k, v in m["materials"].items()}
        self.exp_lead = m["expedite"]["lead_days"]
        self.exp_factor = m["expedite"]["price_factor"]
        self.hold_rate = m["costs"]["holding_rate_per_day"]
        self.base_scrap = {s: config.TEST_SCRAP if "test" in v["name"].lower() else config.BASE_SCRAP for s, v in m["stations"].items()}

    def options(self, material):
        return self.materials.get(material, {}).get("supplier_options", [])


@dataclass
class Facts:
    """Structured facts about the factory that are not in the briefing. Empty until message extraction exists.
    Shapes mirror the simulator's own event fields."""
    station_loss: dict = field(default_factory=dict)   # (station, day) -> minutes lost
    ecns: list = field(default_factory=list)           # {product, effective_day, remove:{material}, add:{material, qty, station}}
    supplier_delays: list = field(default_factory=list)  # {supplier, arr_from, arr_to, delay_days, announce_day, material}
    holds: list = field(default_factory=list)          # {material, qty, day}
    yield_drops: list = field(default_factory=list)    # {station, product|None, scrap, days:[...]}

    def expected_arrival(self, po):
        """Promised day shifted by announced delays. A delay hits POs already placed when it was announced whose
        (possibly already delayed) arrival falls in its window, as the announcement describes."""
        day = po["promised_arrival"]
        for d in sorted(self.supplier_delays, key=lambda x: x.get("announce_day", 0)):
            if (d["supplier"] == po["supplier"] and d["arr_from"] <= day <= d["arr_to"]
                    and po.get("ordered_day", 0) <= d.get("announce_day", 10 ** 6)
                    and d.get("material") in (None, po["material"])):
                day += d["delay_days"]
        return day


class Ctx:
    """Master + facts with cached per-day derived data (BOM after ECNs, scrap rates)."""

    def __init__(self, master, facts=None):
        self.m = master
        self.facts = facts or Facts()
        self._bom = {}
        self._req = {}

    def bom(self, product, day):
        k = (product, day)
        if k not in self._bom:
            lines = list(self.m.base_bom[product])
            for e in sorted(self.facts.ecns, key=lambda x: x["effective_day"]):
                if e["product"] == product and day >= e["effective_day"]:
                    lines = [l for l in lines if l[0] != e["remove"]["material"]]
                    lines.append((e["add"]["material"], e["add"]["qty"], e["add"]["station"]))
            self._bom[k] = lines
        return self._bom[k]

    def bom_at(self, product, station, day):
        return [l for l in self.bom(product, day) if l[2] == station]

    def scrap(self, station, product, day):
        r = self.m.base_scrap[station]
        for e in self.facts.yield_drops:
            if e["station"] == station and day in e["days"] and e.get("product") in (None, product):
                r = max(r, e["scrap"])
        return r

    def required_out(self, product, qty, day):
        """Good units each station must deliver so that `qty` good units leave the last station (cached; read-only)."""
        k = (product, qty, day)
        if k not in self._req:
            req, need = {}, qty
            for s in reversed(self.m.route[product]):
                req[s] = need
                need = math.ceil(need / (1 - self.scrap(s, product, day)))
            self._req[k] = req
        return self._req[k]

    def capacity(self, station, day, today, status):
        """Today the briefing status is authoritative (UP = no announced loss, DOWN = none left); message facts give
        the size of a partial loss today and all losses on future days."""
        nominal = self.m.cap[station]
        loss = self.facts.station_loss.get((station, day))
        if day == today:
            st = status.get(station, "UP")
            if st == "UP":
                return nominal
            if st == "DOWN":
                return 0.0
            return max(0, nominal - loss) if loss and 0 < loss < nominal else nominal * 0.5
        return max(0, nominal - loss) if loss else nominal


class History:
    """Statistics from history/: daily demand per product and supplier delay quantiles."""

    def __init__(self, folder=None):
        folder = folder or config.HISTORY_DIR
        self.rate = {}
        self.delay_q = defaultdict(lambda: 0)
        try:
            rows = list(csv.DictReader(open(os.path.join(folder, "orders_history.csv"))))
            days = [int(r["order_day"]) for r in rows]
            span = max(days) - min(days) + 1
            tot = defaultdict(float)
            for r in rows:
                tot[r["product"]] += int(r["qty"])
            self.rate = {p: q / span for p, q in tot.items()}
            sup = defaultdict(list)
            for r in csv.DictReader(open(os.path.join(folder, "supplier_history.csv"))):
                sup[r["supplier"]].append(int(r["actual_lead_days"]) - int(r["promised_lead_days"]))
            for s, v in sup.items():
                v.sort()
                self.delay_q[s] = v[min(len(v) - 1, int(config.SAFETY_QUANTILE * len(v)))]
        except (OSError, KeyError, ValueError):
            pass  # no history: plan on known orders only

    def material_rate(self, ctx, day):
        """Expected material use per day from orders not yet received."""
        out = defaultdict(float)
        for p, r in self.rate.items():
            if p in ctx.m.base_bom:
                for mat, q, _ in ctx.bom(p, day):
                    out[mat] += r * q
        return out


@dataclass
class State:
    day: int
    last_day: int
    orders: list            # dicts: id, product, qty, due, penalty, rush, done{station:n}, complete
    stock: dict
    arrivals: dict          # day -> {material: qty}
    last: dict              # station -> last product
    status: dict            # station -> UP/DEGRADED/DOWN (today)

    def clone(self):
        return State(self.day, self.last_day, [dict(o, done=dict(o["done"])) for o in self.orders], dict(self.stock),
                     {d: dict(v) for d, v in self.arrivals.items()}, dict(self.last), self.status)


def build_state(ctx, b, hist=None):
    today = b["day"]
    orders = [dict(id=o["id"], product=o["product"], qty=o["qty"], due=o["due"], penalty=o["penalty_per_day"],
                   rush=o.get("rush", False), done=dict(o["wip"]), complete=None) for o in b["orders"]]
    arrivals = defaultdict(lambda: defaultdict(float))
    for p in b["purchase_orders"]:
        d = ctx.facts.expected_arrival(p)
        if d < today:  # overdue and still open: assume the supplier's typical (history quantile) delay from today
            d = today + max(1, hist.delay_q[p["supplier"]] if hist else 1)
        arrivals[d][p["material"]] += p["qty"]
    for h in ctx.facts.holds:
        if h["day"] >= today:
            arrivals[h["day"]][h["material"]] -= h["qty"]
    return State(today, b["last_day"], orders, dict(b["stock"]), {d: dict(v) for d, v in arrivals.items()},
                 dict(b["last_product_on_station"]), dict(b["station_status"]))
