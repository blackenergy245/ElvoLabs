"""Independent subscription & entitlement engine for CarbonOS, ScholarOS and ElvoCareer.

Business Model:
  - CarbonOS Basic: FREE FOREVER — instant self-service activation by any authenticated user.
  - ScholarOS Basic: FREE FOREVER — instant self-service activation by any authenticated user.
  - Paid Tiers (CarbonOS Pro/Business, ScholarOS Pro/Max): activated ONLY after verified payment webhook
    confirmation (or authorized administrator action via /hidden-admin).
  - Completely independent per product. Zero WhatsApp dependency.
"""
from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from elvolabs.config import (
    CARBON_BUSINESS_PRICE,
    CARBON_BUSINESS_PRICE_PKR,
    CARBON_PRO_PRICE,
    CARBON_PRO_PRICE_PKR,
    CAREER_MAX_PRICE,
    CAREER_MAX_PRICE_PKR,
    CAREER_PRO_PRICE,
    CAREER_PRO_PRICE_PKR,
    DEFAULT_SUBSCRIPTION_DAYS,
    SCHOLAR_MAX_PRICE,
    SCHOLAR_MAX_PRICE_PKR,
    SCHOLAR_PRO_PRICE,
    SCHOLAR_PRO_PRICE_PKR,
)
from elvolabs.models import (
    AdminAuditLog,
    PaymentOrder,
    ProductEntitlement,
    ProductSubscription,
    SubscriptionHistory,
    User,
)

logger = logging.getLogger(__name__)

PRODUCT_TIERS: dict[str, list[str]] = {
    "carbonos": ["Basic", "Pro", "Business"],
    "scholaros": ["Basic", "Pro", "Max"],
    "elvocareer": ["Basic", "Pro", "Max"],
}

TIER_RANKS: dict[str, dict[str, int]] = {
    "carbonos": {"Basic": 1, "Pro": 2, "Business": 3},
    "scholaros": {"Basic": 1, "Pro": 2, "Max": 3},
    "elvocareer": {"Basic": 1, "Pro": 2, "Max": 3},
}

PRODUCT_CATALOG: dict[str, dict[str, Any]] = {
    "carbonos": {
        "id": "carbonos",
        "name": "CarbonOS",
        "hub": "business",
        "category": "Business Intelligence & Knowledge RAG",
        "tagline": "The intelligence layer for your whole business.",
        "description": (
            "Multi-tenant AI workspace powered by private Chroma RAG indexes, all-MiniLM-L6-v2 embeddings, "
            "Groq/Mistral/Gemini failover, Tavily research, and Resend executive report delivery."
        ),
        "launch_path": "/carbonos",
        "tiers": {
            "Basic": {
                "price_display": "Free Forever",
                "price_pkr": 0,
                "is_free": True,
                "billing_cycle": "forever",
                "summary": "Core private RAG knowledge base and department-routed Q&A — free forever.",
                "limits": {
                    "queries_per_month": 20,
                    "documents": 3,
                    "upload_mb": 10,
                    "external_research": False,
                },
                "features": [
                    "Private per-tenant PDF knowledge base (up to 3 documents, 10 MB each)",
                    "Cited RAG answers with page-level sources (20 queries / month)",
                    "Automatic department routing (Finance, Sales, Strategy, Operations, General)",
                    "Full conversation & query history",
                ],
                "limitations": [
                    "External Tavily web research requires Pro or Business",
                    "Financial, Risk & Strategic Advisor suites require Business",
                ],
            },
            "Pro": {
                "price_display": CARBON_PRO_PRICE,
                "price_pkr": CARBON_PRO_PRICE_PKR,
                "is_free": False,
                "billing_cycle": "monthly",
                "summary": "Expanded RAG workspace with live web research & competitive intelligence.",
                "limits": {
                    "queries_per_month": 500,
                    "documents": 50,
                    "upload_mb": 25,
                    "external_research": True,
                },
                "features": [
                    "Everything in Basic (50 documents, 25 MB each, 500 queries / month)",
                    "External web research powered by Tavily",
                    "Competitor Intelligence watchlist & SWOT matrix",
                    "Market Research & feasibility discovery",
                    "Emailed research reports via Resend",
                ],
                "limitations": [
                    "Financial, Risk, Performance & Executive Report suites require Business",
                ],
            },
            "Business": {
                "price_display": CARBON_BUSINESS_PRICE,
                "price_pkr": CARBON_BUSINESS_PRICE_PKR,
                "is_free": False,
                "billing_cycle": "monthly",
                "summary": "Full executive intelligence suite with deterministic finance & AI advisor.",
                "limits": {
                    "queries_per_month": 3000,
                    "documents": 250,
                    "upload_mb": 50,
                    "external_research": True,
                },
                "features": [
                    "Everything in Pro (250 documents, 50 MB each, 3,000 queries / month)",
                    "Financial Intelligence with deterministic Python margin & CSV import",
                    "Risk Intelligence & scenario modeling",
                    "Business Performance Analytics & KPI delta tracking",
                    "Customer & Consumer Feedback Intelligence",
                    "Executive Intelligence Reports & cross-module AI Strategic Advisor",
                ],
                "limitations": [],
            },
        },
        "documentation": [
            {
                "title": "Getting Started with CarbonOS",
                "content": (
                    "Upload internal PDFs (SOPs, contracts, reports, policies) into your isolated Knowledge Base. "
                    "CarbonOS splits each PDF into 900-character overlapping chunks, embeds them with "
                    "sentence-transformers/all-MiniLM-L6-v2, and stores them in your private Chroma vector index."
                ),
            },
            {
                "title": "Multi-Tenant Isolation & Security",
                "content": (
                    "Every account receives an isolated vector directory (carbon_user_<id>) and strictly scoped "
                    "SQL queries. No user can access another tenant's documents, analytics, or query history."
                ),
            },
            {
                "title": "Intelligence Modules (Pro & Business)",
                "content": (
                    "Pro unlocks Tavily web research, Competitor Intelligence, Market Research, and emailed Resend reports. "
                    "Business unlocks Financial Snapshots & CSV import, Risk Scenarios, Business Metrics, Customer Insights, "
                    "Executive Reports, and the unified AI Strategic Advisor."
                ),
            },
            {
                "title": "LLM Failover & Citations",
                "content": (
                    "CarbonOS supports Groq, Mistral, and Gemini failover. All answers prioritize your internal PDFs "
                    "with inline [filename, page N] citations, while financial calculations are computed deterministically in Python."
                ),
            },
        ],
    },
    "scholaros": {
        "id": "scholaros",
        "name": "ScholarOS",
        "hub": "students",
        "category": "Academic, Learning & Research Intelligence",
        "tagline": "Multi-agent intelligence for students, educators, and researchers.",
        "description": (
            "LangGraph multi-agent academic platform connecting SyllabusDB, ExamDB, and ResearchDB with "
            "Groq inference, all-MiniLM-L6-v2 embeddings, and live OpenAlex academic literature discovery."
        ),
        "launch_path": "/scholaros",
        "tiers": {
            "Basic": {
                "price_display": "Free Forever",
                "price_pkr": 0,
                "is_free": True,
                "billing_cycle": "forever",
                "summary": "Core Academic Intelligence and guided practice & revision workflows — free forever.",
                "limits": {
                    "runs_per_month": 40,
                    "documents": 10,
                    "upload_mb": 15,
                    "academic_intelligence": True,
                    "learning_basic": True,
                    "learning_eval_and_all": False,
                    "academic_progress": False,
                    "research_discovery": False,
                    "research_management": False,
                    "central_orchestrator": False,
                },
                "features": [
                    "Private SyllabusDB & ExamDB PDF vaults (up to 10 documents)",
                    "Academic Intelligence pipeline (Syllabus + Exam → Classification → Performance → Concept Weakness)",
                    "Learning Intelligence: Practice (1), Recommendations (3), Revision Timetable (4)",
                    "Structured run history (40 workflow runs / month)",
                ],
                "limitations": [
                    "Answer evaluation (2), sequential mode (0) & OpenAlex research require Pro or Max",
                    "ResearchDB vault & Central Orchestrator require Max",
                ],
            },
            "Pro": {
                "price_display": SCHOLAR_PRO_PRICE,
                "price_pkr": SCHOLAR_PRO_PRICE_PKR,
                "is_free": False,
                "billing_cycle": "monthly",
                "summary": "Full learning evaluation, academic planning, and OpenAlex research discovery.",
                "limits": {
                    "runs_per_month": 200,
                    "documents": 50,
                    "upload_mb": 25,
                    "academic_intelligence": True,
                    "learning_basic": True,
                    "learning_eval_and_all": True,
                    "academic_progress": True,
                    "research_discovery": True,
                    "research_management": False,
                    "central_orchestrator": False,
                },
                "features": [
                    "Everything in Basic (50 documents, 200 runs / month)",
                    "Learning Intelligence: Practice with answer evaluation (2) & Full sequential mode (0)",
                    "Academic Progress department (Exam Analytics + Personalized Study Planning)",
                    "Research Intelligence 6-stage OpenAlex pipeline (Structuring → Discovery → Literature → Gaps → APA/IEEE Citations → Proposal)",
                ],
                "limitations": [
                    "ResearchDB vault, Paper Comparison & Central Orchestrator require Max",
                ],
            },
            "Max": {
                "price_display": SCHOLAR_MAX_PRICE,
                "price_pkr": SCHOLAR_MAX_PRICE_PKR,
                "is_free": False,
                "billing_cycle": "monthly",
                "summary": "Complete ScholarOS suite with Research Management & Central Orchestrator.",
                "limits": {
                    "runs_per_month": 1000,
                    "documents": 200,
                    "upload_mb": 50,
                    "academic_intelligence": True,
                    "learning_basic": True,
                    "learning_eval_and_all": True,
                    "academic_progress": True,
                    "research_discovery": True,
                    "research_management": True,
                    "central_orchestrator": True,
                },
                "features": [
                    "Everything in Pro (200 documents, 1,000 runs / month)",
                    "ResearchDB private research-paper vault",
                    "Research Management agent (Knowledge retrieval, Progress tracking, Paper comparison)",
                    "Central Orchestration Agent (parallel multi-department LangGraph routing)",
                    "Priority capacity & extended workflow archive",
                ],
                "limitations": [],
            },
        },
        "documentation": [
            {
                "title": "Academic Department Workflow",
                "content": (
                    "Upload syllabi into SyllabusDB and past papers into ExamDB. The LangGraph Academic Intelligence "
                    "pipeline runs Syllabus + Exam extraction in parallel, classifies every question by Bloom's taxonomy "
                    "and difficulty, evaluates actual student results you submit, and diagnoses concept weaknesses from your answers."
                ),
            },
            {
                "title": "Learning Intelligence Modes (0–4)",
                "content": (
                    "Choose the exact mode you need: 0 = Full Sequential Pipeline (Practice → Evaluation → Learning → Revision), "
                    "1 = Practice Questions, 2 = Practice Answer Evaluation, 3 = Learning Recommendations, 4 = Revision Timetable."
                ),
            },
            {
                "title": "Research Intelligence & OpenAlex",
                "content": (
                    "Enter any research interest. ScholarOS structures an academic search query, retrieves real metadata "
                    "from the OpenAlex API (never fabricated references), then separates retrieved papers from generated "
                    "literature analysis, research gaps, APA 7th / IEEE citations, and structured proposals."
                ),
            },
            {
                "title": "Research Management & Central Orchestration (Max)",
                "content": (
                    "Max unlocks the private ResearchDB vector vault for querying saved papers, tracking research milestones, "
                    "comparing papers side-by-side, and running the Central Orchestration Agent to route complex prompts "
                    "across multiple departments in parallel."
                ),
            },
        ],
    },
    "elvocareer": {
        "id": "elvocareer",
        "name": "ElvoCareer",
        "hub": "general",
        "category": "Career Intelligence & Development",
        "tagline": "Your career, analyzed by a team of AI specialists.",
        "description": (
            "Multi-agent LangGraph career intelligence platform: structured career profiles, skills-gap analysis, "
            "resume parsing & building, ATS scoring, job-description analysis, live job matching, cover letters, "
            "interview preparation, career roadmaps, occupation research, and portfolio generation."
        ),
        "launch_path": "/elvocareer",
        "tiers": {
            "Basic": {
                "price_display": "Free Forever",
                "price_pkr": 0,
                "is_free": True,
                "billing_cycle": "forever",
                "summary": "Core career intelligence: profile, skills gap, resume parsing & building, ATS & job-description analysis — free forever.",
                "limits": {
                    "runs_per_month": 30,
                    "job_matching": False,
                    "outreach_tools": False,
                },
                "features": [
                    "Career Profile Agent — structured profile extraction from your information",
                    "Skills Gap Analyzer — compare your skills against any target role",
                    "Resume Intelligence — parse an uploaded resume PDF into structured data",
                    "Resume Builder — ATS-friendly resume drafted from your real profile",
                    "ATS Analyzer — compatibility score & keyword gaps vs a job description",
                    "Job Description Analyzer — extract requirements, keywords & red flags",
                    "30 agent runs per month",
                ],
                "limitations": [
                    "Live job matching, cover letters, interview prep, roadmaps, research & portfolio require Pro",
                ],
            },
            "Pro": {
                "price_display": CAREER_PRO_PRICE,
                "price_pkr": CAREER_PRO_PRICE_PKR,
                "is_free": False,
                "billing_cycle": "monthly",
                "summary": "The complete career suite: live job matching, outreach, interview prep, roadmaps & portfolio.",
                "limits": {
                    "runs_per_month": 300,
                    "job_matching": True,
                    "outreach_tools": True,
                },
                "features": [
                    "Everything in Basic (300 agent runs / month)",
                    "Job Matching Agent — real listings ranked against your profile",
                    "Cover Letter Agent — tailored letters for any job description",
                    "Interview Preparation Agent — technical, behavioral & scenario questions",
                    "Career Roadmap Agent — staged development plan with milestones",
                    "Career Research Agent — occupation reports from live career data",
                    "Portfolio Builder Agent — publish-ready portfolio in Markdown",
                ],
                "limitations": [],
            },
            "Max": {
                "price_display": CAREER_MAX_PRICE,
                "price_pkr": CAREER_MAX_PRICE_PKR,
                "is_free": False,
                "billing_cycle": "monthly",
                "summary": "Maximum career leverage: highest agent quota for ambitious job searches and career pivots.",
                "limits": {
                    "runs_per_month": 1000,
                    "job_matching": True,
                    "outreach_tools": True,
                },
                "features": [
                    "Everything in Pro (1,000 agent runs / month)",
                    "Priority agent queue during peak hours",
                    "Unlimited saved resume versions & comparison runs",
                    "Dedicated career strategist report each month",
                ],
                "limitations": [],
            },
        },
        "documentation": [
            {
                "title": "How ElvoCareer works",
                "content": (
                    "ElvoCareer is a LangGraph multi-agent system. A supervisor reads your request, selects only the "
                    "specialist agents needed, and runs them in dependency order — profile first, then analysis, "
                    "then generation. Every agent works only from information you provide; nothing is fabricated."
                ),
            },
            {
                "title": "Resume upload",
                "content": (
                    "Upload a PDF resume or paste your details. The Resume Intelligence agent extracts structured "
                    "sections (education, skills, experience, projects) which downstream agents reuse so your "
                    "resume, cover letter and portfolio stay consistent."
                ),
            },
            {
                "title": "Plans",
                "content": (
                    "Basic is Free Forever and covers the six analysis agents. Pro unlocks the six outreach & "
                    "planning agents (job matching, cover letters, interview prep, roadmap, research, portfolio)."
                ),
            },
        ],
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def ensure_user_entitlements(db: Session, user_id: int) -> dict[str, ProductEntitlement]:
    existing = {
        e.product: e
        for e in db.query(ProductEntitlement).filter(ProductEntitlement.user_id == user_id).all()
    }
    created = False
    for product in ("carbonos", "scholaros", "elvocareer"):
        if product not in existing:
            ent = ProductEntitlement(
                user_id=user_id,
                product=product,
                tier=None,
                status="inactive",
                features_json="[]",
                limits_json="{}",
            )
            db.add(ent)
            existing[product] = ent
            created = True
    if created:
        db.commit()
        for ent in existing.values():
            db.refresh(ent)
    return existing


def reconcile_entitlement(db: Session, ent: ProductEntitlement) -> ProductEntitlement:
    """Force-expire paid entitlements whose expires_at has passed. Free Forever Basic has expires_at=None."""
    now = datetime.now(timezone.utc)
    exp = _as_utc(ent.expires_at)
    if ent.status == "active" and exp is not None and exp < now:
        prev_tier = ent.tier
        ent.status = "expired"
        db.add(
            SubscriptionHistory(
                user_id=ent.user_id,
                product=ent.product,
                previous_tier=prev_tier,
                new_tier=prev_tier,
                previous_status="active",
                new_status="expired",
                action="expired",
                notes="Automatically expired on access check.",
            )
        )
        active_subs = (
            db.query(ProductSubscription)
            .filter(
                ProductSubscription.user_id == ent.user_id,
                ProductSubscription.product == ent.product,
                ProductSubscription.status == "active",
            )
            .all()
        )
        for s in active_subs:
            s_exp = _as_utc(s.expires_at)
            if s_exp is not None and s_exp < now:
                s.status = "expired"
        db.commit()
        if ent.product == "carbonos":
            user = db.query(User).filter(User.id == ent.user_id).first()
            if user:
                sync_carbonos_user_plan(user, ent)
    return ent


def expire_all_stale_subscriptions(db: Session) -> int:
    now = datetime.now(timezone.utc)
    ents = (
        db.query(ProductEntitlement)
        .filter(ProductEntitlement.status == "active", ProductEntitlement.expires_at.isnot(None))
        .all()
    )
    count = 0
    for ent in ents:
        exp = _as_utc(ent.expires_at)
        if exp is not None and exp < now:
            reconcile_entitlement(db, ent)
            count += 1
    return count


def get_entitlement_snapshot(db: Session, user_id: int, product: str) -> dict[str, Any]:
    ents = ensure_user_entitlements(db, user_id)
    ent = reconcile_entitlement(db, ents[product])
    is_active = ent.status == "active" and ent.tier in PRODUCT_TIERS[product]
    tier_info = PRODUCT_CATALOG[product]["tiers"].get(ent.tier) if (is_active and ent.tier) else None
    exp = _as_utc(ent.expires_at)
    is_lifetime = is_active and exp is None
    days_remaining = None
    if is_active and exp:
        days_remaining = max(0, (exp - datetime.now(timezone.utc)).days)
    return {
        "product": product,
        "product_name": PRODUCT_CATALOG[product]["name"],
        "tier": ent.tier if is_active else None,
        "last_tier": ent.tier,
        "status": ent.status,
        "is_active": is_active,
        "is_free_forever": is_active and ent.tier == "Basic" and is_lifetime,
        "is_lifetime": is_lifetime,
        "billing_cycle": ("forever" if is_lifetime else "monthly") if is_active else "none",
        "price_display": tier_info["price_display"] if tier_info else None,
        "cancel_at_period_end": bool(ent.cancel_at_period_end) if is_active else False,
        "cancelled_at": _as_utc(ent.cancelled_at).isoformat() if ent.cancelled_at else None,
        "renews_at": (exp.isoformat() if (is_active and exp and not ent.cancel_at_period_end) else None),
        "started_at": _as_utc(ent.started_at).isoformat() if ent.started_at else None,
        "expires_at": exp.isoformat() if exp else None,
        "days_remaining": days_remaining,
        "revoked_at": _as_utc(ent.revoked_at).isoformat() if ent.revoked_at else None,
        "limits": tier_info["limits"] if tier_info else {},
        "features": tier_info["features"] if tier_info else [],
    }


def require_product_entitlement(
    db: Session,
    user: User,
    product: str,
    min_tier: Optional[str] = None,
    feature_label: Optional[str] = None,
) -> dict[str, Any]:
    snap = get_entitlement_snapshot(db, user.id, product)
    product_name = PRODUCT_CATALOG[product]["name"]
    if not snap["is_active"] or not snap["tier"]:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Active {product_name} entitlement required. "
                f"Activate {product_name} Basic (Free Forever) instantly from your ElvoLabs marketplace dashboard."
            ),
        )
    if min_tier:
        have_rank = TIER_RANKS[product].get(snap["tier"], 0)
        need_rank = TIER_RANKS[product].get(min_tier, 99)
        if have_rank < need_rank:
            label = feature_label or "This feature"
            raise HTTPException(
                status_code=403,
                detail=f"{label} requires {product_name} {min_tier} tier or higher (current tier: {snap['tier']}).",
            )
    return snap


