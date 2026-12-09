"""Deterministic fallback extractor (used when the LLM is unavailable, times out, or returns invalid output).
Keyword + regex rules over the master data vocabulary; less flexible than the LLM, never hallucinates an id."""
import re

from .extract_schema import MessageFacts, looks_like_injection

_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            "a": 1, "an": 1, "half a": 0.5, "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5}
_NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted(_WORDNUM, key=len, reverse=True)) + r")"
_STOP = {"and", "the", "of", "final"}
# Generic shop-floor words that point at a station type (matched against station names from /master).
_ALIASES = {"oven": "reflow", "printer": "print", "stencil": "print", "pick": "place", "placement": "place",
            "tester": "test", "testing": "test", "ict": "test", "fct": "test", "packing": "pack", "insert": "insertion"}

CATS = [
    ("quality_hold", r"quarantin|quality hold|on hold|failed (incoming )?inspection|reject(ed)? lot|\bQA\b|tahan"),
    ("ecn", r"\bECN\b|engineering change|replace .* with|switch(es|ed)? to|now needs|bom change|per unit \(was"),
    ("yield_drop", r"yield|scrap|reject rate|first.pass"),
    ("supplier_delay", r"delay|late|slip|pushed|congestion|vessel|customs|shipment|lewat|tertangguh"),
    ("breakdown", r"down\b|broke|breakdown|fault|failed|offline|stopped|not working|weak|jam|stuck|trip|worn|capacity|downtime|"
                  r"lost \d+(\.\d+)? ?(min|minutes|hours?|hrs?)|\bS\d\b[^.]{0,20}\b(at|to) \d+ ?%|repair|rosak|maintenance"),
    ("order_change", r"\border\b|reduce|increase|cancel|\bpcs\b.*due|rush|urgent|customer"),
]


def num(s):
    s = s.lower()
    return float(_WORDNUM[s]) if s in _WORDNUM else float(s)


def _ids(text, ids):
    """Ids from `ids` mentioned in text, longest first so IC-WIFI2 wins over IC-WIFI."""
    found, t = [], text.upper()
    for i in sorted(ids, key=len, reverse=True):
        for mt in re.finditer(r"(?<![A-Z0-9-])" + re.escape(i.upper()) + r"(?![A-Z0-9])", t):
            if not any(a <= mt.start() < b for _, a, b in found):
                found.append((i, mt.start(), mt.end()))
    return [i for i, _, _ in sorted(found, key=lambda x: x[1])]


def _station(text, m):
    ids = _ids(text, m.cap)
    if ids:
        return ids[0]
    words = set(re.findall(r"[a-z]+", text.lower()))
    words |= {_ALIASES[w] for w in words if w in _ALIASES}
    best, score = None, 0
    for s, v in m.raw["stations"].items():
        toks = {w for w in re.findall(r"[a-z]+", v["name"].lower()) if w not in _STOP and len(w) > 2}
        sc = len(toks & words)
        if sc > score:
            best, score = s, sc
    return best


def _supplier(text, m):
    t = re.sub(r"[^a-z]", "", text.lower())
    for sid, name in m.raw.get("suppliers", {}).items():
        short = re.sub(r"[^a-z]", "", name.split("(")[0].lower().replace("sdn bhd", "").replace("ltd", ""))
        if re.sub(r"[^a-z]", "", sid.lower()) in t or (short and short in t):
            return sid
    return None


def _day_range(text):
    m = re.search(r"day\s*(\d+)\s*(?:\([^)]*\)\s*)?(?:-|–|to|until|till|sampai|hingga)\s*(?:day\s*)?(\d+)", text, re.I)
    return (int(m.group(1)), int(m.group(2))) if m else None


def _days_mentioned(text):
    return [int(d) for d in re.findall(r"\bday\s*(\d+)", text, re.I)]


def _duration(text):
    m = re.search(_NUM + r"\s*(?:working\s*)?(day|days|hari|hour|hours|hrs?|jam|week|weeks|minggu)\b", text, re.I)
    if not m:
        if re.search(r"back tomorrow|tomorrow|esok", text, re.I):
            return 1.0
        return None
    v, unit = num(m.group(1)), m.group(2).lower()
    if unit.startswith(("hour", "hr", "jam")):
        return 1.0  # an outage counted in hours stays within the day; minutes are taken separately
    if unit.startswith(("week", "minggu")):
        return v * 5
    return v


ORDER_SIGNAL = r"\bO\d{3,}\b|need \d+ ?(pcs|units)|must ship|\bpcs\b[^.]*\bby day|new order|purchase order from|\bPO from\b"
DELAY_SIGNAL = r"\+\s*\d+\s*(working\s*)?days?|delay|slip|pushed|late"


def classify(text, sender, m):
    if re.search(ORDER_SIGNAL, text, re.I) or re.search(r"sales|customer", sender or "", re.I):
        return "order_change"
    if _supplier(text, m) and re.search(DELAY_SIGNAL, text, re.I):
        return "supplier_delay"
    return next((c for c, pat in CATS if re.search(pat, text, re.I)), "other")


