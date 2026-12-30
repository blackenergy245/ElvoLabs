"""Secure backend-protected administrator router for ElvoLabs (/api/elvolabs/admin/*)."""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from elvolabs.config import DEFAULT_SUBSCRIPTION_DAYS
from elvolabs.database import get_db
from elvolabs.models import (
    AdminAuditLog,
    ContactInquiry,
    PaymentOrder,
    ProductEntitlement,
    ProductSubscription,
    SubscriptionHistory,
    User,
)
from elvolabs.payments import detect_payment_gateway
from elvolabs.security import require_admin
from elvolabs.subscriptions import (
    admin_activate_or_change_subscription,
    admin_extend_subscription,
    admin_revoke_subscription,
    expire_all_stale_subscriptions,
    get_entitlement_snapshot,
)

router = APIRouter(prefix="/api/elvolabs/admin", tags=["ElvoLabs Admin"])


class ActivateSubscriptionBody(BaseModel):
    user_id: int
    product: str = Field(pattern="^(carbonos|scholaros|elvocareer)$")
    tier: str = Field(min_length=2, max_length=32)
    duration_days: int = Field(default=DEFAULT_SUBSCRIPTION_DAYS, ge=0, le=3650)
    notes: str = Field(default="", max_length=1000)


class ExtendSubscriptionBody(BaseModel):
    user_id: int
    product: str = Field(pattern="^(carbonos|scholaros|elvocareer)$")
    days: int = Field(default=DEFAULT_SUBSCRIPTION_DAYS, ge=1, le=3650)
    notes: str = Field(default="", max_length=1000)


class RevokeSubscriptionBody(BaseModel):
    user_id: int
    product: str = Field(pattern="^(carbonos|scholaros|elvocareer)$")
    reason: str = Field(default="", max_length=500)