# ---------------------------------------------------------------------------
# Instant Free Forever Basic Activation (zero admin/payment needed)
# ---------------------------------------------------------------------------

def activate_free_basic_subscription(db: Session, user: User, product: str) -> dict[str, Any]:
    product = product.lower().strip()
    if product not in PRODUCT_TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid product. Use one of: {', '.join(PRODUCT_TIERS)}.")

    ents = ensure_user_entitlements(db, user.id)
    ent = reconcile_entitlement(db, ents[product])

    # Never downgrade an active paid tier automatically!
    if ent.status == "active" and ent.tier in PRODUCT_TIERS[product] and TIER_RANKS[product].get(ent.tier, 0) > 1:
        raise HTTPException(
            status_code=409,
            detail=f"You already have an active {PRODUCT_CATALOG[product]['name']} {ent.tier} subscription.",
        )
    if ent.status == "active" and ent.tier == "Basic":
        return {
            "message": f"{PRODUCT_CATALOG[product]['name']} Basic (Free Forever) is already active.",
            "already_active": True,
            "entitlement": get_entitlement_snapshot(db, user.id, product),
        }

    now = datetime.now(timezone.utc)
    prev_tier = ent.tier
    prev_status = ent.status
    ref = f"free_{product}_{user.id}_{secrets.token_hex(6)}"
    tier_info = PRODUCT_CATALOG[product]["tiers"]["Basic"]

    prior_active = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == user.id,
            ProductSubscription.product == product,
            ProductSubscription.status == "active",
        )
        .all()
    )
    for ps in prior_active:
        ps.status = "superseded"

    db.add(
        ProductSubscription(
            reference=ref,
            user_id=user.id,
            product=product,
            tier="Basic",
            status="active",
            duration_days=0,
            started_at=now,
            expires_at=None,  # FREE FOREVER
            notes="Instant self-service Free Forever Basic activation.",
        )
    )

    ent.tier = "Basic"
    ent.status = "active"
    ent.started_at = now
    ent.expires_at = None  # FREE FOREVER
    ent.billing_cycle = "forever"
    ent.cancel_at_period_end = False
    ent.cancelled_at = None
    ent.revoked_at = None
    ent.features_json = json.dumps(tier_info["features"])
    ent.limits_json = json.dumps(tier_info["limits"])

    db.add(
        SubscriptionHistory(
            user_id=user.id,
            product=product,
            previous_tier=prev_tier,
            new_tier="Basic",
            previous_status=prev_status,
            new_status="active",
            action="free_activated",
            duration_days=None,
            actor_id=user.id,
            notes="Instant Free Forever Basic plan activated.",
        )
    )
    db.commit()
    db.refresh(ent)

    if product == "carbonos":
        ensure_carbonos_user_mapping(db, user)
        sync_carbonos_user_plan(user, ent)

    return {
        "message": f"{PRODUCT_CATALOG[product]['name']} Basic is now active — Free Forever!",
        "already_active": False,
        "reference": ref,
        "entitlement": get_entitlement_snapshot(db, user.id, product),
    }