def extract_one(msg, m, today, last_day):
    text = msg["text"]
    low = text.lower()
    cat = classify(text, msg.get("from_"), m)
    f = dict(id=msg["id"], category=cat, summary=text[:160], suspicious=looks_like_injection(text),
             certainty="estimate" if re.search(r"about|around|approx|~|maybe|think|expect|roughly|kira|lebih kurang|mungkin|will update", low) else "confirmed")
    if re.search(r"will update|not sure|unknown|tbc|tak pasti|no idea", low):
        f["certainty"] = "vague"
    mats = _ids(text, m.materials)
    prods = _ids(text, m.route)
    rng = _day_range(text)
    days = _days_mentioned(text)
    if cat == "breakdown":
        f["station"] = _station(text, m)
        hm = re.search(_NUM + r"\s*(hours?|hrs?|jam)\b", text, re.I)
        mm = re.search(r"(\d+)\s*(minutes|mins?|minit)\b", text, re.I)
        yesterday = re.search(r"yesterday|semalam|kelmarin", low)
        f["start_day"] = today - 1 if yesterday else (days[0] if days else today)
        if hm or mm:
            f["lost_minutes"] = num(hm.group(1)) * 60 if hm else float(mm.group(1))
            f["duration_days"] = 1.0
        else:
            pct = re.search(r"(\d+)\s*%", text)
            f["loss_fraction"] = 0.5 if re.search(r"half|separuh|50 ?%", low) else (1 - int(pct.group(1)) / 100 if pct and "capacity" in low else 1.0)
            f["duration_days"] = _duration(text)
            if rng:
                f["start_day"], f["duration_days"] = rng[0], rng[1] - rng[0] + 1
        if re.search(r"already fixed|fixed this morning|back (up|running)|resolved|dah ok|sudah baik", low):
            f["duration_days"] = max(0.0, (today - f["start_day"]))
            f["certainty"] = "confirmed"
    elif cat == "ecn":
        f["product"] = prods[0] if prods else None
        if re.search(r"unchanged|no change|cancel+ed|withdrawn|typo|disregard|ignore", low):
            f["certainty"] = "vague"  # self-negating ECN: leave fields empty so it goes to human review
            return MessageFacts(**f)
        eff = re.search(r"(?:effective|from|mula|starting)[^0-9]{0,30}day\s*(\d+)", text, re.I)
        f["effective_day"] = int(eff.group(1)) if eff else (days[0] if days else today)
        rep = re.search(r"replace\s+([A-Z0-9-]+)\s+with\s+([A-Z0-9-]+)", text, re.I)
        inst = re.search(r"([A-Z0-9]+-[A-Z0-9]+)\s+instead of\s+([A-Z0-9]+-[A-Z0-9]+)", text, re.I)  # "use NEW instead of OLD"
        if inst and not rep:
            f["remove_material"], f["add_material"], f["add_qty"] = inst.group(2).upper(), inst.group(1).upper(), 1.0
            return MessageFacts(**f)
        qty = re.search(r"(\d+(?:\.\d+)?)\s*x\s*([A-Z0-9-]+)", text, re.I)
        if rep:
            f["remove_material"], f["add_material"], f["add_qty"] = rep.group(1).upper(), rep.group(2).upper(), 1.0
        elif qty and qty.group(2).upper() in m.materials:
            f["remove_material"] = f["add_material"] = qty.group(2).upper()
            f["add_qty"] = float(qty.group(1))
        elif mats:
            f["add_material"], f["add_qty"] = mats[-1], 1.0
            if len(mats) > 1:
                f["remove_material"] = mats[0]
    elif cat == "supplier_delay":
        f["supplier"] = _supplier(text, m)
        dm = re.search(_NUM + r"\s*(?:more\s*|extra\s*|additional\s*)?(?:working\s*)?(days?|hari|weeks?|minggu)", text, re.I)
        plus = re.search(r"\+\s*(\d+)\s*(?:working\s*)?days?", text, re.I)
        d = float(plus.group(1)) if plus else (num(dm.group(1)) * (5 if dm.group(2).lower().startswith(("week", "minggu")) else 1) if dm else None)
        paren = re.search(r"\((\d+)\s*(?:working\s*)?days?\)", text, re.I)
        f["delay_days"] = float(paren.group(1)) if paren else d
        if rng:
            f["arr_from"], f["arr_to"] = rng
        elif days:
            f["arr_from"], f["arr_to"] = days[0], (last_day if re.search(r"from day|onwards|everything arriving from|mulai", low) else days[0])
        else:
            f["arr_from"], f["arr_to"] = today, last_day
        f["material"] = mats[0] if mats else None
    elif cat == "quality_hold":
        f["material"] = mats[0] if mats else None
        q = re.search(r"(\d+)\s*(pcs|units?|pieces|nos|unit)", text, re.I)
        f["qty"] = float(q.group(1)) if q else None
        f["start_day"] = days[0] if days else today
    elif cat == "yield_drop":
        f["station"] = _station(text, m)
        f["product"] = prods[0] if prods else None
        pct = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        if pct:
            v = float(pct.group(1)) / 100
            f["scrap_rate"] = round(1 - v, 4) if re.search(r"yield", low) and v > 0.5 else v
        if rng:
            f["days"] = list(range(rng[0], rng[1] + 1))
        else:
            d = _duration(text) or 1
            f["days"] = list(range(today, today + int(round(d))))
    return MessageFacts(**f)


def extract(messages, m, today, last_day):
    return [extract_one(x, m, today, last_day) for x in messages]
