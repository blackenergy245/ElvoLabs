"""Central configuration for ElvoLabs, CarbonOS, and ScholarOS."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Also load legacy ScholarOS/.env when present (without overwriting explicit env vars)
_scholar_env_candidates = [
    BASE_DIR / "ScholarOS" / "Agents" / ".env",
    BASE_DIR.parent / "ScholarOS" / "Agents" / ".env",
    BASE_DIR.parent.parent / "ScholarOS" / "Agents" / ".env",
]
for _cand in _scholar_env_candidates:
    if _cand.exists():
        load_dotenv(_cand, override=False)

# Persistent data directories (mount Railway volume at DATA_DIR)
DATA_DIR = Path(os.getenv("DATA_DIR") or os.getenv("CARBON_DATA_DIR") or str(BASE_DIR / "data")).resolve()
ELVOLABS_DB_PATH = DATA_DIR / "elvolabs.sqlite3"
CARBON_DB_PATH = DATA_DIR / "carbon.sqlite3"
CARBON_UPLOAD_DIR = DATA_DIR / "uploads"
CARBON_VECTOR_DIR = DATA_DIR / "vectors"
SCHOLAR_DATA_DIR = DATA_DIR / "scholaros"
SCHOLAR_UPLOAD_DIR = SCHOLAR_DATA_DIR / "uploads"
SCHOLAR_VECTOR_DIR = SCHOLAR_DATA_DIR / "vectors"

for _d in (
    DATA_DIR,
    CARBON_UPLOAD_DIR,
    CARBON_VECTOR_DIR,
    SCHOLAR_DATA_DIR,
    SCHOLAR_UPLOAD_DIR,
    SCHOLAR_VECTOR_DIR,
):
    _d.mkdir(parents=True, exist_ok=True)

# Environment
ENVIRONMENT = os.getenv("ENVIRONMENT", os.getenv("RAILWAY_ENVIRONMENT", "development")).strip().lower()
IS_PRODUCTION = ENVIRONMENT in {"production", "prod"}
PORT = int(os.getenv("PORT", "8000"))


def _normalize_database_url(raw: str) -> str:
    url = raw.strip()
    if not url:
        return f"sqlite:///{ELVOLABS_DB_PATH.as_posix()}"
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


DATABASE_URL = _normalize_database_url(os.getenv("DATABASE_URL", ""))
IS_SQLITE = DATABASE_URL.startswith("sqlite")

# Security secrets (persist random dev fallback to memory; require strong secret in production)
_raw_secret = (
    os.getenv("SECRET_KEY")
    or os.getenv("CARBON_SECRET_KEY")
    or ""
).strip()
if not _raw_secret:
    _raw_secret = secrets.token_urlsafe(48)
SECRET_KEY = _raw_secret

_raw_session_secret = os.getenv("SESSION_SECRET", "").strip()
SESSION_SECRET = _raw_session_secret or SECRET_KEY

TOKEN_TTL_HOURS = int(os.getenv("TOKEN_TTL_HOURS", "24"))
COOKIE_NAME = "elvolabs_session"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "1" if IS_PRODUCTION else "0").strip().lower() in {"1", "true", "yes"}

# CORS & frontend origin
FRONTEND_URL = (os.getenv("FRONTEND_URL") or os.getenv("CARBON_APP_URL") or f"http://127.0.0.1:{PORT}").strip().rstrip("/")
_raw_cors = os.getenv("CORS_ORIGINS") or os.getenv("CARBON_ALLOWED_ORIGINS") or "http://localhost:8000,http://127.0.0.1:8000"
ALLOWED_ORIGINS = [x.strip().rstrip("/") for x in _raw_cors.split(",") if x.strip()]
if FRONTEND_URL and FRONTEND_URL not in ALLOWED_ORIGINS:
    ALLOWED_ORIGINS.append(FRONTEND_URL)

# Upload limits
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB") or os.getenv("CARBON_MAX_UPLOAD_MB") or "50")

# Paid subscription duration (Basic plans are always FREE FOREVER with expires_at=None)
DEFAULT_SUBSCRIPTION_DAYS = int(os.getenv("DEFAULT_SUBSCRIPTION_DAYS") or os.getenv("CARBON_SUBSCRIPTION_PERIOD_DAYS") or "30")

# Online Payment Gateway Configuration (Safepay or Stripe — never simulated!)
PAYMENT_PROVIDER = os.getenv("PAYMENT_PROVIDER", "auto").strip().lower()  # auto | safepay | stripe

# Safepay configuration
SAFEPAY_HOST = os.getenv("SAFEPAY_HOST", "https://sandbox.api.getsafepay.com").strip().rstrip("/")
SAFEPAY_CHECKOUT_HOST = os.getenv("SAFEPAY_CHECKOUT_HOST", "https://sandbox.api.getsafepay.com").strip().rstrip("/")
SAFEPAY_ENV = os.getenv("SAFEPAY_ENV", "sandbox").strip().lower()
SAFEPAY_SECRET_KEY = os.getenv("SAFEPAY_SECRET_KEY", "").strip()
SAFEPAY_WEBHOOK_SECRET = os.getenv("SAFEPAY_WEBHOOK_SECRET", "").strip()
SAFEPAY_CARBON_PRO_PLAN_ID = (os.getenv("SAFEPAY_CARBON_PRO_PLAN_ID") or os.getenv("SAFEPAY_PRO_PLAN_ID") or "").strip()
SAFEPAY_CARBON_BUSINESS_PLAN_ID = (os.getenv("SAFEPAY_CARBON_BUSINESS_PLAN_ID") or os.getenv("SAFEPAY_BUSINESS_PLAN_ID") or "").strip()
SAFEPAY_SCHOLAR_PRO_PLAN_ID = os.getenv("SAFEPAY_SCHOLAR_PRO_PLAN_ID", "").strip()
SAFEPAY_SCHOLAR_MAX_PLAN_ID = os.getenv("SAFEPAY_SCHOLAR_MAX_PLAN_ID", "").strip()
SAFEPAY_CAREER_PRO_PLAN_ID = os.getenv("SAFEPAY_CAREER_PRO_PLAN_ID", "").strip()
SAFEPAY_CAREER_MAX_PLAN_ID = os.getenv("SAFEPAY_CAREER_MAX_PLAN_ID", "").strip()

# Stripe configuration
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
STRIPE_CURRENCY = os.getenv("STRIPE_CURRENCY", "pkr").strip().lower()
STRIPE_CARBON_PRO_PRICE_ID = os.getenv("STRIPE_CARBON_PRO_PRICE_ID", "").strip()
STRIPE_CARBON_BUSINESS_PRICE_ID = os.getenv("STRIPE_CARBON_BUSINESS_PRICE_ID", "").strip()
STRIPE_SCHOLAR_PRO_PRICE_ID = os.getenv("STRIPE_SCHOLAR_PRO_PRICE_ID", "").strip()
STRIPE_SCHOLAR_MAX_PRICE_ID = os.getenv("STRIPE_SCHOLAR_MAX_PRICE_ID", "").strip()
STRIPE_CAREER_PRO_PRICE_ID = os.getenv("STRIPE_CAREER_PRO_PRICE_ID", "").strip()
STRIPE_CAREER_MAX_PRICE_ID = os.getenv("STRIPE_CAREER_MAX_PRICE_ID", "").strip()

# Admin bootstrap emails (optional; NO hardcoded passwords in code or frontend!)
INITIAL_ADMIN_EMAILS = [
    e.strip().lower()
    for e in (os.getenv("ADMIN_EMAILS") or os.getenv("CARBON_INITIAL_ADMIN_EMAILS") or "").split(",")
    if e.strip()
]
BOOTSTRAP_ADMIN_EMAIL = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
BOOTSTRAP_ADMIN_PASSWORD = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "").strip()

# AI / External integration keys
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
SCHOLAROS_GROQ_MODEL = os.getenv("SCHOLAROS_GROQ_MODEL", "openai/gpt-oss-20b").strip()
MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY", "").strip()
MISTRAL_MODEL = os.getenv("MISTRAL_MODEL", "mistral-medium-latest").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_FREE_MODEL = os.getenv("GEMINI_FREE_MODEL", "gemini-2.0-flash").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
RESEND_FROM_EMAIL = os.getenv("RESEND_FROM_EMAIL", "").strip()
OPENALEX_API_KEY = (os.getenv("OPENALEX_API_KEY") or os.getenv("OPENALEX_API_kEY") or "").strip()
OPENALEX_MAILTO = os.getenv("OPENALEX_MAILTO", "").strip()
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2").strip()

# Platform identity & policy version
PLATFORM_NAME = "ElvoLabs"
PLATFORM_TAGLINE = "Building Intelligence. Creating Possibilities."
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "hello@elvolabs.ai").strip()
POLICY_VERSION = os.getenv("POLICY_VERSION", "2026-12-21-v1").strip()

# Monthly recurring pricing (Basic tiers are strictly Free Forever)
CARBON_PRO_PRICE_PKR = int(os.getenv("CARBON_PRO_PRICE_PKR", "5000"))
CARBON_BUSINESS_PRICE_PKR = int(os.getenv("CARBON_BUSINESS_PRICE_PKR", "10000"))
SCHOLAR_PRO_PRICE_PKR = int(os.getenv("SCHOLAR_PRO_PRICE_PKR", "2000"))
SCHOLAR_MAX_PRICE_PKR = int(os.getenv("SCHOLAR_MAX_PRICE_PKR", "5000"))
CAREER_PRO_PRICE_PKR = int(os.getenv("CAREER_PRO_PRICE_PKR", "1500"))
CAREER_MAX_PRICE_PKR = int(os.getenv("CAREER_MAX_PRICE_PKR", "2500"))

CARBON_PRO_PRICE = os.getenv("CARBON_PRO_PRICE_DISPLAY", f"PKR {CARBON_PRO_PRICE_PKR:,}/month")
CARBON_BUSINESS_PRICE = os.getenv("CARBON_BUSINESS_PRICE_DISPLAY", f"PKR {CARBON_BUSINESS_PRICE_PKR:,}/month")
SCHOLAR_PRO_PRICE = os.getenv("SCHOLAR_PRO_PRICE_DISPLAY", f"PKR {SCHOLAR_PRO_PRICE_PKR:,}/month")
SCHOLAR_MAX_PRICE = os.getenv("SCHOLAR_MAX_PRICE_DISPLAY", f"PKR {SCHOLAR_MAX_PRICE_PKR:,}/month")
CAREER_PRO_PRICE = os.getenv("CAREER_PRO_PRICE_DISPLAY", f"PKR {CAREER_PRO_PRICE_PKR:,}/month")
CAREER_MAX_PRICE = os.getenv("CAREER_MAX_PRICE_DISPLAY", f"PKR {CAREER_MAX_PRICE_PKR:,}/month")

# Minor currency units (paisa for PKR; override via env if charging USD)
CARBON_PRO_AMOUNT_CENTS = int(os.getenv("CARBON_PRO_AMOUNT_CENTS", str(CARBON_PRO_PRICE_PKR * 100)))
CARBON_BUSINESS_AMOUNT_CENTS = int(os.getenv("CARBON_BUSINESS_AMOUNT_CENTS", str(CARBON_BUSINESS_PRICE_PKR * 100)))
SCHOLAR_PRO_AMOUNT_CENTS = int(os.getenv("SCHOLAR_PRO_AMOUNT_CENTS", str(SCHOLAR_PRO_PRICE_PKR * 100)))
SCHOLAR_MAX_AMOUNT_CENTS = int(os.getenv("SCHOLAR_MAX_AMOUNT_CENTS", str(SCHOLAR_MAX_PRICE_PKR * 100)))
CAREER_PRO_AMOUNT_CENTS = int(os.getenv("CAREER_PRO_AMOUNT_CENTS", str(CAREER_PRO_PRICE_PKR * 100)))
CAREER_MAX_AMOUNT_CENTS = int(os.getenv("CAREER_MAX_AMOUNT_CENTS", str(CAREER_MAX_PRICE_PKR * 100)))