# ---------------------------------------------------------------------------
# Verified Payment Activation (ONLY called after verified webhook!)
# ---------------------------------------------------------------------------

def activate_paid_from_verified_payment(db: Session, order: PaymentOrder, event_id: str = "") -> dict[str, Any]:
    user = db.query(User).filter(User.id == order.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User for payment order not found.")

    now = datetime.now(timezone.utc)
    duration_days = DEFAULT_SUBSCRIPTION_DAYS
    expires = now + timedelta(days=duration_days)
    ents = ensure_user_entitlements(db, user.id)
    ent = ents[order.product]
    prev_tier = ent.tier
    prev_status = ent.status

    order.status = "paid"
    order.paid_at = now
    order.webhook_event_id = event_id[:155]

    prior_active = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == user.id,
            ProductSubscription.product == order.product,
            ProductSubscription.status == "active",
        )
        .all()
    )
    for ps in prior_active:
        ps.status = "superseded"

    sub_ref = f"pay_{order.product}_{user.id}_{secrets.token_hex(6)}"
    db.add(
        ProductSubscription(
            reference=sub_ref,
            user_id=user.id,
            product=order.product,
            tier=order.tier,
            status="active",
            duration_days=duration_days,
            started_at=now,
            expires_at=expires,
            payment_reference=order.reference,
            notes=f"Activated via verified {order.provider} payment webhook ({event_id}).",
        )
    )

    tier_info = PRODUCT_CATALOG[order.product]["tiers"][order.tier]
    ent.tier = order.tier
    ent.status = "active"
    ent.started_at = now
    ent.expires_at = expires
    ent.billing_cycle = "monthly"
    ent.cancel_at_period_end = False
    ent.cancelled_at = None
    ent.revoked_at = None
    ent.features_json = json.dumps(tier_info["features"])
    ent.limits_json = json.dumps(tier_info["limits"])

    db.add(
        SubscriptionHistory(
            user_id=user.id,
            product=order.product,
            previous_tier=prev_tier,
            new_tier=order.tier,
            previous_status=prev_status,
            new_status="active",
            action="payment_activated",
            duration_days=duration_days,
            actor_id=user.id,
            notes=f"Verified {order.provider} payment order {order.reference}.",
        )
    )
    db.commit()
    db.refresh(ent)

    if order.product == "carbonos":
        ensure_carbonos_user_mapping(db, user)
        sync_carbonos_user_plan(user, ent)

    return get_entitlement_snapshot(db, user.id, order.product)


# ---------------------------------------------------------------------------
# Verified Recurring Monthly Renewal (ONLY called after verified webhook!)
# ---------------------------------------------------------------------------

def renew_paid_from_verified_payment(
    db: Session,
    user_id: int,
    product: str,
    tier: str,
    provider: str,
    amount_cents: int = 0,
    currency: str = "",
    event_id: str = "",
    payment_ref: str = "",
) -> dict[str, Any]:
    """Extend an existing paid subscription by one monthly billing period.

    Called exclusively from verified payment webhooks when a recurring charge
    succeeds for an already-paid order (Stripe ``invoice.paid`` renewals or
    Safepay repeat subscription payments). Idempotent per webhook event id.
    """
    product = product.lower().strip()
    tier = tier.strip().title()
    if product not in PRODUCT_TIERS or tier not in PRODUCT_TIERS[product] or tier == "Basic":
        raise HTTPException(status_code=400, detail=f"Invalid renewal for {product}/{tier}.")

    # Idempotency: never extend twice for the same verified gateway event.
    if event_id:
        dup = db.query(PaymentOrder).filter(PaymentOrder.webhook_event_id == event_id[:160]).first()
        if dup is not None:
            return get_entitlement_snapshot(db, user_id, product)

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User for renewal payment not found.")

    now = datetime.now(timezone.utc)
    ents = ensure_user_entitlements(db, user_id)
    ent = reconcile_entitlement(db, ents[product])
    prev_status = ent.status
    prev_tier = ent.tier

    base = _as_utc(ent.expires_at)
    if base is None or base < now:
        base = now
    new_exp = base + timedelta(days=DEFAULT_SUBSCRIPTION_DAYS)

    order = PaymentOrder(
        reference=payment_ref or f"ren_{provider}_{user_id}_{secrets.token_hex(6)}",
        user_id=user_id,
        product=product,
        tier=tier,
        provider=provider,
        provider_session_id=(event_id or "")[:180],
        amount_cents=amount_cents,
        currency=(currency or "PKR").upper(),
        status="paid",
        webhook_event_id=(event_id or "")[:160],
        paid_at=now,
    )
    db.add(order)

    latest_sub = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == user_id,
            ProductSubscription.product == product,
            ProductSubscription.status == "active",
        )
        .order_by(ProductSubscription.id.desc())
        .first()
    )
    if latest_sub is not None:
        latest_sub.expires_at = new_exp
        latest_sub.duration_days = (latest_sub.duration_days or 0) + DEFAULT_SUBSCRIPTION_DAYS
        latest_sub.cancel_at_period_end = False
        latest_sub.cancelled_at = None
        latest_sub.payment_reference = order.reference
    else:
        db.add(
            ProductSubscription(
                reference=f"sub_{provider}_{user_id}_{secrets.token_hex(6)}",
                user_id=user_id,
                product=product,
                tier=tier,
                status="active",
                duration_days=DEFAULT_SUBSCRIPTION_DAYS,
                started_at=now,
                expires_at=new_exp,
                payment_reference=order.reference,
                notes=f"Monthly renewal via verified {provider} webhook ({event_id}).",
            )
        )

    tier_info = PRODUCT_CATALOG[product]["tiers"][tier]
    ent.tier = tier
    ent.status = "active"
    ent.expires_at = new_exp
    ent.billing_cycle = "monthly"
    ent.cancel_at_period_end = False
    ent.cancelled_at = None
    ent.revoked_at = None
    if prev_status == "expired":
        ent.started_at = now
    ent.features_json = json.dumps(tier_info["features"])
    ent.limits_json = json.dumps(tier_info["limits"])

    db.add(
        SubscriptionHistory(
            user_id=user_id,
            product=product,
            previous_tier=prev_tier,
            new_tier=tier,
            previous_status=prev_status,
            new_status="active",
            action="renewed",
            duration_days=DEFAULT_SUBSCRIPTION_DAYS,
            actor_id=user_id,
            notes=f"Verified monthly renewal via {provider} ({order.reference}).",
        )
    )
    db.commit()
    db.refresh(ent)

    if product == "carbonos":
        ensure_carbonos_user_mapping(db, user)
        sync_carbonos_user_plan(user, ent)

    return get_entitlement_snapshot(db, user_id, product)


