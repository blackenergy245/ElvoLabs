import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.getenv("CARBON_DATA_DIR", str(BASE_DIR / "data"))).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
VECTOR_DIR = DATA_DIR / "vectors"
DB_PATH = DATA_DIR / "carbon.sqlite3"
MAX_UPLOAD_MB = int(os.getenv("CARBON_MAX_UPLOAD_MB", "50"))
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
SECRET_KEY = os.getenv("CARBON_SECRET_KEY", "dev-only-change-me-before-deploy")
TOKEN_TTL_HOURS = 24
ALLOWED_ORIGINS = [
    x.strip()
    for x in os.getenv("CARBON_ALLOWED_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",")
    if x.strip()
]

for directory in (DATA_DIR, UPLOAD_DIR, VECTOR_DIR):
    directory.mkdir(parents=True, exist_ok=True)

# --- Pricing (displayed only; admin enters the real amount when activating) ---
PRO_PRICE_DISPLAY = os.getenv("CARBON_PRO_PRICE_DISPLAY", "Contact for pricing")
BUSINESS_PRICE_DISPLAY = os.getenv("CARBON_BUSINESS_PRICE_DISPLAY", "Contact for pricing")

# --- WhatsApp sales contact (E.164 without +, e.g. 923001234567) ---
WHATSAPP_SALES_NUMBER = os.getenv("CARBON_WHATSAPP_NUMBER", "").strip()

# --- Subscription period ---
SUBSCRIPTION_PERIOD_DAYS = int(os.getenv("CARBON_SUBSCRIPTION_PERIOD_DAYS", "30"))

# --- Initial admin bootstrap (comma-separated emails). Only used on first startup. ---
INITIAL_ADMIN_EMAILS = [
    e.strip().lower()
    for e in os.getenv("CARBON_INITIAL_ADMIN_EMAILS", "").split(",")
    if e.strip()
]
ADMIN_PASSWORD = os.getenv("CARBON_ADMIN_PASSWORD", "secret-admin-123")

# --- Multi-provider LLM failover (free-tier Gemini default) ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_FREE_MODEL = os.getenv("GEMINI_FREE_MODEL", "gemini-3.8-flash").strip()
LLM_FALLBACK_ORDER = [
    p.strip().lower()
    for p in os.getenv("LLM_FALLBACK_ORDER", "groq,gemini").split(",")
    if p.strip()
]