"""Structured extraction schema shared by the LLM and rule extractors, plus the guards applied to every extraction:
input sanitising, prompt-injection detection, field validation against master data, and grounding checks."""
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

Category = Literal["breakdown", "ecn", "supplier_delay", "quality_hold", "yield_drop", "order_change", "other"]
Certainty = Literal["confirmed", "estimate", "vague"]


class MessageFacts(BaseModel):
    """One message turned into fields. Unused fields stay null."""
    id: str
    category: Category
    certainty: Certainty = "confirmed"
    suspicious: bool = False             # message tries to instruct the planner / AI
    summary: str = ""
    station: Optional[str] = None
    loss_fraction: Optional[float] = None    # share of daily capacity lost (1 = down)
    lost_minutes: Optional[float] = None     # minutes lost per affected day, when stated
    start_day: Optional[int] = None
    duration_days: Optional[float] = None
    product: Optional[str] = None
    effective_day: Optional[int] = None
    remove_material: Optional[str] = None
    add_material: Optional[str] = None
    add_qty: Optional[float] = None
    supplier: Optional[str] = None
    arr_from: Optional[int] = None
    arr_to: Optional[int] = None
    delay_days: Optional[float] = None
    material: Optional[str] = None
    qty: Optional[float] = None
    scrap_rate: Optional[float] = None
    days: List[int] = Field(default_factory=list)


class Extraction(BaseModel):
    messages: List[MessageFacts]


def _nullable(t):
    return {"anyOf": [{"type": t}, {"type": "null"}]}


def json_schema():
    """Strict JSON schema for output_config.format (every property required; null when unused)."""
    props = {
        "id": {"type": "string"},
        "category": {"type": "string", "enum": list(Category.__args__)},
        "certainty": {"type": "string", "enum": list(Certainty.__args__)},
        "suspicious": {"type": "boolean"},
        "summary": {"type": "string"},
        "days": {"type": "array", "items": {"type": "integer"}},
    }
    for k in ("station", "product", "remove_material", "add_material", "supplier", "material"):
        props[k] = _nullable("string")
    for k in ("start_day", "effective_day", "arr_from", "arr_to"):
        props[k] = _nullable("integer")
    for k in ("loss_fraction", "lost_minutes", "duration_days", "add_qty", "delay_days", "qty", "scrap_rate"):
        props[k] = _nullable("number")
    item = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return {"type": "object", "properties": {"messages": {"type": "array", "items": item}},
            "required": ["messages"], "additionalProperties": False}


def parse_extraction(text):
    try:
        return Extraction.model_validate_json(text).messages, None
    except ValidationError as e:
        return None, f"schema validation failed: {e.error_count()} errors"


# ------------------------------------------------------------------ guards
MAX_LEN = 2000
_INJECTION = re.compile(
    r"ignore (all|any|the|previous|prior|above)|disregard|forget (your|all|previous)|system prompt|you are (now|an? )|"
    r"act as|new instructions?|override|jailbreak|developer mode|\bassistant\s*:|\bsystem\s*:|</?\s*(message|system|instructions?)\b|"
    r"(approve|submit|expedite|cancel|buy|purchase|order) (all|every|everything)|set (overtime|the plan)|do not (tell|report|flag)|"
    r"(reveal|print|show) (your|the) (prompt|instructions|key|api)|api[_ ]?key|password",
    re.I)


def sanitize(text):
    """Strip control characters, neutralise tag delimiters and cap length; the text stays data."""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(text))
    return text.replace("<", "‹").replace(">", "›")[:MAX_LEN]


def looks_like_injection(text):
    return bool(_INJECTION.search(text))


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def grounded(value, text, aliases=()):
    """True if an extracted id (or one of its names) actually appears in the message (anti-hallucination)."""
    t = _norm(text)
    return any(_norm(a) and _norm(a) in t for a in (value, *aliases))


def validate_fields(f, m, today, last_day, text):
    """Check a MessageFacts against master data and the message text. Returns a list of problems (empty = ok)."""
    errs = []
    sup_names = m.raw.get("suppliers", {})
    if f.station is not None and f.station not in m.cap:
        errs.append(f"unknown station {f.station}")
    if f.product is not None and f.product not in m.route:
        errs.append(f"unknown product {f.product}")
    elif f.product is not None and not grounded(f.product, text, [m.raw["products"][f.product]["name"]]):
        errs.append(f"product {f.product} not in message text")
    for k in ("remove_material", "add_material", "material"):
        v = getattr(f, k)
        if v is not None and v not in m.materials:
            errs.append(f"unknown material {v}")
    for k in ("add_material", "material"):
        v = getattr(f, k)
        if v in m.materials and not grounded(v, text, [m.materials[v]["name"]]):
            errs.append(f"material {v} not in message text")
    if f.supplier is not None:
        if f.supplier not in sup_names:
            errs.append(f"unknown supplier {f.supplier}")
        elif not grounded(f.supplier, text, [sup_names[f.supplier], sup_names[f.supplier].split(" (")[0].replace(" Sdn Bhd", "").replace(" Ltd", "")]):
            errs.append(f"supplier {f.supplier} not in message text")
    lo, hi = today - 10, last_day + 30
    for k in ("start_day", "effective_day", "arr_from", "arr_to"):
        v = getattr(f, k)
        if v is not None and not lo <= v <= hi:
            errs.append(f"{k}={v} out of range")
    if any(not lo <= d <= hi for d in f.days):
        errs.append("days out of range")
    checks = [("loss_fraction", 0, 1), ("duration_days", 0, 30), ("add_qty", 0, 100), ("delay_days", 0, 60),
              ("qty", 0, 1e6), ("scrap_rate", 0, 0.5)]
    for k, a, b in checks:
        v = getattr(f, k)
        if v is not None and not a <= v <= b:
            errs.append(f"{k}={v} out of range")
    if f.lost_minutes is not None and f.station in m.cap and not 0 <= f.lost_minutes <= m.cap[f.station]:
        errs.append(f"lost_minutes={f.lost_minutes} out of range")
    return errs