def mark_subscription_cancelled_at_gateway(
    db: Session, user_id: int, product: str, event_id: str = ""
) -> dict[str, Any]:
    """Record a gateway-side cancellation (e.g. Stripe customer.subscription.deleted).

    Access continues until the paid period ends; renewal simply stops.
    """
    product = product.lower().strip()
    if product not in PRODUCT_TIERS:
        raise HTTPException(status_code=400, detail="Invalid product.")
    ents = ensure_user_entitlements(db, user_id)
    ent = reconcile_entitlement(db, ents[product])
    if ent.status == "active" and ent.tier and ent.tier != "Basic":
        now = datetime.now(timezone.utc)
        ent.cancel_at_period_end = True
        ent.cancelled_at = now
        latest_sub = (
            db.query(ProductSubscription)
            .filter(
                ProductSubscription.user_id == user_id,
                ProductSubscription.product == product,
                ProductSubscription.status == "active",
            )
            .order_by(ProductSubscription.id.desc())
            .first()
        )
        if latest_sub is not None:
            latest_sub.cancel_at_period_end = True
            latest_sub.cancelled_at = now
        db.add(
            SubscriptionHistory(
                user_id=user_id,
                product=product,
                previous_tier=ent.tier,
                new_tier=ent.tier,
                previous_status="active",
                new_status="active",
                action="cancel_scheduled",
                actor_id=user_id,
                notes=f"Cancellation confirmed by payment provider webhook ({event_id}).",
            )
        )
        db.commit()
    return get_entitlement_snapshot(db, user_id, product)


# ---------------------------------------------------------------------------
# Bridge to CarbonOS existing SQLite user row
# ---------------------------------------------------------------------------

def cancel_paid_subscription(db: Session, user: User, product: str, reason: str = "") -> dict[str, Any]:
    """Schedule a monthly paid subscription to cancel at the end of the current billing period."""
    product = product.lower().strip()
    if product not in PRODUCT_TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid product. Use one of: {', '.join(PRODUCT_TIERS)}.")

    ents = ensure_user_entitlements(db, user.id)
    ent = reconcile_entitlement(db, ents[product])
    if ent.status != "active" or not ent.tier:
        raise HTTPException(status_code=400, detail=f"You do not have an active {PRODUCT_CATALOG[product]['name']} subscription to cancel.")
    if ent.tier == "Basic" and ent.expires_at is None:
        raise HTTPException(status_code=400, detail=f"{PRODUCT_CATALOG[product]['name']} Basic is Free Forever and does not require cancellation.")
    if ent.cancel_at_period_end:
        return {
            "message": f"{PRODUCT_CATALOG[product]['name']} {ent.tier} is already set to cancel at period end.",
            "entitlement": get_entitlement_snapshot(db, user.id, product),
        }

    now = datetime.now(timezone.utc)
    ent.cancel_at_period_end = True
    ent.cancelled_at = now
    latest_sub = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == user.id,
            ProductSubscription.product == product,
            ProductSubscription.status == "active",
        )
        .order_by(ProductSubscription.id.desc())
        .first()
    )
    if latest_sub:
        latest_sub.cancel_at_period_end = True
        latest_sub.cancelled_at = now

    db.add(
        SubscriptionHistory(
            user_id=user.id,
            product=product,
            previous_tier=ent.tier,
            new_tier=ent.tier,
            previous_status="active",
            new_status="active",
            action="cancel_scheduled",
            actor_id=user.id,
            notes=(reason.strip() or "User requested cancellation at end of billing period.")[:500],
        )
    )
    db.commit()
    exp_str = _as_utc(ent.expires_at).strftime("%Y-%m-%d") if ent.expires_at else "end of billing period"
    return {
        "message": f"Cancellation scheduled. You retain {PRODUCT_CATALOG[product]['name']} {ent.tier} access until {exp_str}, after which it will not renew.",
        "entitlement": get_entitlement_snapshot(db, user.id, product),
    }


