"""REST API router for ScholarOS (/api/scholaros/*) with central auth & independent ScholarOS tier enforcement."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from elvolabs.config import MAX_UPLOAD_MB, SCHOLAR_UPLOAD_DIR
from elvolabs.database import get_db
from elvolabs.models import ScholarDocument, ScholarRun, User
from elvolabs.scholaros.agents_service import describe_agents, get_graph
from elvolabs.scholaros.engine import delete_scholar_vectors, ingest_scholar_pdf
from elvolabs.security import get_current_user
from elvolabs.subscriptions import get_entitlement_snapshot, require_product_entitlement

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/scholaros", tags=["ScholarOS"])


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------

class AcademicAnalyzeBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=6000)
    student_results: dict[str, Any] = Field(default_factory=dict)
    student_answers: list[Any] = Field(default_factory=list)


class LearningRunBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=6000)
    mode: str = Field(default="auto", pattern="^(auto|0|1|2|3|4)$")
    practice_out: str = Field(default="", max_length=20000)
    student_answers: dict[str, Any] = Field(default_factory=dict)


class ProgressPlanBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=6000)
    student_data: dict[str, Any] = Field(default_factory=dict)


class ResearchDiscoverBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)


class ResearchManageBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=6000)
    mode: str = Field(default="auto", pattern="^(auto|1|2|3|4|5|6|7)$")


class OrchestrateBody(BaseModel):
    prompt: str = Field(min_length=3, max_length=6000)
    student_results: dict[str, Any] = Field(default_factory=dict)
    student_answers: Any = None
    student_data: dict[str, Any] = Field(default_factory=dict)
    practice_out: str = Field(default="", max_length=20000)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _check_monthly_run_quota(db: Session, user_id: int, entitlement: dict[str, Any]) -> int:
    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = (
        db.query(ScholarRun)
        .filter(ScholarRun.user_id == user_id, ScholarRun.created_at >= month_start)
        .count()
    )
    limit = int((entitlement.get("limits") or {}).get("runs_per_month") or 0)
    if limit and used >= limit:
        raise HTTPException(
            status_code=429,
            detail=f"You have reached your ScholarOS {entitlement['tier']} monthly workflow limit ({limit} runs).",
        )
    return used


def _record_run(
    db: Session,
    user_id: int,
    department: str,
    mode: str,
    prompt: str,
    inputs: dict[str, Any],
    output: dict[str, Any],
    sources: list[Any],
    duration_ms: int,
    status: str = "completed",
    error_message: str = "",
) -> ScholarRun:
    run = ScholarRun(
        user_id=user_id,
        department=department,
        mode=mode,
        prompt=prompt[:6000],
        inputs_json=json.dumps(inputs, default=str)[:20000],
        output_json=json.dumps(output, default=str)[:80000],
        sources_json=json.dumps(sources, default=str)[:20000],
        status=status,
        error_message=error_message[:1000],
        duration_ms=duration_ms,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _handle_agent_error(exc: Exception) -> HTTPException:
    if isinstance(exc, RuntimeError):
        return HTTPException(status_code=503, detail=str(exc))
    logger.exception("ScholarOS workflow error: %s", type(exc).__name__)
    return HTTPException(status_code=502, detail=f"ScholarOS workflow failed ({type(exc).__name__}). Please try again.")


# ---------------------------------------------------------------------------
# Status & Documents
# ---------------------------------------------------------------------------

@router.get("/status")
def scholar_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ent = get_entitlement_snapshot(db, user.id, "scholaros")
    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    runs_this_month = (
        db.query(ScholarRun)
        .filter(ScholarRun.user_id == user.id, ScholarRun.created_at >= month_start)
        .count()
    )
    docs = db.query(ScholarDocument).filter(ScholarDocument.user_id == user.id).all()
    counts = {"syllabus": 0, "exam": 0, "research": 0}
    for d in docs:
        if d.doc_type in counts:
            counts[d.doc_type] += 1
    return {
        "entitlement": ent,
        "agents": describe_agents(),
        "usage": {
            "documents": len(docs),
            "documents_by_type": counts,
            "runs_this_month": runs_this_month,
        },
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.full_name or user.business_name or user.email.split("@")[0],
        },
    }


@router.get("/documents")
def list_documents(
    doc_type: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_product_entitlement(db, user, "scholaros")
    q = db.query(ScholarDocument).filter(ScholarDocument.user_id == user.id)
    if doc_type in {"syllabus", "exam", "research"}:
        q = q.filter(ScholarDocument.doc_type == doc_type)
    rows = q.order_by(ScholarDocument.id.desc()).all()
    return {
        "documents": [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "filename": d.filename,
                "title": d.title,
                "subject": d.subject,
                "page_count": d.page_count,
                "chunk_count": d.chunk_count,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in rows
        ]
    }


@router.post("/documents/upload", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    doc_type: str = Form("syllabus"),
    subject: str = Form(""),
    title: str = Form(""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc_type = doc_type.strip().lower()
    if doc_type not in {"syllabus", "exam", "research"}:
        raise HTTPException(status_code=400, detail="doc_type must be syllabus, exam, or research.")

    min_tier = "Max" if doc_type == "research" else "Basic"
    ent = require_product_entitlement(
        db, user, "scholaros", min_tier=min_tier,
        feature_label="ResearchDB uploads" if doc_type == "research" else "Document uploads",
    )

    filename = Path(file.filename or "document.pdf").name
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    limits = ent.get("limits") or {}
    max_mb = min(MAX_UPLOAD_MB, int(limits.get("upload_mb") or 15))
    raw = await file.read((max_mb * 1024 * 1024) + 1)
    if len(raw) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Your ScholarOS {ent['tier']} plan allows PDFs up to {max_mb} MB.")
    if not raw.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="This file is not a valid PDF document.")

    max_docs = int(limits.get("documents") or 10)
    current_docs = db.query(ScholarDocument).filter(ScholarDocument.user_id == user.id).count()
    if current_docs >= max_docs:
        raise HTTPException(status_code=403, detail=f"Your ScholarOS {ent['tier']} plan allows up to {max_docs} documents.")

    digest = hashlib.sha256(raw).hexdigest()
    dup = (
        db.query(ScholarDocument)
        .filter(ScholarDocument.user_id == user.id, ScholarDocument.doc_type == doc_type, ScholarDocument.sha256 == digest)
        .first()
    )
    if dup:
        raise HTTPException(status_code=409, detail=f"This file is already uploaded as '{dup.filename}' in {doc_type}.")

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[:140] or "doc.pdf"
    folder = SCHOLAR_UPLOAD_DIR / f"user_{user.id}" / doc_type
    folder.mkdir(parents=True, exist_ok=True)
    stored_path = folder / f"{secrets.token_hex(8)}_{safe_name}"
    stored_path.write_bytes(raw)

    try:
        stats = ingest_scholar_pdf(user.id, doc_type, stored_path, filename, subject=subject.strip()[:120])
    except Exception as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Could not index PDF: {str(exc)[:300]}")

    doc = ScholarDocument(
        user_id=user.id,
        doc_type=doc_type,
        filename=filename,
        title=title.strip()[:255] or filename,
        subject=subject.strip()[:120],
        stored_path=str(stored_path),
        sha256=digest,
        page_count=stats["pages"],
        chunk_count=stats["chunks"],
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return {
        "message": f"PDF indexed into your private {doc_type.title()} vault.",
        "document": {
            "id": doc.id,
            "doc_type": doc.doc_type,
            "filename": doc.filename,
            "title": doc.title,
            "subject": doc.subject,
            "page_count": doc.page_count,
            "chunk_count": doc.chunk_count,
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
        },
    }


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_product_entitlement(db, user, "scholaros")
    doc = db.query(ScholarDocument).filter(ScholarDocument.id == doc_id, ScholarDocument.user_id == user.id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    delete_scholar_vectors(user.id, doc.doc_type, doc.filename)
    Path(doc.stored_path).unlink(missing_ok=True)
    db.delete(doc)
    db.commit()
    return {"message": "Document deleted from ScholarOS vault."}


# ---------------------------------------------------------------------------
# Department 1 — Academic Intelligence (Basic+)
# ---------------------------------------------------------------------------

@router.post("/academic/analyze")
def academic_analyze(body: AcademicAnalyzeBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ent = require_product_entitlement(db, user, "scholaros", min_tier="Basic", feature_label="Academic Intelligence")
    _check_monthly_run_quota(db, user.id, ent)

    t0 = time.monotonic()
    try:
        result = get_graph("academic").invoke({
            "user_id": user.id,
            "prompt": body.prompt.strip(),
            "student_results": body.student_results,
            "student_answers": body.student_answers,
        })
    except Exception as exc:
        raise _handle_agent_error(exc)

    duration_ms = int((time.monotonic() - t0) * 1000)
    outs = result.get("outs") or {}
    output = {
        "syllabus_analysis": outs.get("syll_out", ""),
        "exam_analysis": outs.get("exam_out", ""),
        "question_classification": result.get("class_out", ""),
        "academic_performance": result.get("academic_out", ""),
        "concept_weakness": result.get("concept_out", ""),
    }
    sources = result.get("sources") or []
    run = _record_run(
        db, user.id, "academic_intelligence", "full_pipeline", body.prompt.strip(),
        {"has_results": bool(body.student_results), "answers_count": len(body.student_answers)},
        output, sources, duration_ms,
    )
    return {"run_id": run.id, "department": "academic_intelligence", "duration_ms": duration_ms, "output": output, "sources": sources}


# ---------------------------------------------------------------------------
# Department 2 — Learning Intelligence (Basic for 1,3,4 | Pro for 0,2)
# ---------------------------------------------------------------------------

@router.post("/learning/run")
def learning_run(body: LearningRunBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    min_tier = "Pro" if body.mode in {"0", "2"} else "Basic"
    label = "Full Sequential Learning & Answer Evaluation" if body.mode in {"0", "2"} else "Learning Intelligence"
    ent = require_product_entitlement(db, user, "scholaros", min_tier=min_tier, feature_label=label)
    _check_monthly_run_quota(db, user.id, ent)

    t0 = time.monotonic()
    try:
        result = get_graph("learning").invoke({
            "user_id": user.id,
            "prompt": body.prompt.strip(),
            "mode": "" if body.mode == "auto" else body.mode,
            "practice_out": body.practice_out,
            "student_answers": body.student_answers,
        })
    except Exception as exc:
        raise _handle_agent_error(exc)

    duration_ms = int((time.monotonic() - t0) * 1000)
    selected_mode = str(result.get("selection_out") or body.mode)
    output = {
        "selected_mode": selected_mode,
        "practice": result.get("practice_out", ""),
        "answer_evaluation": result.get("answer_out", ""),
        "learning_recommendations": result.get("learn_out", ""),
        "revision_plan": result.get("revision_out", ""),
    }
    sources = result.get("sources") or []
    run = _record_run(
        db, user.id, "learning_intelligence", f"mode_{selected_mode}", body.prompt.strip(),
        {"requested_mode": body.mode, "has_answers": bool(body.student_answers)},
        output, sources, duration_ms,
    )
    return {"run_id": run.id, "department": "learning_intelligence", "selected_mode": selected_mode, "duration_ms": duration_ms, "output": output, "sources": sources}


# ---------------------------------------------------------------------------
# Department 3 — Academic Progress (Pro+)
# ---------------------------------------------------------------------------

@router.post("/progress/plan")
def progress_plan(body: ProgressPlanBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ent = require_product_entitlement(db, user, "scholaros", min_tier="Pro", feature_label="Academic Progress & Planning")
    _check_monthly_run_quota(db, user.id, ent)

    t0 = time.monotonic()
    try:
        result = get_graph("academic_progress").invoke({
            "user_id": user.id,
            "prompt": body.prompt.strip(),
            "student_data": body.student_data,
        })
    except Exception as exc:
        raise _handle_agent_error(exc)

    duration_ms = int((time.monotonic() - t0) * 1000)
    output = {
        "academic_analytics": result.get("analyst_out") or result.get("analytics_out") or "",
        "improvement_plan": result.get("plan_out", ""),
    }
    sources = result.get("sources") or []
    run = _record_run(
        db, user.id, "academic_progress", "analytics_and_plan", body.prompt.strip(),
        {"student_data": body.student_data}, output, sources, duration_ms,
    )
    return {"run_id": run.id, "department": "academic_progress", "duration_ms": duration_ms, "output": output, "sources": sources}


# ---------------------------------------------------------------------------
# Department 4 — Research Intelligence / OpenAlex 6-stage pipeline (Pro+)
# ---------------------------------------------------------------------------

@router.post("/research/discover")
def research_discover(body: ResearchDiscoverBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ent = require_product_entitlement(db, user, "scholaros", min_tier="Pro", feature_label="Research Intelligence (OpenAlex)")
    _check_monthly_run_quota(db, user.id, ent)

    t0 = time.monotonic()
    try:
        result = get_graph("research").invoke({"prompt": body.prompt.strip()})
    except Exception as exc:
        raise _handle_agent_error(exc)

    duration_ms = int((time.monotonic() - t0) * 1000)
    papers = result.get("retrieved_papers") or []
    # Explicitly separate retrieved research metadata from LLM-generated analysis!
    output = {
        "structured_query": result.get("structured", ""),
        "retrieval_source": "OpenAlex API",
        "retrieval_error": result.get("research_error") or None,
        "retrieved_papers": papers,
        "generated_analysis": {
            "literature_review": result.get("liter_out", ""),
            "research_gaps": result.get("gap_out", ""),
            "citations_apa_ieee": result.get("cit_out", ""),
            "research_proposal": result.get("final_out", ""),
        },
    }
    sources = [{"source": "OpenAlex API", "title": p["title"], "doi": p.get("doi"), "year": p.get("publication_year")} for p in papers]
    run = _record_run(
        db, user.id, "research_intelligence", "openalex_pipeline", body.prompt.strip(),
        {"structured_query": result.get("structured", "")}, output, sources, duration_ms,
    )
    return {"run_id": run.id, "department": "research_intelligence", "duration_ms": duration_ms, "output": output, "sources": sources}


# ---------------------------------------------------------------------------
# Department 5 — Research Management (Max)
# ---------------------------------------------------------------------------

@router.post("/research/manage")
def research_manage(body: ResearchManageBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ent = require_product_entitlement(db, user, "scholaros", min_tier="Max", feature_label="Research Management")
    _check_monthly_run_quota(db, user.id, ent)

    t0 = time.monotonic()
    try:
        result = get_graph("research_management").invoke({
            "user_id": user.id,
            "prompt": body.prompt.strip(),
            "mode": "" if body.mode == "auto" else body.mode,
        })
    except Exception as exc:
        raise _handle_agent_error(exc)

    duration_ms = int((time.monotonic() - t0) * 1000)
    combined = result.get("combined_out") or {}
    output = {
        "selected_mode": result.get("selection_out", body.mode),
        "research_knowledge": combined.get("research_out", ""),
        "research_progress": combined.get("progress_out", ""),
        "research_comparison": combined.get("comparison_out", ""),
    }
    sources = result.get("sources") or []
    run = _record_run(
        db, user.id, "research_management", f"mode_{output['selected_mode']}", body.prompt.strip(),
        {"requested_mode": body.mode}, output, sources, duration_ms,
    )
    return {"run_id": run.id, "department": "research_management", "duration_ms": duration_ms, "output": output, "sources": sources}


# ---------------------------------------------------------------------------
# Central Orchestrator (Max)
# ---------------------------------------------------------------------------

@router.post("/orchestrate")
def orchestrate(body: OrchestrateBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ent = require_product_entitlement(db, user, "scholaros", min_tier="Max", feature_label="Central Orchestrator")
    _check_monthly_run_quota(db, user.id, ent)

    t0 = time.monotonic()
    try:
        result = get_graph("central").invoke({
            "user_id": user.id,
            "prompt": body.prompt.strip(),
            "student_results": body.student_results,
            "student_answers": body.student_answers,
            "student_data": body.student_data,
            "practice_out": body.practice_out,
        })
    except Exception as exc:
        raise _handle_agent_error(exc)

    duration_ms = int((time.monotonic() - t0) * 1000)
    output = {
        "selected_departments": result.get("departments_out") or [],
        "department_outputs": result.get("outputs") or {},
    }
    run = _record_run(
        db, user.id, "central_orchestration", "auto_parallel", body.prompt.strip(),
        {"has_results": bool(body.student_results), "has_data": bool(body.student_data)},
        output, [], duration_ms,
    )
    return {"run_id": run.id, "department": "central_orchestration", "duration_ms": duration_ms, "output": output}


# ---------------------------------------------------------------------------
# Run history (strictly scoped to current user)
# ---------------------------------------------------------------------------

@router.get("/runs")
def list_runs(
    department: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_product_entitlement(db, user, "scholaros")
    q = db.query(ScholarRun).filter(ScholarRun.user_id == user.id)
    if department:
        q = q.filter(ScholarRun.department == department.strip())
    rows = q.order_by(ScholarRun.id.desc()).limit(40).all()
    return {
        "runs": [
            {
                "id": r.id,
                "department": r.department,
                "mode": r.mode,
                "prompt": r.prompt,
                "status": r.status,
                "duration_ms": r.duration_ms,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/runs/{run_id}")
def get_run(run_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_product_entitlement(db, user, "scholaros")
    r = db.query(ScholarRun).filter(ScholarRun.id == run_id, ScholarRun.user_id == user.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    return {
        "id": r.id,
        "department": r.department,
        "mode": r.mode,
        "prompt": r.prompt,
        "inputs": json.loads(r.inputs_json or "{}"),
        "output": json.loads(r.output_json or "{}"),
        "sources": json.loads(r.sources_json or "[]"),
        "status": r.status,
        "duration_ms": r.duration_ms,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }
