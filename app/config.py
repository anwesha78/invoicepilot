"""Central configuration. Secrets come from .env only and are never logged."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA = ROOT / "data"
MASTER_DIR = DATA / "master"
DEMO_DIR = DATA / "demo"
EVAL_DIR = DATA / "eval"
RUNTIME = Path(os.getenv("RUNTIME_DIR", DATA / "runtime"))
RUNTIME.mkdir(parents=True, exist_ok=True)
UPLOADS = RUNTIME / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
CACHE_DIR = Path(os.getenv("CACHE_DIR", ROOT / ".cache"))
CACHE_DIR.mkdir(parents=True, exist_ok=True)
RESULTS = ROOT / "results"

DEMO_DB = RUNTIME / "demo.db"

# --- LLM / readers -----------------------------------------------------------
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
TEXT_LLM = os.getenv("TEXT_LLM", "groq:openai/gpt-oss-120b")       # set after benchmark
VISION_LLM = os.getenv("VISION_LLM", "gemini:gemini-3.5-flash")    # set after benchmark
OCR_ENGINE = os.getenv("OCR_ENGINE", "doctr")                   # set after benchmark
# Upscale low-resolution scans (< 180 dpi on the page's short side) to ~300 dpi before OCR only (the vision reader still gets the original).
# Experiment from the test-v1 error analysis (150 dpi scans misread); kept only if dev improves with no new false approval.
OCR_UPSCALE = os.getenv("OCR_UPSCALE", "0") == "1"
PROMPT_VERSION = "v4"
LLM_CACHE = os.getenv("LLM_CACHE", "1") == "1"
# public Space: cap live uploads (size, per visitor per hour, per day); off locally. See app/limits.py.
PUBLIC_MODE = os.getenv("PUBLIC_MODE", "0") == "1"
# Replay: prefer any cached answer in the fallback chain before calling a model live (used for the recorded demo fixtures)
LLM_CACHE_FIRST = os.getenv("LLM_CACHE_FIRST", "0") == "1"
# Record: copy every cache entry that a run uses into this folder (builds data/demo/fixtures)
LLM_RECORD_DIR = os.getenv("LLM_RECORD_DIR", "")

# --- email ---------------------------------------------------------------------
GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
BREVO_API_KEY = os.getenv("BREVO_API_KEY", "")
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
RESEND_FROM = os.getenv("RESEND_FROM", "InvoicePilot <onboarding@resend.dev>")
# auto | brevo | resend | smtp | log.  auto = first configured of brevo -> resend -> smtp, else log (outbox only)
EMAIL_MODE = os.getenv("EMAIL_MODE", "auto").strip().lower()
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000")

# --- business rules --------------------------------------------------------------
# Per-line price tolerance: the LOWER of pct and abs (conservative, asymmetric risk).
TOLERANCE = {
    "INR": {"pct": 0.02, "abs": 500.0},
    "EUR": {"pct": 0.02, "abs": 10.0},
    "USD": {"pct": 0.02, "abs": 10.0},
    "GBP": {"pct": 0.02, "abs": 10.0},
}
DEFAULT_TOLERANCE = {"pct": 0.02, "abs": 10.0}

DUP_CERTAIN = 0.90       # combined duplicate score >= -> REJECT
DUP_MEDIUM = 0.50        # >= -> HOLD with side-by-side diff
PHASH_MAX_DIST = 10      # hamming distance (64-bit pHash) for "same page"
NEAR_AMOUNT_PCT = 0.01
NEAR_DATE_DAYS = 30
NEAR_LINE_SIM = 85
VENDOR_MATCH_MIN = 85    # RapidFuzz token_set_ratio
HOLDER_MATCH_MIN = 85
LOOKALIKE_MAX_DIST = 2
ZSCORE_MAX = 3.0
RECENT_BANK_CHANGE_DAYS = 30
PO_FINDER_MIN_SCORE = 0.85
PO_FINDER_MIN_GAP = 0.15
VENDOR_REMINDER_DAYS = 3
FRAUD_ESCALATE_HOURS = 24

PRESSURE_PHRASES = [
    "urgent", "immediately", "asap", "bank details changed", "bank details have changed",
    "new bank account", "updated bank details", "change of bank", "do not delay",
    "final notice", "pay today", "account has been changed", "kindly update",
]

GL = {"expense_goods": "5100 Materials & Supplies", "expense_services": "5200 Services",
      "input_gst": "1410 GST Input Credit", "input_vat": "1420 VAT Receivable",
      "ap": "2100 Accounts Payable"}
