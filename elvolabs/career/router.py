"""REST API router for ElvoCareer (/api/career/*) with central auth & tier enforcement.

Wraps the real ElvoCareer LangGraph supervisor workflow (12 specialist agents)
behind ElvoLabs authentication and per-product entitlements. No mock data:
every response is produced by the actual agent pipeline.
"""
from __future__ import annotations

import io
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from elvolabs.career.service import (
    AGENT_OUT_KEYS,
    ALL_OUT_KEYS,
    SECTION_CHAINS,
    SECTION_LABELS,
    SECTION_MIN_TIER,
    agent_catalog,
    get_graph,
)
from elvolabs.config import MAX_UPLOAD_MB
from elvolabs.database import get_db
from elvolabs.models import CareerRun, User
from elvolabs.security import get_current_user
from elvolabs.subscriptions import get_entitlement_snapshot, require_product_entitlement

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/career", tags=["ElvoCareer"])

PRODUCT = "elvocareer"


class CareerRunBody(BaseModel):
    section: str = Field(min_length=2, max_length=40)
    prompt: str = Field(default="", max_length=8000)
    resume_text: str = Field(default="", max_length=120000)
    job_description: str = Field(default="", max_length=60000)
    job_query: str = Field(default="", max_length=200)
    geo: str = Field(default="", max_length=120)
    target_career: str = Field(default="", max_length=200)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _check_monthly_quota(db: Session, user_id: int, entitlement: dict[str, Any]) -> None:
    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = (
        db.query(CareerRun)
        .filter(CareerRun.user_id == user_id, CareerRun.created_at >= month_start)
        .count()
    )
    limit = int((entitlement.get("limits") or {}).get("runs_per_month") or 0)
    if limit and used >= limit:
        raise HTTPException(
            status_code=429,
            detail=f"You have reached your ElvoCareer {entitlement['tier']} monthly agent limit ({limit} runs).",
        )


