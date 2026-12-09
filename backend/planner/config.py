"""Runtime settings (environment variables only; no secrets or simulator data hardcoded here).
Variables may also come from factory-sim/.env (keep it out of version control); real environment variables win."""
import os

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"), override=False)
except ImportError:  # python-dotenv not installed: environment variables only
    pass

SIM_URL = os.getenv("SIM_URL", "http://127.0.0.1:8090")
HTTP_TIMEOUT = float(os.getenv("SIM_TIMEOUT", "15"))
HTTP_RETRIES = int(os.getenv("SIM_RETRIES", "3"))
HISTORY_DIR = os.getenv("HISTORY_DIR", os.path.join(os.path.dirname(__file__), "..", "history"))
OUTPUT_DIR = os.getenv("PLANNER_OUTPUT", os.path.join(os.path.dirname(__file__), "..", "output"))

# Scrap assumptions stated in docs/ASSIGNMENT.md section 3 ("about 0.5%, 1% at test").
BASE_SCRAP = 0.005
TEST_SCRAP = 0.01
MAX_START_FACTOR = 1.15          # ASSIGNMENT.md: max 115% of order qty at the first station

# Planning policy knobs (tunable, not simulator data).
REVIEW_DAYS = 1                  # we replan daily
SAFETY_QUANTILE = 0.8            # supplier delay quantile used as safety days
FORECAST_STOP_BEFORE_END = 3     # stop counting forecast demand this many days before the scenario ends
EXPEDITE_COVER_DAYS = 3          # an expedite covers shortages for at most this many days
OT_STEP = 60                     # overtime search step in minutes
EXPEDITE_BUDGET_S = float(os.getenv("EXPEDITE_BUDGET_S", "1.0"))  # time budget (from replan start) for the expedite search

# AI message extraction and explanations (OpenAI). Credentials: OPENAI_API_KEY in the environment or .env.
LLM_ENABLED = os.getenv("LLM_ENABLED", "1") == "1"
LLM_MODEL = os.getenv("LLM_MODEL", "")                                  # required, e.g. the model your account uses
OPENAI_REASONING_EFFORT = os.getenv("OPENAI_REASONING_EFFORT", "")       # e.g. "low", only for reasoning models
OPENAI_CACHED_FACTOR = float(os.getenv("OPENAI_CACHED_FACTOR", "1.0"))  # price share of cached input; 1.0 = no discount assumed
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "16000"))
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "60"))
LLM_RETRIES = int(os.getenv("LLM_RETRIES", "2"))
LLM_BREAKER_FAILS = 3            # consecutive failures before the LLM is skipped ...
LLM_BREAKER_SECONDS = 300        # ... for this long (rule extractor takes over)


def price(model):
    """(input, output) USD per million tokens for the configured LLM_MODEL, from LLM_PRICE_IN / LLM_PRICE_OUT."""
    if model == LLM_MODEL and os.getenv("LLM_PRICE_IN") and os.getenv("LLM_PRICE_OUT"):
        return float(os.getenv("LLM_PRICE_IN")), float(os.getenv("LLM_PRICE_OUT"))
    return 0.0, 0.0


AUTO_APPLY_SUSPICIOUS = os.getenv("AUTO_APPLY_SUSPICIOUS", "0") == "1"
DEFAULT_OUTAGE_DAYS = 1.0        # breakdown with no usable duration: assume this, plus the risk buffer, and flag it
RISK_BUFFER_SHARE = 0.5          # estimates get one extra day at this share of the daily loss

# Human-approval thresholds (flag, do not block).
APPROVE_EXPEDITE_RM = float(os.getenv("APPROVE_EXPEDITE_RM", "1000"))
APPROVE_OVERTIME_RM = float(os.getenv("APPROVE_OVERTIME_RM", "720"))
APPROVE_PURCHASE_RM = float(os.getenv("APPROVE_PURCHASE_RM", "20000"))