def resume_paid_subscription(db: Session, user: User, product: str) -> dict[str, Any]:
    """Remove a scheduled period-end cancellation on an active paid subscription."""
    product = product.lower().strip()
    if product not in PRODUCT_TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid product. Use one of: {', '.join(PRODUCT_TIERS)}.")

    ents = ensure_user_entitlements(db, user.id)
    ent = reconcile_entitlement(db, ents[product])
    if ent.status != "active" or not ent.cancel_at_period_end:
        raise HTTPException(status_code=400, detail="No pending cancellation found for this subscription.")

    ent.cancel_at_period_end = False
    ent.cancelled_at = None
    latest_sub = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == user.id,
            ProductSubscription.product == product,
            ProductSubscription.status == "active",
        )
        .order_by(ProductSubscription.id.desc())
        .first()
    )
    if latest_sub:
        latest_sub.cancel_at_period_end = False
        latest_sub.cancelled_at = None

    db.add(
        SubscriptionHistory(
            user_id=user.id,
            product=product,
            previous_tier=ent.tier,
            new_tier=ent.tier,
            previous_status="active",
            new_status="active",
            action="cancel_reversed",
            actor_id=user.id,
            notes="User resumed monthly renewal before period end.",
        )
    )
    db.commit()
    return {
        "message": f"{PRODUCT_CATALOG[product]['name']} {ent.tier} cancellation reversed. Monthly renewal is active again.",
        "entitlement": get_entitlement_snapshot(db, user.id, product),
    }


def ensure_carbonos_user_mapping(db: Session, user: User) -> int:
    from app.db import connect as carbon_connect

    with carbon_connect() as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE lower(email) = ?", (user.email.lower(),)
        ).fetchone()
        if row:
            carbon_id = int(row["id"])
        else:
            biz = (user.business_name or user.full_name or user.email.split("@")[0])[:100]
            cur = conn.execute(
                "INSERT INTO users(email, password_hash, business_name, plan, role, disabled) VALUES (?, ?, ?, 'Basic', ?, ?)",
                (user.email.lower(), user.password_hash, biz, user.role, 1 if user.disabled else 0),
            )
            carbon_id = int(cur.lastrowid)
            conn.commit()
    if user.carbon_user_id != carbon_id:
        user.carbon_user_id = carbon_id
        db.commit()
    return carbon_id


def sync_carbonos_user_plan(user: User, ent: ProductEntitlement) -> None:
    try:
        from app.db import connect as carbon_connect

        target_plan = ent.tier if (ent.status == "active" and ent.tier in {"Basic", "Pro", "Business"}) else "Basic"
        with carbon_connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE lower(email) = ?", (user.email.lower(),)).fetchone()
            if row:
                conn.execute(
                    "UPDATE users SET plan = ?, role = ?, disabled = ? WHERE id = ?",
                    (target_plan, user.role, 1 if user.disabled else 0, row["id"]),
                )
                conn.commit()
    except Exception as exc:
        logger.warning("CarbonOS plan sync warning: %s", type(exc).__name__)


# ---------------------------------------------------------------------------
# Administrative Subscription Operations (ALWAYS audited!)
# ---------------------------------------------------------------------------

def _serialize_ent(ent: ProductEntitlement) -> str:
    return json.dumps(
        {
            "product": ent.product,
            "tier": ent.tier,
            "status": ent.status,
            "started_at": _as_utc(ent.started_at).isoformat() if ent.started_at else None,
            "expires_at": _as_utc(ent.expires_at).isoformat() if ent.expires_at else None,
            "revoked_at": _as_utc(ent.revoked_at).isoformat() if ent.revoked_at else None,
        }
    )


def _log_admin_action(
    db: Session,
    admin: User,
    target: User,
    product: str,
    prev_json: str,
    new_json: str,
    action: str,
    duration_days: Optional[int],
    details: dict[str, Any],
) -> None:
    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            admin_email=admin.email,
            affected_user_id=target.id,
            affected_user_email=target.email,
            product=product,
            previous_subscription=prev_json,
            new_subscription=new_json,
            action=action,
            duration_days=duration_days,
            details_json=json.dumps(details),
        )
    )


