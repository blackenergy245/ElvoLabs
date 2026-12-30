from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from typing import Optional

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

from app.abuse_guard import (
    client_ip,
    ensure_abuse_tables,
    enforce_on_login,
    enforce_on_register,
)
from app.config import (
    ADMIN_PASSWORD,
    ALLOWED_ORIGINS,
    BASE_DIR,
    BUSINESS_PRICE_DISPLAY,
    MAX_UPLOAD_MB,
    PRO_PRICE_DISPLAY,
    SUBSCRIPTION_PERIOD_DAYS,
    UPLOAD_DIR,
    WHATSAPP_SALES_NUMBER,
)
from app.db import connect, init_db
from app.peak_features import create_peak_features_router, ensure_peak_tables
from app.rag import get_store, ingest_pdf, run_carbon_query
from app.research_reports import create_research_reports_router
from app.security import (
    create_token,
    decode_token,
    hash_password,
    password_strength_problem,
    rate_limit,
    verify_password,
)
from app.subscriptions import (
    _add_days,
    bootstrap_admin_from_env,
    create_subscriptions_router,
    expire_stale_subscriptions,
    reconcile_user_plan,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ensure_billing_schema()
    ensure_peak_tables()
    ensure_abuse_tables()
    bootstrap_admin_from_env()
    expire_stale_subscriptions()
    yield


app = FastAPI(
    title="Carbon OS",
    version="1.0.0",
    description="Multi-tenant business RAG and agentic decision support",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.middleware("http")
async def _static_revalidate(request, call_next):
    """Always revalidate JS/CSS so redesign updates show up immediately."""
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


try:
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
    )
except Exception:
    pass


class RegisterBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    business_name: str = Field(min_length=2, max_length=100)


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class QueryBody(BaseModel):
    question: str = Field(min_length=3, max_length=6000)
    use_research: bool = False


class MasterUpgradeBody(BaseModel):
    password: str
    email: EmailStr
    plan: str


PLAN_LIMITS = {
    "Basic": {
        "queries_per_month": 20,
        "documents": 3,
        "upload_mb": 10,
        "external_research": False,
    },
    "Pro": {
        "queries_per_month": 500,
        "documents": 50,
        "upload_mb": 25,
        "external_research": True,
    },
    "Business": {
        "queries_per_month": 3000,
        "documents": 250,
        "upload_mb": 50,
        "external_research": True,
    },
}

SAFEPAY_WEBHOOK_SECRET = os.getenv("SAFEPAY_WEBHOOK_SECRET", "").strip()


def ensure_billing_schema():
    with connect() as conn:
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(subscriptions)").fetchall()
        }
        if not columns:
            raise RuntimeError(
                "The subscriptions table was not created by init_db(). Check app/db.py."
            )
        if "safepay_subscription_id" not in columns:
            conn.execute("ALTER TABLE subscriptions ADD COLUMN safepay_subscription_id TEXT")
        if "updated_at" not in columns:
            conn.execute("ALTER TABLE subscriptions ADD COLUMN updated_at TEXT")
        conn.commit()


def plan_usage(user_id: int, plan: str):
    limits = PLAN_LIMITS.get(plan, PLAN_LIMITS["Basic"])
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with connect() as conn:
        docs = conn.execute(
            "SELECT COUNT(*) AS n FROM documents WHERE user_id = ?", (user_id,)
        ).fetchone()["n"]
        queries = conn.execute(
            """SELECT COUNT(*) AS n FROM queries
               WHERE user_id = ? AND strftime('%Y-%m', created_at) = ?""",
            (user_id, month),
        ).fetchone()["n"]
    return {
        "limits": limits,
        "usage": {"documents": docs, "queries_this_month": queries},
        "remaining": {
            "documents": max(0, limits["documents"] - docs),
            "queries_this_month": max(0, limits["queries_per_month"] - queries),
        },
    }