def _record_run(
    db: Session,
    user_id: int,
    section: str,
    agents: list[str],
    prompt: str,
    inputs: dict[str, Any],
    output: dict[str, Any],
    duration_ms: int,
    status: str = "completed",
    error_message: str = "",
) -> CareerRun:
    run = CareerRun(
        user_id=user_id,
        section=section,
        agents_json=json.dumps(agents),
        prompt=prompt[:8000],
        inputs_json=json.dumps(inputs, default=str)[:20000],
        output_json=json.dumps(output, default=str)[:120000],
        status=status,
        error_message=error_message[:1000],
        duration_ms=duration_ms,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _build_state(body: CareerRunBody, chain: list[str]) -> dict[str, Any]:
    state: dict[str, Any] = {
        "input": (body.prompt or body.job_description or body.target_career or body.job_query or "").strip(),
        "resume_text": body.resume_text,
        "job_description": body.job_description,
        "job_query": body.job_query.strip(),
        "geo": body.geo.strip() or "anywhere",
        "target_career": body.target_career.strip(),
        "plan": list(chain),
        "completed": [],
        "next_agent": chain[0] if chain else "END",
    }
    for key in ALL_OUT_KEYS:
        state.setdefault(key, "")
    return state


def _collect_outputs(result: dict[str, Any]) -> dict[str, Any]:
    outputs = {key: result.get(key) or "" for key in ALL_OUT_KEYS}
    outputs["completed_agents"] = result.get("completed") or []
    return outputs


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@router.get("/status")
def career_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ent = get_entitlement_snapshot(db, user.id, PRODUCT)
    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    runs_this_month = (
        db.query(CareerRun)
        .filter(CareerRun.user_id == user.id, CareerRun.created_at >= month_start)
        .count()
    )
    runs = (
        db.query(CareerRun)
        .filter(CareerRun.user_id == user.id)
        .order_by(CareerRun.id.desc())
        .limit(20)
        .all()
    )
    return {
        "entitlement": ent,
        "agents": agent_catalog(),
        "sections": [
            {"id": sid, "label": SECTION_LABELS[sid], "min_tier": SECTION_MIN_TIER[sid], "agents": SECTION_CHAINS[sid]}
            for sid in SECTION_CHAINS
        ],
        "usage": {"runs_this_month": runs_this_month},
        "runs": [
            {
                "id": r.id,
                "section": r.section,
                "agents": json.loads(r.agents_json or "[]"),
                "prompt": r.prompt[:160],
                "status": r.status,
                "duration_ms": r.duration_ms,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in runs
        ],
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.full_name or user.business_name or user.email.split("@")[0],
        },
    }


# ---------------------------------------------------------------------------
# Run a workspace section through the real agent pipeline
# ---------------------------------------------------------------------------

@router.post("/run")
def career_run(body: CareerRunBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    section = body.section.strip().lower()
    if section not in SECTION_CHAINS:
        raise HTTPException(status_code=400, detail=f"Unknown section '{body.section}'.")

    min_tier = SECTION_MIN_TIER[section]
    ent = require_product_entitlement(db, user, PRODUCT, min_tier=min_tier, feature_label=SECTION_LABELS[section])
    _check_monthly_quota(db, user.id, ent)

    if not (body.prompt.strip() or body.resume_text.strip() or body.job_description.strip() or body.target_career.strip() or body.job_query.strip()):
        raise HTTPException(status_code=400, detail="Provide a prompt, resume text, job description, or target career.")

    chain = SECTION_CHAINS[section]
    state = _build_state(body, chain)
    inputs_summary = {
        "has_resume_text": bool(body.resume_text.strip()),
        "has_job_description": bool(body.job_description.strip()),
        "job_query": body.job_query.strip()[:120],
        "geo": body.geo.strip()[:60],
        "target_career": body.target_career.strip()[:120],
    }

    t0 = time.monotonic()
    try:
        result = get_graph().invoke(state)
    except Exception as exc:
        duration_ms = int((time.monotonic() - t0) * 1000)
        _record_run(db, user.id, section, chain, state["input"], inputs_summary, {}, duration_ms, status="failed", error_message=str(exc))
        logger.exception("ElvoCareer workflow error: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=f"ElvoCareer agents failed ({type(exc).__name__}). Please try again.")

    duration_ms = int((time.monotonic() - t0) * 1000)
    outputs = _collect_outputs(result)
    run = _record_run(db, user.id, section, chain, state["input"], inputs_summary, outputs, duration_ms)
    return {
        "run_id": run.id,
        "section": section,
        "label": SECTION_LABELS[section],
        "agents": chain,
        "duration_ms": duration_ms,
        "output": outputs,
    }


@router.get("/runs/{run_id}")
def career_run_detail(run_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = db.query(CareerRun).filter(CareerRun.id == run_id, CareerRun.user_id == user.id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")
    return {
        "id": run.id,
        "section": run.section,
        "label": SECTION_LABELS.get(run.section, run.section),
        "agents": json.loads(run.agents_json or "[]"),
        "prompt": run.prompt,
        "inputs": json.loads(run.inputs_json or "{}"),
        "output": json.loads(run.output_json or "{}"),
        "status": run.status,
        "error_message": run.error_message,
        "duration_ms": run.duration_ms,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


# ---------------------------------------------------------------------------
# Resume PDF upload -> extracted text (+ optional instant parse)
# ---------------------------------------------------------------------------

@router.post("/resume/parse", status_code=201)
async def parse_resume_pdf(
    file: UploadFile = File(...),
    parse: bool = Form("true"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ent = require_product_entitlement(db, user, PRODUCT, min_tier="Basic", feature_label="Resume Intelligence")
    _check_monthly_quota(db, user.id, ent)

    filename = (file.filename or "resume.pdf").strip()
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF resume files are supported.")

    raw = await file.read((MAX_UPLOAD_MB * 1024 * 1024) + 1)
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Resume PDF must be under {MAX_UPLOAD_MB} MB.")
    if not raw.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="This file is not a valid PDF document.")

    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw))
        pages = [page.extract_text() or "" for page in reader.pages[:40]]
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Could not read PDF text: {str(exc)[:200]}")

    resume_text = "\n\n".join(p for p in pages if p.strip()).strip()
    if len(resume_text) < 40:
        raise HTTPException(status_code=422, detail="No readable text found in this PDF (it may be a scanned image). Try pasting your resume text instead.")

    result: dict[str, Any] = {
        "filename": filename[:255],
        "chars": len(resume_text),
        "resume_text": resume_text[:120000],
        "output": {},
        "run_id": None,
    }

    if parse.lower() in {"1", "true", "yes"}:
        body = CareerRunBody(
            section="resume_intelligence",
            prompt="Parse and structure this resume.",
            resume_text=resume_text[:120000],
        )
        chain = SECTION_CHAINS["resume_intelligence"]
        t0 = time.monotonic()
        try:
            graph_result = get_graph().invoke(_build_state(body, chain))
        except Exception as exc:
            duration_ms = int((time.monotonic() - t0) * 1000)
            _record_run(db, user.id, "resume_intelligence", chain, body.prompt, {"source": "pdf_upload"}, {}, duration_ms, status="failed", error_message=str(exc))
            raise HTTPException(status_code=502, detail=f"Resume parsing agent failed ({type(exc).__name__}).")
        duration_ms = int((time.monotonic() - t0) * 1000)
        outputs = _collect_outputs(graph_result)
        run = _record_run(db, user.id, "resume_intelligence", chain, body.prompt, {"source": "pdf_upload", "filename": filename[:255]}, outputs, duration_ms)
        result["run_id"] = run.id
        result["output"] = outputs

    return result