def admin_activate_or_change_subscription(
    db: Session,
    admin: User,
    target: User,
    product: str,
    tier: str,
    duration_days: int = DEFAULT_SUBSCRIPTION_DAYS,
    notes: str = "",
) -> dict[str, Any]:
    if product not in PRODUCT_TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid product. Use one of: {', '.join(PRODUCT_TIERS)}.")
    if tier not in PRODUCT_TIERS[product]:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid tier '{tier}' for {product}. Allowed: {', '.join(PRODUCT_TIERS[product])}.",
        )
    if duration_days < 0 or duration_days > 3650:
        raise HTTPException(status_code=400, detail="Duration must be between 0 (lifetime) and 3650 days.")

    ents = ensure_user_entitlements(db, target.id)
    ent = ents[product]
    prev_json = _serialize_ent(ent)
    prev_tier = ent.tier
    prev_status = ent.status

    now = datetime.now(timezone.utc)
    is_forever = tier == "Basic" and duration_days == 0
    expires = None if is_forever else now + timedelta(days=duration_days or DEFAULT_SUBSCRIPTION_DAYS)
    ref = f"adm_{product}_{target.id}_{secrets.token_hex(6)}"

    if prev_status != "active" or not prev_tier:
        action = "activated"
    elif TIER_RANKS[product].get(tier, 0) > TIER_RANKS[product].get(prev_tier, 0):
        action = "upgraded"
    elif TIER_RANKS[product].get(tier, 0) < TIER_RANKS[product].get(prev_tier, 0):
        action = "downgraded"
    else:
        action = "renewed"

    prior_active = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == target.id,
            ProductSubscription.product == product,
            ProductSubscription.status == "active",
        )
        .all()
    )
    for ps in prior_active:
        ps.status = "superseded"

    db.add(
        ProductSubscription(
            reference=ref,
            user_id=target.id,
            product=product,
            tier=tier,
            status="active",
            duration_days=0 if is_forever else (duration_days or DEFAULT_SUBSCRIPTION_DAYS),
            started_at=now,
            expires_at=expires,
            activated_by_id=admin.id,
            notes=notes[:1000],
        )
    )

    tier_info = PRODUCT_CATALOG[product]["tiers"][tier]
    ent.tier = tier
    ent.status = "active"
    ent.started_at = now
    ent.expires_at = expires
    ent.revoked_at = None
    ent.features_json = json.dumps(tier_info["features"])
    ent.limits_json = json.dumps(tier_info["limits"])

    db.add(
        SubscriptionHistory(
            user_id=target.id,
            product=product,
            previous_tier=prev_tier,
            new_tier=tier,
            previous_status=prev_status,
            new_status="active",
            action=action,
            duration_days=None if is_forever else (duration_days or DEFAULT_SUBSCRIPTION_DAYS),
            actor_id=admin.id,
            notes=notes[:1000],
        )
    )
    new_json = _serialize_ent(ent)
    _log_admin_action(
        db, admin, target, product, prev_json, new_json, action, None if is_forever else duration_days,
        {"reference": ref, "notes": notes[:500]},
    )
    db.commit()
    db.refresh(ent)

    if product == "carbonos":
        ensure_carbonos_user_mapping(db, target)
        sync_carbonos_user_plan(target, ent)

    return {
        "message": f"{PRODUCT_CATALOG[product]['name']} {action} to {tier} for {target.email}.",
        "reference": ref,
        "entitlement": get_entitlement_snapshot(db, target.id, product),
    }


def admin_extend_subscription(
    db: Session,
    admin: User,
    target: User,
    product: str,
    days: int = DEFAULT_SUBSCRIPTION_DAYS,
    notes: str = "",
) -> dict[str, Any]:
    if product not in PRODUCT_TIERS:
        raise HTTPException(status_code=400, detail="Invalid product.")
    if days < 1 or days > 3650:
        raise HTTPException(status_code=400, detail="Extension days must be between 1 and 3650.")

    ents = ensure_user_entitlements(db, target.id)
    ent = reconcile_entitlement(db, ents[product])
    if ent.status != "active" or not ent.tier:
        raise HTTPException(status_code=400, detail=f"User has no active {product} subscription to extend.")
    if ent.expires_at is None:
        raise HTTPException(status_code=400, detail="Free Forever Basic plans do not expire.")

    prev_json = _serialize_ent(ent)
    now = datetime.now(timezone.utc)
    base = _as_utc(ent.expires_at) or now
    if base < now:
        base = now
    new_exp = base + timedelta(days=days)
    ent.expires_at = new_exp

    latest_sub = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == target.id,
            ProductSubscription.product == product,
            ProductSubscription.status == "active",
        )
        .order_by(ProductSubscription.id.desc())
        .first()
    )
    if latest_sub:
        latest_sub.expires_at = new_exp
        latest_sub.duration_days += days

    db.add(
        SubscriptionHistory(
            user_id=target.id,
            product=product,
            previous_tier=ent.tier,
            new_tier=ent.tier,
            previous_status="active",
            new_status="active",
            action="extended",
            duration_days=days,
            actor_id=admin.id,
            notes=notes[:1000],
        )
    )
    new_json = _serialize_ent(ent)
    _log_admin_action(
        db, admin, target, product, prev_json, new_json, "extended", days,
        {"extended_by_days": days, "new_expires_at": new_exp.isoformat(), "notes": notes[:500]},
    )
    db.commit()
    return {
        "message": f"Extended {PRODUCT_CATALOG[product]['name']} for {target.email} by {days} days.",
        "entitlement": get_entitlement_snapshot(db, target.id, product),
    }


def admin_revoke_subscription(
    db: Session,
    admin: User,
    target: User,
    product: str,
    reason: str = "",
) -> dict[str, Any]:
    if product not in PRODUCT_TIERS:
        raise HTTPException(status_code=400, detail="Invalid product.")

    ents = ensure_user_entitlements(db, target.id)
    ent = ents[product]
    prev_json = _serialize_ent(ent)
    prev_tier = ent.tier
    prev_status = ent.status
    now = datetime.now(timezone.utc)

    active_subs = (
        db.query(ProductSubscription)
        .filter(
            ProductSubscription.user_id == target.id,
            ProductSubscription.product == product,
            ProductSubscription.status == "active",
        )
        .all()
    )
    for s in active_subs:
        s.status = "revoked"
        s.revoked_at = now

    ent.status = "revoked"
    ent.revoked_at = now
    ent.features_json = "[]"
    ent.limits_json = "{}"

    db.add(
        SubscriptionHistory(
            user_id=target.id,
            product=product,
            previous_tier=prev_tier,
            new_tier=None,
            previous_status=prev_status,
            new_status="revoked",
            action="revoked",
            actor_id=admin.id,
            notes=reason[:1000],
        )
    )
    new_json = _serialize_ent(ent)
    _log_admin_action(
        db, admin, target, product, prev_json, new_json, "revoked", None,
        {"reason": reason[:500]},
    )
    db.commit()

    if product == "carbonos":
        sync_carbonos_user_plan(target, ent)

    return {
        "message": f"Revoked {PRODUCT_CATALOG[product]['name']} access for {target.email}.",
        "entitlement": get_entitlement_snapshot(db, target.id, product),
    }