def user_payload(user: dict):
    with connect() as conn:
        docs = conn.execute(
            "SELECT COUNT(*) AS n FROM documents WHERE user_id = ?", (user["id"],)
        ).fetchone()["n"]
        chunks = conn.execute(
            "SELECT COALESCE(SUM(chunk_count), 0) AS n FROM documents WHERE user_id = ?",
            (user["id"],),
        ).fetchone()["n"]
        queries = conn.execute(
            "SELECT COUNT(*) AS n FROM queries WHERE user_id = ?", (user["id"],)
        ).fetchone()["n"]
        subscription = conn.execute(
            """SELECT status, created_at FROM subscriptions
               WHERE user_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1""",
            (user["id"],),
        ).fetchone()
    usage = plan_usage(user["id"], user["plan"])
    return {
        **user,
        "documents_count": docs,
        "chunks_count": chunks,
        "queries_count": queries,
        "usage": usage["usage"],
        "limits": usage["limits"],
        "remaining": usage["remaining"],
        "subscription_status": (
            subscription["status"]
            if subscription
            else ("free" if user["plan"] == "Basic" else "unknown")
        ),
    }


def sync_user_plan(conn, user_id: int):
    active = conn.execute(
        """SELECT plan FROM subscriptions
           WHERE user_id = ? AND status = 'active'
           ORDER BY created_at DESC, rowid DESC LIMIT 1""",
        (user_id,),
    ).fetchone()
    plan = active["plan"] if active and active["plan"] in {"Pro", "Business"} else "Basic"
    conn.execute("UPDATE users SET plan = ? WHERE id = ?", (plan, user_id))


def process_safepay_event(event: dict):
    event_id = str(event.get("id") or event.get("token") or "").strip()
    event_type = str(event.get("type") or "").strip()
    data = event.get("data") or {}

    if not event_id or not event_type or not isinstance(data, dict):
        raise ValueError("Safepay event is missing its ID, type, or data object")

    success_types = {
        "subscription.payment.succeeded",
        "subscription.payment_succeeded",
        "payment.succeeded",
        "subscription.created",
        "subscription_created",
        "authorization.succeeded",
    }
    failure_types = {"subscription.payment.failed", "subscription.payment_failed", "payment.failed"}
    cancel_types = {"subscription.cancelled", "subscription.canceled"}
    handled_types = success_types | failure_types | cancel_types | {"subscription.created"}

    reference = str(data.get("reference") or "").strip()
    safepay_sub_id = str(data.get("subscription_id") or data.get("sub_id") or data.get("id") or "").strip()
    plan_id = str(data.get("plan_id") or "").strip()
    customer_email = str(data.get("customer_email") or "").strip().lower()

    try:
        with connect() as conn:
            local_sub = None
            if reference:
                local_sub = conn.execute(
                    """SELECT s.*, u.email FROM subscriptions s
                       JOIN users u ON u.id = s.user_id
                       WHERE s.reference = ? LIMIT 1""",
                    (reference,),
                ).fetchone()
            if not local_sub and safepay_sub_id:
                local_sub = conn.execute(
                    """SELECT s.*, u.email FROM subscriptions s
                       JOIN users u ON u.id = s.user_id
                       WHERE s.safepay_subscription_id = ?
                       ORDER BY s.created_at DESC LIMIT 1""",
                    (safepay_sub_id,),
                ).fetchone()
            if not local_sub and customer_email and plan_id:
                candidates = conn.execute(
                    """SELECT s.*, u.email FROM subscriptions s
                       JOIN users u ON u.id = s.user_id
                       WHERE lower(u.email) = ? AND s.plan_id = ?
                         AND s.status = 'pending'
                       ORDER BY s.created_at DESC, s.rowid DESC LIMIT 2""",
                    (customer_email, plan_id),
                ).fetchall()
                if len(candidates) == 1:
                    local_sub = candidates[0]
                elif len(candidates) > 1:
                    raise ValueError(
                        "Multiple pending checkouts match this customer and plan; refusing to guess."
                    )

            if event_type not in handled_types:
                conn.execute(
                    """UPDATE billing_webhook_events
                       SET processed = 1, processed_at = CURRENT_TIMESTAMP
                       WHERE event_id = ?""",
                    (event_id,),
                )
                conn.commit()
                return

            if not local_sub:
                raise ValueError(f"Could not match {event_type} to a local subscription.")

            plan = str(local_sub["plan"]).title()
            if plan not in {"Pro", "Business"}:
                raise ValueError("Matched subscription does not contain a valid paid plan")

            if safepay_sub_id:
                conn.execute(
                    """UPDATE subscriptions
                       SET safepay_subscription_id = ?, updated_at = CURRENT_TIMESTAMP
                       WHERE reference = ?""",
                    (safepay_sub_id, local_sub["reference"]),
                )

            if event_type == "subscription.created":
                pass
            elif event_type in success_types:
                transaction_status = str(data.get("transaction_status") or "").upper()
                if transaction_status and transaction_status not in {
                    "COMPLETE", "COMPLETED", "SUCCEEDED", "SUCCESS"
                }:
                    raise ValueError(f"Payment event has non-success status: {transaction_status}")
                conn.execute(
                    "UPDATE subscriptions SET status = 'active', updated_at = CURRENT_TIMESTAMP WHERE reference = ?",
                    (local_sub["reference"],),
                )
                sync_user_plan(conn, local_sub["user_id"])
            elif event_type in failure_types:
                conn.execute(
                    "UPDATE subscriptions SET status = 'payment_failed', updated_at = CURRENT_TIMESTAMP WHERE reference = ?",
                    (local_sub["reference"],),
                )
                sync_user_plan(conn, local_sub["user_id"])
            elif event_type in cancel_types:
                conn.execute(
                    "UPDATE subscriptions SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP WHERE reference = ?",
                    (local_sub["reference"],),
                )
                sync_user_plan(conn, local_sub["user_id"])

            conn.execute(
                "UPDATE billing_webhook_events SET processed = 1, processed_at = CURRENT_TIMESTAMP WHERE event_id = ?",
                (event_id,),
            )
            conn.commit()
    except Exception as exc:
        print(f"Carbon OS billing processing failed for {event_id}: {type(exc).__name__}: {exc}")
        raise


