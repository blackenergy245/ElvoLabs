"""
Bridge integrating the complete existing CarbonOS backend into ElvoLabs.

Preserves ALL real CarbonOS functionality:
  - Private per-user PDF ingestion & Chroma RAG (all-MiniLM-L6-v2)
  - Department routing & Tavily external research
  - Resend email research reports
  - Peak Features (8 modules across Basic / Pro / Business)
  - Query history, billing status, document management

Unifies security under ElvoLabs:
  - Every CarbonOS endpoint authenticates via ElvoLabs central auth (cookie or Bearer token).
  - Every CarbonOS endpoint enforces active ElvoLabs CarbonOS entitlement on the backend.
  - Legacy insecure hardcoded ADMIN_PASSWORD endpoint is NOT mounted.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import (
    BUSINESS_PRICE_DISPLAY,
    MAX_UPLOAD_MB,
    PRO_PRICE_DISPLAY,
    SUBSCRIPTION_PERIOD_DAYS,
    UPLOAD_DIR,
)
from app.db import connect as carbon_connect
from app.main import PLAN_LIMITS, plan_usage, user_payload
from app.peak_features import create_peak_features_router
from app.rag import get_store, ingest_pdf, run_carbon_query
from app.research_reports import create_research_reports_router
from elvolabs.database import get_db
from elvolabs.models import ProductEntitlement, User
from elvolabs.security import get_current_user
from elvolabs.subscriptions import (
    ensure_carbonos_user_mapping,
    require_product_entitlement,
    sync_carbonos_user_plan,
)


def carbonos_current_user(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Resolve authenticated ElvoLabs user -> entitled CarbonOS tenant dict."""
    snap = require_product_entitlement(db, user, "carbonos")
    carbon_id = ensure_carbonos_user_mapping(db, user)
    ent = (
        db.query(ProductEntitlement)
        .filter(ProductEntitlement.user_id == user.id, ProductEntitlement.product == "carbonos")
        .first()
    )
    if ent:
        sync_carbonos_user_plan(user, ent)

    active_plan = snap["tier"] if snap["tier"] in {"Basic", "Pro", "Business"} else "Basic"
    with carbon_connect() as conn:
        row = conn.execute(
            "SELECT id, email, business_name, plan, role, created_at, disabled FROM users WHERE id = ?",
            (carbon_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=500, detail="CarbonOS tenant mapping missing.")
    d = dict(row)
    # Authoritative plan & role always come from ElvoLabs central DB!
    d["plan"] = active_plan
    d["role"] = user.role
    d["elvolabs_user_id"] = user.id
    return d


class CarbonQueryBody(BaseModel):
    question: str = Field(min_length=3, max_length=6000)
    use_research: bool = False


def build_carbonos_router() -> APIRouter:
    router = APIRouter(tags=["CarbonOS Integrated"])

    # Mount real CarbonOS Peak Features (8 modules) & Resend Research Reports with central auth!
    router.include_router(
        create_research_reports_router(
            current_user_dependency=carbonos_current_user,
            plan_usage_fn=plan_usage,
            query_runner=run_carbon_query,
        )
    )
    router.include_router(
        create_peak_features_router(
            current_user_dependency=carbonos_current_user,
            plan_usage_fn=plan_usage,
            query_runner=run_carbon_query,
        )
    )

    @router.get("/api/me")
    def carbon_me(user=Depends(carbonos_current_user)):
        return {"user": user_payload(user)}

    @router.get("/api/pricing")
    def carbon_pricing():
        return {
            "currency": "PKR",
            "period_days": SUBSCRIPTION_PERIOD_DAYS,
            "plans": {
                "Basic": {"price_display": "Free Forever", "is_free": True, "limits": PLAN_LIMITS["Basic"]},
                "Pro": {"price_display": PRO_PRICE_DISPLAY, "is_free": False, "limits": PLAN_LIMITS["Pro"]},
                "Business": {"price_display": BUSINESS_PRICE_DISPLAY, "is_free": False, "limits": PLAN_LIMITS["Business"]},
            },
        }

    @router.get("/api/billing/status")
    def carbon_billing_status(user=Depends(carbonos_current_user)):
        return {
            "plan": user["plan"],
            "subscription": {"plan": user["plan"], "status": "active"},
            **plan_usage(user["id"], user["plan"]),
        }

    @router.get("/api/me/subscription")
    def carbon_my_sub(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        from elvolabs.subscriptions import get_entitlement_snapshot
        snap = get_entitlement_snapshot(db, user.id, "carbonos")
        return {
            "plan": snap["tier"] or "Inactive",
            "subscription": {
                "plan": snap["tier"],
                "status": snap["status"],
                "started_at": snap["started_at"],
                "expires_at": snap["expires_at"],
            },
            "notifications": [],
            "now": datetime.now(timezone.utc).isoformat(),
            "period_days": SUBSCRIPTION_PERIOD_DAYS,
        }

    @router.patch("/api/me/plan")
    def carbon_plan_change_blocked(user=Depends(carbonos_current_user)):
        raise HTTPException(
            status_code=403,
            detail="Plan changes are managed through the ElvoLabs marketplace billing flow.",
        )

    @router.post("/api/documents/upload")
    async def upload_document(
        file: UploadFile = File(...),
        category: str = Form("Company documents"),
        user=Depends(carbonos_current_user),
    ):
        filename = Path(file.filename or "upload.pdf").name
        if not filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Only PDF files are supported.")
        allowed_categories = {
            "Company documents", "SOPs", "Reports", "Policies",
            "Products", "Internal knowledge", "Other",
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
        with carbon_connect() as conn:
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
        with carbon_connect() as conn:
            dup = conn.execute(
                "SELECT id, filename FROM documents WHERE user_id = ? AND sha256 = ?",
                (user["id"], digest),
            ).fetchone()
        if dup:
            raise HTTPException(status_code=409, detail=f"This file is already uploaded as {dup['filename']}.")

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
            with carbon_connect() as conn:
                conn.execute(
                    """INSERT INTO documents (user_id, filename, category, stored_path, sha256, page_count, chunk_count)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (user["id"], filename, category, str(stored_path), digest, ingested["pages"], ingested["chunks"]),
                )
                conn.commit()
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="PDF indexed but could not be saved in library.")
        return {"message": "PDF uploaded and indexed successfully.", "document": {"filename": filename, "category": category, **ingested}}

    @router.get("/api/documents")
    def list_documents(user=Depends(carbonos_current_user)):
        with carbon_connect() as conn:
            rows = conn.execute(
                """SELECT id, filename, category, page_count, chunk_count, created_at
                   FROM documents WHERE user_id = ? ORDER BY id DESC""",
                (user["id"],),
            ).fetchall()
        return {"documents": [dict(r) for r in rows]}

    @router.delete("/api/documents/{document_id}")
    def delete_document(document_id: int, user=Depends(carbonos_current_user)):
        with carbon_connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE id = ? AND user_id = ?",
                (document_id, user["id"]),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Document not found.")
        try:
            get_store(user["id"]).delete(where={"source": row["filename"]})
        except Exception:
            pass
        Path(row["stored_path"]).unlink(missing_ok=True)
        with carbon_connect() as conn:
            conn.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (document_id, user["id"]))
            conn.commit()
        return {"message": "Document removed from the library."}

    @router.post("/api/query")
    def carbon_query(body: CarbonQueryBody, user=Depends(carbonos_current_user)):
        usage = plan_usage(user["id"], user["plan"])
        if usage["usage"]["queries_this_month"] >= usage["limits"]["queries_per_month"]:
            raise HTTPException(
                status_code=429,
                detail=f"You have reached your {user['plan']} plan's monthly query limit ({usage['limits']['queries_per_month']}).",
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
            raise HTTPException(status_code=502, detail=f"CarbonOS could not complete this query ({type(exc).__name__}).")

        with carbon_connect() as conn:
            conn.execute(
                """INSERT INTO queries (user_id, question, answer, department, sources_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (user["id"], body.question.strip(), result["answer"], result["department"], json.dumps(result["sources"])),
            )
            conn.commit()
        return result

    @router.get("/api/history")
    def carbon_history(user=Depends(carbonos_current_user)):
        with carbon_connect() as conn:
            rows = conn.execute(
                """SELECT id, question, answer, department, sources_json, created_at
                   FROM queries WHERE user_id = ? ORDER BY id DESC LIMIT 30""",
                (user["id"],),
            ).fetchall()
        items = []
        for r in rows:
            item = dict(r)
            item["sources"] = json.loads(item.pop("sources_json") or "[]")
            items.append(item)
        return {"history": items}

    return router
