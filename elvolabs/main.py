"""
Unified ElvoLabs FastAPI Application (ASGI entrypoint: elvolabs.main:app).

Serves:
  - ElvoLabs Public Website (/, /about, /products, /contact)
  - Central Authentication UI (/login, /signup) & APIs (/api/elvolabs/auth/*, /api/auth/*)
  - User Dashboard & Marketplace (/dashboard)
  - Integrated CarbonOS Application (/carbonos & /api/*) — independent landing page bypassed
  - Complete ScholarOS Application (/scholaros & /api/scholaros/*) — built around real ScholarOS agents
  - Secure Admin Console (/hidden-admin & /api/elvolabs/admin/*) — real backend RBAC + audit logs
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from elvolabs import __version__
from elvolabs.admin_router import router as admin_router
from elvolabs.auth_router import (
    LoginRequest,
    RegisterRequest,
    login as central_login,
    logout as central_logout,
    register as central_register,
    router as auth_router,
)
from elvolabs.carbon_bridge import build_carbonos_router
from elvolabs.career.router import router as career_router
from elvolabs.config import (
    ALLOWED_ORIGINS,
    BASE_DIR,
    BOOTSTRAP_ADMIN_EMAIL,
    BOOTSTRAP_ADMIN_PASSWORD,
    INITIAL_ADMIN_EMAILS,
    IS_PRODUCTION,
    PLATFORM_NAME,
    PLATFORM_TAGLINE,
)
from elvolabs.database import check_db_health, db_session, get_db, init_elvolabs_db
from elvolabs.marketplace_router import router as marketplace_router
from elvolabs.models import User, UserProfile
from elvolabs.payments import router as payments_router
from elvolabs.scholaros.router import router as scholaros_router
from elvolabs.security import get_optional_user, hash_password
from elvolabs.subscriptions import (
    ensure_carbonos_user_mapping,
    ensure_user_entitlements,
    expire_all_stale_subscriptions,
    get_entitlement_snapshot,
    sync_carbonos_user_plan,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("elvolabs")

ELVO_STATIC_DIR = BASE_DIR / "elvolabs" / "static"
CARBON_STATIC_DIR = BASE_DIR / "static"


def _bootstrap_admins_and_migrate() -> None:
    """Promote env-configured admin emails and optionally create initial admin from env vars (no hardcoded passwords)."""
    with db_session() as db:
        if BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD:
            existing = db.query(User).filter(User.email == BOOTSTRAP_ADMIN_EMAIL).first()
            if not existing:
                admin = User(
                    email=BOOTSTRAP_ADMIN_EMAIL,
                    full_name="ElvoLabs Administrator",
                    business_name="ElvoLabs",
                    password_hash=hash_password(BOOTSTRAP_ADMIN_PASSWORD),
                    role="admin",
                    disabled=False,
                )
                db.add(admin)
                db.flush()
                db.add(UserProfile(user_id=admin.id))
                db.commit()
                ensure_user_entitlements(db, admin.id)
                ensure_carbonos_user_mapping(db, admin)
                logger.info("Bootstrapped initial admin account from environment: %s", BOOTSTRAP_ADMIN_EMAIL)
            elif existing.role != "admin":
                existing.role = "admin"
                db.commit()

        for email in INITIAL_ADMIN_EMAILS:
            u = db.query(User).filter(User.email == email).first()
            if u and u.role != "admin":
                u.role = "admin"
                db.commit()
                logger.info("Promoted admin from ADMIN_EMAILS: %s", email)

        expired = expire_all_stale_subscriptions(db)
        if expired:
            logger.info("Startup expiry sweep expired %d subscription(s).", expired)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Initialize ElvoLabs central PostgreSQL/SQLite DB
    init_elvolabs_db()

    # Initialize CarbonOS existing SQLite schema (preserving all existing CarbonOS data!)
    try:
        from app.abuse_guard import ensure_abuse_tables
        from app.db import init_db as carbon_init_db
        from app.peak_features import ensure_peak_tables

        carbon_init_db()
        ensure_peak_tables()
        ensure_abuse_tables()
        logger.info("CarbonOS database schema initialized cleanly.")
    except Exception as exc:
        logger.warning("CarbonOS schema init warning: %s", type(exc).__name__)

    _bootstrap_admins_and_migrate()
    logger.info("%s v%s ready — %s", PLATFORM_NAME, __version__, PLATFORM_TAGLINE)
    yield


app = FastAPI(
    title=f"{PLATFORM_NAME} API",
    version=__version__,
    description=f"{PLATFORM_NAME} — {PLATFORM_TAGLINE}. Unified SaaS Marketplace for CarbonOS and ScholarOS.",
    lifespan=lifespan,
    docs_url="/api/docs" if not IS_PRODUCTION else None,
    redoc_url="/api/redoc" if not IS_PRODUCTION else None,
)

# Strict CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# Security & cache headers middleware
@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if IS_PRODUCTION:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/static/") or request.url.path.startswith("/elvolabs-static/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


# Clean JSON exception handlers (never leak raw stack traces)
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    messages = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", []) if p != "body")
        msg = err.get("msg", "Invalid value")
        messages.append(f"{loc}: {msg}" if loc else msg)
    return JSONResponse(status_code=422, content={"detail": "; ".join(messages) or "Invalid request payload."})


# Mount static assets
if ELVO_STATIC_DIR.exists():
    app.mount("/elvolabs-static", StaticFiles(directory=str(ELVO_STATIC_DIR)), name="elvolabs_static")
if CARBON_STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(CARBON_STATIC_DIR)), name="carbon_static")


# Mount API routers
app.include_router(auth_router)
app.include_router(marketplace_router)
app.include_router(payments_router)
app.include_router(admin_router)
app.include_router(scholaros_router)
app.include_router(career_router)
app.include_router(build_carbonos_router())


# Central auth aliases at /api/auth/* so legacy CarbonOS clients share ONE login system
@app.post("/api/auth/register", status_code=201, tags=["Central Auth Alias"])
def auth_alias_register(body: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    return central_register(body, request, response, db)


@app.post("/api/auth/login", tags=["Central Auth Alias"])
def auth_alias_login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    return central_login(body, request, response, db)


@app.post("/api/auth/logout", tags=["Central Auth Alias"])
def auth_alias_logout(request: Request, response: Response, db: Session = Depends(get_db)):
    return central_logout(request, response, db)


# ---------------------------------------------------------------------------
# Health Check (Railway)
# ---------------------------------------------------------------------------

@app.get("/api/health", tags=["System"])
def health_check():
    db_ok, db_engine = check_db_health()
    status_code = 200 if db_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ok" if db_ok else "degraded",
            "service": PLATFORM_NAME,
            "tagline": PLATFORM_TAGLINE,
            "version": __version__,
            "database": {"connected": db_ok, "engine": db_engine},
            "products": ["carbonos", "scholaros"],
        },
    )


# ---------------------------------------------------------------------------
# Page Routes — Unified ElvoLabs Frontend
# ---------------------------------------------------------------------------

def _page(filename: str):
    path = ELVO_STATIC_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Page not found.")
    return FileResponse(
        path,
        media_type="text/html",
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


@app.get("/", include_in_schema=False)
def page_home():
    return _page("index.html")


@app.get("/about", include_in_schema=False)
def page_about():
    return _page("index.html")


@app.get("/products", include_in_schema=False)
def page_products():
    return _page("index.html")


@app.get("/contact", include_in_schema=False)
def page_contact():
    return _page("index.html")


@app.get("/login", include_in_schema=False)
def page_login():
    return _page("auth.html")


@app.get("/signup", include_in_schema=False)
def page_signup():
    return _page("auth.html")


@app.get("/dashboard", include_in_schema=False)
def page_dashboard():
    return _page("dashboard.html")


@app.get("/scholaros", include_in_schema=False)
def page_scholaros():
    return _page("scholaros.html")


@app.get("/elvocareer", include_in_schema=False)
def page_elvocareer():
    return _page("elvocareer.html")


@app.get("/terms", include_in_schema=False)
def page_terms():
    return _page("legal.html")


@app.get("/privacy", include_in_schema=False)
def page_privacy():
    return _page("legal.html")


@app.get("/acceptable-use", include_in_schema=False)
def page_acceptable_use():
    return _page("legal.html")


@app.get("/cookies", include_in_schema=False)
def page_cookies():
    return _page("legal.html")


@app.get("/hidden-admin", include_in_schema=False)
def page_hidden_admin(user: User | None = Depends(get_optional_user)):
    """
    Serve the Admin Console UI. Even if opened directly, ALL data & actions require
    backend admin role verification via /api/elvolabs/admin/* (401/403).
    """
    return _page("admin.html")


@app.get("/carbonos", response_class=HTMLResponse, include_in_schema=False)
def page_carbonos(
    request: Request,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """
    Integrated CarbonOS workspace.
    - Bypasses CarbonOS's independent public landing page completely.
    - Redirects unauthenticated visitors to /login.
    - Redirects users without an active CarbonOS entitlement to /dashboard?locked=carbonos.
    """
    if user is None:
        return RedirectResponse(url="/login?next=/carbonos", status_code=302)
    snap = get_entitlement_snapshot(db, user.id, "carbonos")
    if not snap["is_active"]:
        return RedirectResponse(url="/dashboard?locked=carbonos", status_code=302)

    carbon_html_path = CARBON_STATIC_DIR / "index.html"
    if not carbon_html_path.exists():
        raise HTTPException(status_code=500, detail="CarbonOS static workspace not found.")

    raw_html = carbon_html_path.read_text(encoding="utf-8", errors="replace")

    # Inject non-destructive integration skin + auth bridge:
    # 1. Hides CarbonOS's independent landing page & auth screen permanently.
    # 2. Harmonizes CarbonOS with ElvoLabs' calm midnight-slate / warm-ivory / muted-blue palette.
    # 3. Boots directly into #app-screen using ElvoLabs central session cookie/token.
    # 4. Adds a clean "← ElvoLabs Marketplace" return button inside the CarbonOS sidebar.
    # 5. Redirects logout back to ElvoLabs central logout & /login.
    bridge_snippet = """
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;1,6..72,400&family=Inter:wght@400;500;600;700&display=swap">
<style>
  #landing-screen, #auth-screen { display: none !important; }
  #app-screen {
    --bg: #111622 !important;
    --side: #0e131e !important;
    --ink: #f4f1ea !important;
    --ink2: #adb6c4 !important;
    --ink3: #768196 !important;
    --line: rgba(244, 241, 234, 0.09) !important;
    --line2: rgba(154, 178, 206, 0.16) !important;
    --card: rgba(23, 31, 46, 0.72) !important;
    --vio: #7f9bb8 !important;
    --vio-rgb: 127, 155, 184 !important;
    --green: #8aa89c !important;
    --amber: #a89bb8 !important;
    --font: 'Inter', -apple-system, BlinkMacSystemFont, system-ui, sans-serif !important;
  }
  #app-screen .main-area {
    background:
      radial-gradient(900px 420px at 90% 0%, rgba(127, 155, 184, 0.09), transparent 65%),
      #111622 !important;
  }
  #app-screen .sidebar {
    background: #0e131e !important;
    border-right: 1px solid rgba(244, 241, 234, 0.08) !important;
  }
  #app-screen .topbar {
    background: rgba(17, 22, 34, 0.88) !important;
    border-bottom: 1px solid rgba(244, 241, 234, 0.08) !important;
    backdrop-filter: blur(16px) !important;
  }
  #app-screen .nav-item.active {
    background: rgba(127, 155, 184, 0.14) !important;
    border-color: rgba(127, 155, 184, 0.28) !important;
    box-shadow: inset 2px 0 0 #9ab2ce !important;
    color: #f4f1ea !important;
  }
  #app-screen .panel {
    background: rgba(21, 28, 42, 0.78) !important;
    border: 1px solid rgba(244, 241, 234, 0.09) !important;
  }
  #app-screen .panel::before { background: none !important; }
  #app-screen .workspace-avatar {
    background: linear-gradient(135deg, #3b5978, #6d6a96) !important;
    color: #f8f6f2 !important;
  }
  #app-screen #top-ask, #app-screen .btn-primary {
    background: #f4f1ea !important;
    color: #131b2c !important;
    font-weight: 600 !important;
    border: 0 !important;
  }
  #app-screen .accent-period { color: #9ab2ce !important; }
  #app-screen .status-bar span { background: #7f9bb8 !important; }
  #app-screen .status-top::before { background: #8aa89c !important; box-shadow: none !important; }
  #app-screen .metrics-grid {
    border-color: rgba(244, 241, 234, 0.09) !important;
    background: rgba(21, 28, 42, 0.72) !important;
  }
  .elvo-return-bar {
    display: flex; align-items: center; gap: 8px; padding: 9px 12px;
    margin: 0 12px 10px; border-radius: 8px;
    background: rgba(244, 241, 234, 0.05);
    border: 1px solid rgba(244, 241, 234, 0.12);
    color: #e6e2d8; font-size: 12px; font-weight: 500; text-decoration: none;
    transition: background .2s ease, border-color .2s ease;
  }
  .elvo-return-bar:hover {
    background: rgba(244, 241, 234, 0.1);
    border-color: rgba(154, 178, 206, 0.35);
  }
</style>
<script>
  (function() {
    const _origFetch = window.fetch;
    window.fetch = function(url, opts) {
      opts = opts ? Object.assign({}, opts) : {};
      if (typeof url === 'string' && url.startsWith('/api')) {
        opts.credentials = 'include';
      }
      return _origFetch.call(this, url, opts);
    };
    const elvoTok = localStorage.getItem('elvolabs_token');
    if (elvoTok) { localStorage.setItem('carbon_token', elvoTok); }
    window.addEventListener('DOMContentLoaded', () => {
      const sb = document.querySelector('#sidebar .workspace-switch');
      if (sb && !document.getElementById('elvo-back-link')) {
        const a = document.createElement('a');
        a.id = 'elvo-back-link';
        a.href = '/dashboard';
        a.className = 'elvo-return-bar';
        a.innerHTML = '← ElvoLabs Marketplace';
        sb.before(a);
      }
      const lb = document.getElementById('logout-btn');
      if (lb) {
        lb.addEventListener('click', async (ev) => {
          ev.stopImmediatePropagation();
          ev.preventDefault();
          try { await fetch('/api/elvolabs/auth/logout', { method: 'POST' }); } catch {}
          localStorage.removeItem('elvolabs_token');
          localStorage.removeItem('carbon_token');
          window.location.href = '/login';
        }, true);
      }
      const ls = document.getElementById('landing-screen');
      if (ls) ls.classList.add('hidden');
      const auth = document.getElementById('auth-screen');
      if (auth) auth.classList.add('hidden');
      const app = document.getElementById('app-screen');
      if (app) app.classList.remove('hidden');
    });
  })();
</script>
"""
    if "</head>" in raw_html:
        raw_html = raw_html.replace("</head>", bridge_snippet + "\n</head>", 1)
    else:
        raw_html = bridge_snippet + raw_html
    return HTMLResponse(content=raw_html)
