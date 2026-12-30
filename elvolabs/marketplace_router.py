"""ElvoLabs marketplace, product catalog, instant Free Forever Basic activation, and contact form."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from elvolabs.config import (
    CONTACT_EMAIL,
    DEFAULT_SUBSCRIPTION_DAYS,
    PLATFORM_NAME,
    PLATFORM_TAGLINE,
    POLICY_VERSION,
)
from elvolabs.database import get_db
from elvolabs.models import ContactInquiry, SubscriptionHistory, User
from elvolabs.payments import detect_payment_gateway
from elvolabs.security import check_rate_limit, client_ip, get_current_user
from elvolabs.subscriptions import (
    PRODUCT_CATALOG,
    activate_free_basic_subscription,
    cancel_paid_subscription,
    get_entitlement_snapshot,
    resume_paid_subscription,
)

router = APIRouter(prefix="/api/elvolabs", tags=["ElvoLabs Marketplace"])


class ActivateFreeBody(BaseModel):
    product: str = Field(pattern="^(carbonos|scholaros|elvocareer)$")


class CancelSubscriptionBody(BaseModel):
    product: str = Field(pattern="^(carbonos|scholaros|elvocareer)$")
    reason: str = Field(default="", max_length=500)


class ContactBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    subject: str = Field(default="General Inquiry", max_length=200)
    message: str = Field(min_length=10, max_length=4000)


@router.get("/platform")
def platform_info():
    return {
        "name": PLATFORM_NAME,
        "tagline": PLATFORM_TAGLINE,
        "contact_email": CONTACT_EMAIL,
        "default_subscription_days": DEFAULT_SUBSCRIPTION_DAYS,
        "payment_gateway": detect_payment_gateway(),
        "products": PRODUCT_CATALOG,
    }


@router.get("/products")
def list_products():
    return {
        "products": [PRODUCT_CATALOG["carbonos"], PRODUCT_CATALOG["scholaros"], PRODUCT_CATALOG["elvocareer"]],
        "payment_gateway": detect_payment_gateway(),
    }


@router.get("/subscriptions/status")
def subscription_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    carbon = get_entitlement_snapshot(db, user.id, "carbonos")
    scholar = get_entitlement_snapshot(db, user.id, "scholaros")
    career = get_entitlement_snapshot(db, user.id, "elvocareer")
    history = (
        db.query(SubscriptionHistory)
        .filter(SubscriptionHistory.user_id == user.id)
        .order_by(SubscriptionHistory.id.desc())
        .limit(25)
        .all()
    )
    return {
        "carbonos": carbon,
        "scholaros": scholar,
        "elvocareer": career,
        "default_duration_days": DEFAULT_SUBSCRIPTION_DAYS,
        "payment_gateway": detect_payment_gateway(),
        "history": [
            {
                "id": h.id,
                "product": h.product,
                "previous_tier": h.previous_tier,
                "new_tier": h.new_tier,
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "action": h.action,
                "duration_days": h.duration_days,
                "notes": h.notes,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
            for h in history
        ],
    }


@router.post("/subscriptions/activate-free")
def activate_free(
    body: ActivateFreeBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Immediately activate CarbonOS Basic or ScholarOS Basic — FREE FOREVER, zero approval needed."""
    return activate_free_basic_subscription(db, user, body.product)


@router.post("/subscriptions/cancel")
def cancel_subscription(
    body: CancelSubscriptionBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Cancel a monthly paid subscription at the end of the current billing period."""
    return cancel_paid_subscription(db, user, body.product, body.reason)


@router.post("/subscriptions/resume")
def resume_subscription(
    body: ActivateFreeBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Undo a pending period-end cancellation on an active monthly paid subscription."""
    return resume_paid_subscription(db, user, body.product)


@router.get("/policies")
def policy_metadata():
    return {
        "policy_version": POLICY_VERSION,
        "documents": [
            {"id": "terms", "title": "Terms of Service", "path": "/terms"},
            {"id": "privacy", "title": "Privacy Policy", "path": "/privacy"},
            {"id": "acceptable-use", "title": "Acceptable Use Policy", "path": "/acceptable-use"},
            {"id": "cookies", "title": "Cookie Policy", "path": "/cookies"},
        ],
    }


@router.post("/contact", status_code=201)
def submit_contact(body: ContactBody, request: Request, db: Session = Depends(get_db)):
    if not check_rate_limit(f"elvo_contact:{client_ip(request)}", 5, 3600):
        from fastapi import HTTPException
        raise HTTPException(status_code=429, detail="Too many messages sent. Please try again later.")
    inquiry = ContactInquiry(
        name=body.name.strip(),
        email=body.email.lower().strip(),
        subject=body.subject.strip() or "General Inquiry",
        message=body.message.strip(),
    )
    db.add(inquiry)
    db.commit()
    return {
        "message": "Thank you for reaching out to ElvoLabs. Our team will respond shortly.",
    }