def current_user(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    try:
        payload = decode_token(authorization.split(" ", 1)[1])
        user_id = int(payload["sub"])
    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Your session is invalid or expired. Please sign in again.",
        )
    with connect() as conn:
        user = conn.execute(
            "SELECT id, email, business_name, plan, role, created_at, disabled "
            "FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    if not user:
        raise HTTPException(status_code=401, detail="Account not found.")
    if user["disabled"]:
        raise HTTPException(status_code=403, detail="This account is disabled.")
    return reconcile_user_plan(dict(user))


app.include_router(
    create_research_reports_router(
        current_user_dependency=current_user,
        plan_usage_fn=plan_usage,
        query_runner=run_carbon_query,
    )
)
app.include_router(
    create_peak_features_router(
        current_user_dependency=current_user,
        plan_usage_fn=plan_usage,
        query_runner=run_carbon_query,
    )
)
app.include_router(
    create_subscriptions_router(
        current_user_dependency=current_user,
        plan_limits=PLAN_LIMITS,
    )
)


@app.get("/")
def home():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "Carbon OS", "version": "1.0.0"}


@app.get("/api/pricing")
def pricing_info():
    return {
        "currency": "PKR",
        "period_days": SUBSCRIPTION_PERIOD_DAYS,
        "whatsapp_number": WHATSAPP_SALES_NUMBER,
        "plans": {
            "Basic": {"price_display": "Free", "limits": PLAN_LIMITS["Basic"]},
            "Pro": {"price_display": PRO_PRICE_DISPLAY, "limits": PLAN_LIMITS["Pro"]},
            "Business": {"price_display": BUSINESS_PRICE_DISPLAY, "limits": PLAN_LIMITS["Business"]},
        },
    }


@app.post("/api/auth/register")
def register(body: RegisterBody, request: Request):
    ip = client_ip(request)
    if not rate_limit(f"register:{ip}", max_events=5, window_seconds=3600):
        raise HTTPException(
            status_code=429,
            detail="Too many signups from this network. Try again later.",
        )
    problem = password_strength_problem(body.password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)

    email = body.email.lower().strip()
    with connect() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(
                status_code=409,
                detail="An account with this email already exists.",
            )
        cur = conn.execute(
            "INSERT INTO users(email, password_hash, business_name, plan) VALUES (?, ?, ?, 'Basic')",
            (email, hash_password(body.password), body.business_name.strip()),
        )
        user_id = cur.lastrowid
        conn.commit()

    enforce_on_register(user_id, email, request)

    with connect() as conn:
        user = conn.execute(
            "SELECT id, email, business_name, plan, role, created_at, disabled FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    user = reconcile_user_plan(dict(user))
    return {"token": create_token(user_id, email), "user": user_payload(user)}


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request):
    ip = client_ip(request)
    if not rate_limit(f"login:{ip}", max_events=10, window_seconds=300):
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again in a few minutes.",
        )

    email = body.email.lower().strip()
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    if not row or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")

    user = {
        k: row[k]
        for k in ("id", "email", "business_name", "plan", "role", "created_at", "disabled")
    }
    enforce_on_login(user, request)
    reconciled = reconcile_user_plan(user)
    return {"token": create_token(reconciled["id"], email), "user": user_payload(reconciled)}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return {"user": user_payload(user)}


@app.patch("/api/me/plan")
def change_plan_removed(user=Depends(current_user)):
    raise HTTPException(
        status_code=403,
        detail=(
            "Plan changes are handled by CarbonOS support. "
            "Contact us on WhatsApp to activate or change your subscription."
        ),
    )


@app.get("/api/billing/status")
def billing_status(user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute(
            """SELECT plan, status, created_at, updated_at, reference
               FROM subscriptions WHERE user_id = ?
               ORDER BY created_at DESC, rowid DESC LIMIT 1""",
            (user["id"],),
        ).fetchone()
    return {
        "plan": user["plan"],
        "subscription": dict(row) if row else None,
        **plan_usage(user["id"], user["plan"]),
    }


def verify_safepay_signature(raw_body: bytes, signature: str) -> bool:
    if not SAFEPAY_WEBHOOK_SECRET or not signature:
        return False
    supplied = signature.strip().lower()
    if supplied.startswith("sha256="):
        supplied = supplied[len("sha256="):]
    expected = hmac.new(SAFEPAY_WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)


@app.post("/api/billing/safepay/webhook")
async def safepay_webhook(request: Request, background_tasks: BackgroundTasks):
    if not SAFEPAY_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="Safepay webhook secret is not configured.")
    raw_body = await request.body()
    signature = request.headers.get("x-sfpy-signature", "")
    if not verify_safepay_signature(raw_body, signature):
        raise HTTPException(status_code=401, detail="Invalid Safepay webhook signature.")
    try:
        event = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Webhook body must be valid JSON.")
    if not isinstance(event, dict):
        raise HTTPException(status_code=400, detail="Webhook body must be a JSON object.")

    event_id = str(request.headers.get("x-sfpy-event-id") or event.get("id") or event.get("token") or "").strip()
    event_type = str(request.headers.get("x-sfpy-event-type") or event.get("type") or "").strip()
    if not event_id or not event_type:
        raise HTTPException(status_code=400, detail="Webhook event is missing its ID or type.")

    with connect() as conn:
        existing = conn.execute(
            "SELECT processed, payload_json FROM billing_webhook_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        if existing and int(existing["processed"] or 0) == 1:
            return {"received": True, "duplicate": True}
        if existing:
            event_to_process = json.loads(existing["payload_json"])
        else:
            conn.execute(
                """INSERT INTO billing_webhook_events
                   (event_id, event_type, payload_json, processed)
                   VALUES (?, ?, ?, 0)""",
                (event_id, event_type, json.dumps(event, separators=(",", ":"))),
            )
            conn.commit()
            event_to_process = event

    background_tasks.add_task(process_safepay_event, event_to_process)
    return {"received": True, "queued": True}


@app.post("/api/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    category: str = Form("Company documents"),
    user=Depends(current_user),
):
    filename = Path(file.filename or "upload.pdf").name
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported in this version.")
    allowed_categories = {
        "Company documents",
        "SOPs",
        "Reports",
        "Policies",
        "Products",
        "Internal knowledge",
        "Other",
    }
    if category not in allowed_categories:
        raise HTTPException(status_code=400, detail="Choose a valid document category.")

    raw = await file.read((MAX_UPLOAD_MB * 1024 * 1024) + 1)
    limits = PLAN_LIMITS.get(user["plan"], PLAN_LIMITS["Basic"])
    effective_upload_mb = min(MAX_UPLOAD_MB, limits["upload_mb"])
    if len(raw) > effective_upload_mb * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=f"Your {user['plan']} plan allows uploads up to {effective_upload_mb} MB per PDF.",
        )
    with connect() as conn:
        doc_count = conn.execute(
            "SELECT COUNT(*) AS n FROM documents WHERE user_id = ?", (user["id"],)
        ).fetchone()["n"]
    if doc_count >= limits["documents"]:
        raise HTTPException(
            status_code=403,
            detail=f"Your {user['plan']} plan allows up to {limits['documents']} documents.",
        )
    if not raw.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="This file does not appear to be a valid PDF.")

    digest = hashlib.sha256(raw).hexdigest()
    with connect() as conn:
        duplicate = conn.execute(
            "SELECT id, filename FROM documents WHERE user_id = ? AND sha256 = ?",
            (user["id"], digest),
        ).fetchone()
    if duplicate:
        raise HTTPException(
            status_code=409,
            detail=f"This file has already been uploaded as {duplicate['filename']}.",
        )

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[:150] or "document.pdf"
    folder = UPLOAD_DIR / f"user_{user['id']}"
    folder.mkdir(parents=True, exist_ok=True)
    stored_path = folder / f"{secrets.token_hex(8)}_{safe_name}"
    stored_path.write_bytes(raw)
    try:
        ingested = ingest_pdf(user["id"], stored_path, category, filename)
    except Exception as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Could not process PDF: {str(exc)[:400]}")

    try:
        with connect() as conn:
            conn.execute(
                """INSERT INTO documents
                   (user_id, filename, category, stored_path, sha256, page_count, chunk_count)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    user["id"],
                    filename,
                    category,
                    str(stored_path),
                    digest,
                    ingested["pages"],
                    ingested["chunks"],
                ),
            )
            conn.commit()
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=500,
            detail="The PDF was indexed but could not be registered in the document library.",
        )
    return {
        "message": "PDF uploaded and indexed successfully.",
        "document": {"filename": filename, "category": category, **ingested},
    }


@app.get("/api/documents")
def list_documents(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute(
            """SELECT id, filename, category, page_count, chunk_count, created_at
               FROM documents WHERE user_id = ? ORDER BY id DESC""",
            (user["id"],),
        ).fetchall()
    return {"documents": [dict(row) for row in rows]}


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ? AND user_id = ?",
            (document_id, user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Document not found.")
    try:
        store = get_store(user["id"])
        store.delete(where={"source": row["filename"]})
    except Exception as exc:
        print(f"Vector cleanup warning for document {document_id}: {type(exc).__name__}")
    Path(row["stored_path"]).unlink(missing_ok=True)
    with connect() as conn:
        conn.execute(
            "DELETE FROM documents WHERE id = ? AND user_id = ?",
            (document_id, user["id"]),
        )
        conn.commit()
    return {"message": "Document removed from the library."}


@app.post("/api/query")
def query(body: QueryBody, user=Depends(current_user)):
    usage = plan_usage(user["id"], user["plan"])
    if usage["usage"]["queries_this_month"] >= usage["limits"]["queries_per_month"]:
        raise HTTPException(
            status_code=429,
            detail=f"You have reached your {user['plan']} plan's monthly limit ({usage['limits']['queries_per_month']}).",
        )
    if body.use_research and not usage["limits"]["external_research"]:
        raise HTTPException(
            status_code=403,
            detail="External research is available on Pro and Business plans.",
        )
    try:
        result = run_carbon_query(user["id"], body.question.strip(), body.use_research)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        print(f"Carbon OS query error: {type(exc).__name__}: {exc}")
        raise HTTPException(
            status_code=502,
            detail=f"Carbon OS could not complete this query ({type(exc).__name__}).",
        )

    with connect() as conn:
        conn.execute(
            """INSERT INTO queries (user_id, question, answer, department, sources_json)
               VALUES (?, ?, ?, ?, ?)""",
            (
                user["id"],
                body.question.strip(),
                result["answer"],
                result["department"],
                json.dumps(result["sources"]),
            ),
        )
        conn.commit()
    return result


@app.get("/api/history")
def history(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute(
            """SELECT id, question, answer, department, sources_json, created_at
               FROM queries WHERE user_id = ? ORDER BY id DESC LIMIT 30""",
            (user["id"],),
        ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        item["sources"] = json.loads(item.pop("sources_json") or "[]")
        items.append(item)
    return {"history": items}


@app.get("/hidden-admin", response_class=HTMLResponse)
def hidden_admin_page():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>CarbonOS Master Admin</title>
        <style>
            body { background: #080c17; color: #fff; font-family: sans-serif; display: flex; justify-content: center; padding-top: 50px; }
            .box { background: #101625; padding: 30px; border-radius: 10px; width: 400px; border: 1px solid #253047; }
            input, select, button { width: 100%; padding: 10px; margin: 10px 0; border-radius: 5px; border: 1px solid #253047; background: #0a0f1b; color: white; box-sizing: border-box; }
            button { background: #9af2cf; color: #000; font-weight: bold; cursor: pointer; border: none; }
            button:hover { background: #7be0b8; }
            .msg { margin-top: 15px; font-size: 14px; color: #9af2cf; }
            .err { color: #ff8f95; }
        </style>
    </head>
    <body>
        <div class="box">
            <h2>Master Admin</h2>
            <p style="font-size:12px; color:#929db2">Upgrade any user instantly.</p>
            <input type="password" id="adminPass" placeholder="Enter Admin Password">
            <input type="email" id="userEmail" placeholder="Customer Email">
            <select id="plan">
                <option value="Pro">Pro (30 Days)</option>
                <option value="Business">Business (30 Days)</option>
                <option value="Basic">Downgrade to Basic</option>
            </select>
            <button onclick="upgrade()">Apply Plan</button>
            <div id="status" class="msg"></div>
        </div>
        <script>
            async function upgrade() {
                const pass = document.getElementById('adminPass').value;
                const email = document.getElementById('userEmail').value;
                const plan = document.getElementById('plan').value;
                const status = document.getElementById('status');

                status.className = 'msg';
                status.innerText = 'Processing...';

                try {
                    const res = await fetch('/api/master-admin/upgrade', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ password: pass, email: email, plan: plan })
                    });
                    const data = await res.json();
                    if (res.ok) {
                        status.innerText = data.message;
                    } else {
                        status.className = 'msg err';
                        status.innerText = data.detail || 'Error occurred';
                    }
                } catch (e) {
                    status.className = 'msg err';
                    status.innerText = 'Network error';
                }
            }
        </script>
    </body>
    </html>
    """


@app.post("/api/master-admin/upgrade")
def master_admin_upgrade(body: MasterUpgradeBody):
    if body.password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid admin password.")
    if body.plan not in ["Pro", "Business", "Basic"]:
        raise HTTPException(status_code=400, detail="Invalid plan.")

    email = body.email.lower().strip()
    with connect() as conn:
        user = conn.execute("SELECT id, email, plan FROM users WHERE email = ?", (email,)).fetchone()
        if not user:
            raise HTTPException(
                status_code=404,
                detail=f"No user found with email {email}. They must register first.",
            )
        user_id = user["id"]

        if body.plan == "Basic":
            conn.execute("UPDATE users SET plan = 'Basic' WHERE id = ?", (user_id,))
            conn.execute(
                "UPDATE subscriptions SET status = 'revoked' WHERE user_id = ? AND status = 'active'",
                (user_id,),
            )
            conn.commit()
            return {"message": f"Successfully downgraded {email} to Basic."}

        now = datetime.now(timezone.utc)
        end_date = _add_days(now, SUBSCRIPTION_PERIOD_DAYS)
        ref = f"manual_admin_{user_id}_{int(now.timestamp())}"

        conn.execute(
            """
            INSERT INTO subscriptions (reference, user_id, plan, plan_id, status, started_at, expires_at, created_at, updated_at)
            VALUES (?, ?, ?, 'manual', 'active', ?, ?, ?, ?)
            """,
            (
                ref,
                user_id,
                body.plan,
                now.strftime("%Y-%m-%d %H:%M:%S"),
                end_date,
                now.strftime("%Y-%m-%d %H:%M:%S"),
                now.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        conn.execute("UPDATE users SET plan = ? WHERE id = ?", (body.plan, user_id))
        conn.commit()
        return {"message": f"Successfully upgraded {email} to {body.plan} until {end_date}!"}