def _get_target_user(db: Session, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Target user not found.")
    return user


@router.get("/overview")
def admin_overview(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    total_users = db.query(User).count()
    active_carbon = (
        db.query(ProductEntitlement)
        .filter(ProductEntitlement.product == "carbonos", ProductEntitlement.status == "active")
        .count()
    )
    active_scholar = (
        db.query(ProductEntitlement)
        .filter(ProductEntitlement.product == "scholaros", ProductEntitlement.status == "active")
        .count()
    )
    active_career = (
        db.query(ProductEntitlement)
        .filter(ProductEntitlement.product == "elvocareer", ProductEntitlement.status == "active")
        .count()
    )
    paid_orders = db.query(PaymentOrder).filter(PaymentOrder.status == "paid").count()
    pending_orders = db.query(PaymentOrder).filter(PaymentOrder.status == "pending").count()
    expired_count = db.query(ProductEntitlement).filter(ProductEntitlement.status == "expired").count()
    recent_logs = db.query(AdminAuditLog).order_by(AdminAuditLog.id.desc()).limit(10).all()

    return {
        "admin_email": admin.email,
        "total_users": total_users,
        "active_carbonos": active_carbon,
        "active_scholaros": active_scholar,
        "active_elvocareer": active_career,
        "paid_orders": paid_orders,
        "pending_orders": pending_orders,
        "expired_entitlements": expired_count,
        "default_duration_days": DEFAULT_SUBSCRIPTION_DAYS,
        "payment_gateway": detect_payment_gateway(),
        "recent_actions": [
            {
                "id": log.id,
                "admin_email": log.admin_email,
                "affected_user_email": log.affected_user_email,
                "product": log.product,
                "action": log.action,
                "duration_days": log.duration_days,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in recent_logs
        ],
    }


@router.get("/users")
def admin_search_users(
    q: str = Query(default="", max_length=200),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(User)
    term = q.strip().lower()
    if term:
        like = f"%{term}%"
        query = query.filter(
            or_(User.email.ilike(like), User.full_name.ilike(like), User.business_name.ilike(like))
        )
    users = query.order_by(User.id.desc()).limit(250).all()
    items = []
    for u in users:
        items.append(
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "business_name": u.business_name,
                "role": u.role,
                "disabled": u.disabled,
                "created_at": u.created_at.isoformat() if u.created_at else None,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
                "carbonos": get_entitlement_snapshot(db, u.id, "carbonos"),
                "scholaros": get_entitlement_snapshot(db, u.id, "scholaros"),
                "elvocareer": get_entitlement_snapshot(db, u.id, "elvocareer"),
            }
        )
    return {"users": items, "count": len(items)}


@router.get("/payments")
def admin_list_payments(
    status: Optional[str] = Query(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(PaymentOrder)
    if status:
        q = q.filter(PaymentOrder.status == status.strip().lower())
    rows = q.order_by(PaymentOrder.id.desc()).limit(250).all()
    user_map = {u.id: u.email for u in db.query(User).all()}
    return {
        "payments": [
            {
                "id": p.id,
                "reference": p.reference,
                "user_id": p.user_id,
                "user_email": user_map.get(p.user_id, "unknown"),
                "product": p.product,
                "tier": p.tier,
                "provider": p.provider,
                "amount_cents": p.amount_cents,
                "currency": p.currency,
                "status": p.status,
                "webhook_event_id": p.webhook_event_id,
                "paid_at": p.paid_at.isoformat() if p.paid_at else None,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in rows
        ]
    }


@router.post("/subscriptions/activate")
def admin_activate(
    body: ActivateSubscriptionBody,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = _get_target_user(db, body.user_id)
    return admin_activate_or_change_subscription(
        db=db,
        admin=admin,
        target=target,
        product=body.product,
        tier=body.tier.title(),
        duration_days=body.duration_days,
        notes=body.notes,
    )


@router.post("/subscriptions/extend")
def admin_extend(
    body: ExtendSubscriptionBody,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = _get_target_user(db, body.user_id)
    return admin_extend_subscription(
        db=db,
        admin=admin,
        target=target,
        product=body.product,
        days=body.days,
        notes=body.notes,
    )


@router.post("/subscriptions/revoke")
def admin_revoke(
    body: RevokeSubscriptionBody,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = _get_target_user(db, body.user_id)
    return admin_revoke_subscription(
        db=db,
        admin=admin,
        target=target,
        product=body.product,
        reason=body.reason,
    )


@router.post("/subscriptions/expire-sweep")
def admin_expire_sweep(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    count = expire_all_stale_subscriptions(db)
    return {"message": f"Expiry sweep complete. {count} subscription(s) expired.", "expired_count": count}


@router.get("/audit-logs")
def admin_audit_logs(
    user_id: Optional[int] = Query(default=None),
    product: Optional[str] = Query(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(AdminAuditLog)
    if user_id is not None:
        q = q.filter(AdminAuditLog.affected_user_id == user_id)
    if product:
        q = q.filter(AdminAuditLog.product == product.strip().lower())
    logs = q.order_by(AdminAuditLog.id.desc()).limit(300).all()

    def _parse(s: str):
        try:
            return json.loads(s)
        except Exception:
            return s

    return {
        "logs": [
            {
                "id": log.id,
                "admin_id": log.admin_id,
                "admin_email": log.admin_email,
                "affected_user_id": log.affected_user_id,
                "affected_user_email": log.affected_user_email,
                "product": log.product,
                "previous_subscription": _parse(log.previous_subscription),
                "new_subscription": _parse(log.new_subscription),
                "action": log.action,
                "duration_days": log.duration_days,
                "details": _parse(log.details_json),
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in logs
        ]
    }


@router.get("/history")
def admin_activation_history(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(SubscriptionHistory).order_by(SubscriptionHistory.id.desc()).limit(300).all()
    user_map = {u.id: u.email for u in db.query(User).all()}
    return {
        "history": [
            {
                "id": h.id,
                "user_id": h.user_id,
                "user_email": user_map.get(h.user_id, "unknown"),
                "product": h.product,
                "previous_tier": h.previous_tier,
                "new_tier": h.new_tier,
                "previous_status": h.previous_status,
                "new_status": h.new_status,
                "action": h.action,
                "duration_days": h.duration_days,
                "actor_email": user_map.get(h.actor_id, "system") if h.actor_id else "system",
                "notes": h.notes,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
            for h in rows
        ]
    }


@router.get("/inquiries")
def admin_inquiries(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(ContactInquiry).order_by(ContactInquiry.id.desc()).limit(100).all()
    return {
        "inquiries": [
            {
                "id": r.id,
                "name": r.name,
                "email": r.email,
                "subject": r.subject,
                "message": r.message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }
