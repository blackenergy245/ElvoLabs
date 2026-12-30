"""
Verified online payment gateway integration for ElvoLabs (Safepay & Stripe).

Non-negotiable integrity rules:
  - Paid subscriptions NEVER activate on button click or client callback.
  - Paid entitlements activate ONLY after a cryptographically verified webhook event.
  - If no real gateway credentials are configured in the environment, checkout returns an
    honest 503 setup_required payload — NEVER a simulated payment!
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from elvolabs.config import (
    CARBON_BUSINESS_AMOUNT_CENTS,
    CARBON_PRO_AMOUNT_CENTS,
    CAREER_MAX_AMOUNT_CENTS,
    CAREER_PRO_AMOUNT_CENTS,
    FRONTEND_URL,
    PAYMENT_PROVIDER,
    SAFEPAY_CARBON_BUSINESS_PLAN_ID,
    SAFEPAY_CARBON_PRO_PLAN_ID,
    SAFEPAY_CAREER_MAX_PLAN_ID,
    SAFEPAY_CAREER_PRO_PLAN_ID,
    SAFEPAY_CHECKOUT_HOST,
    SAFEPAY_ENV,
    SAFEPAY_HOST,
    SAFEPAY_SCHOLAR_MAX_PLAN_ID,
    SAFEPAY_SCHOLAR_PRO_PLAN_ID,
    SAFEPAY_SECRET_KEY,
    SAFEPAY_WEBHOOK_SECRET,
    SCHOLAR_MAX_AMOUNT_CENTS,
    SCHOLAR_PRO_AMOUNT_CENTS,
    STRIPE_CARBON_BUSINESS_PRICE_ID,
    STRIPE_CARBON_PRO_PRICE_ID,
    STRIPE_CAREER_MAX_PRICE_ID,
    STRIPE_CAREER_PRO_PRICE_ID,
    STRIPE_CURRENCY,
    STRIPE_SCHOLAR_MAX_PRICE_ID,
    STRIPE_SCHOLAR_PRO_PRICE_ID,
    STRIPE_SECRET_KEY,
    STRIPE_WEBHOOK_SECRET,
)
from elvolabs.database import get_db
from elvolabs.models import PaymentOrder, User
from elvolabs.security import get_current_user
from elvolabs.subscriptions import (
    PRODUCT_CATALOG,
    PRODUCT_TIERS,
    activate_paid_from_verified_payment,
    mark_subscription_cancelled_at_gateway,
    renew_paid_from_verified_payment,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/elvolabs/payments", tags=["ElvoLabs Payments"])

PAID_AMOUNT_CENTS: dict[tuple[str, str], int] = {
    ("carbonos", "Pro"): CARBON_PRO_AMOUNT_CENTS,
    ("carbonos", "Business"): CARBON_BUSINESS_AMOUNT_CENTS,
    ("scholaros", "Pro"): SCHOLAR_PRO_AMOUNT_CENTS,
    ("scholaros", "Max"): SCHOLAR_MAX_AMOUNT_CENTS,
    ("elvocareer", "Pro"): CAREER_PRO_AMOUNT_CENTS,
    ("elvocareer", "Max"): CAREER_MAX_AMOUNT_CENTS,
}

SAFEPAY_PLAN_IDS: dict[tuple[str, str], str] = {
    ("carbonos", "Pro"): SAFEPAY_CARBON_PRO_PLAN_ID,
    ("carbonos", "Business"): SAFEPAY_CARBON_BUSINESS_PLAN_ID,
    ("scholaros", "Pro"): SAFEPAY_SCHOLAR_PRO_PLAN_ID,
    ("scholaros", "Max"): SAFEPAY_SCHOLAR_MAX_PLAN_ID,
    ("elvocareer", "Pro"): SAFEPAY_CAREER_PRO_PLAN_ID,
    ("elvocareer", "Max"): SAFEPAY_CAREER_MAX_PLAN_ID,
}

STRIPE_PRICE_IDS: dict[tuple[str, str], str] = {
    ("carbonos", "Pro"): STRIPE_CARBON_PRO_PRICE_ID,
    ("carbonos", "Business"): STRIPE_CARBON_BUSINESS_PRICE_ID,
    ("scholaros", "Pro"): STRIPE_SCHOLAR_PRO_PRICE_ID,
    ("scholaros", "Max"): STRIPE_SCHOLAR_MAX_PRICE_ID,
    ("elvocareer", "Pro"): STRIPE_CAREER_PRO_PRICE_ID,
    ("elvocareer", "Max"): STRIPE_CAREER_MAX_PRICE_ID,
}


def detect_payment_gateway() -> dict[str, Any]:
    """Return honest live payment gateway status based on actual environment variables."""
    safepay_ready = bool(SAFEPAY_SECRET_KEY and SAFEPAY_WEBHOOK_SECRET)
    stripe_ready = bool(STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET)

    chosen: Optional[str] = None
    if PAYMENT_PROVIDER == "safepay":
        chosen = "safepay" if safepay_ready else None
    elif PAYMENT_PROVIDER == "stripe":
        chosen = "stripe" if stripe_ready else None
    else:
        if stripe_ready:
            chosen = "stripe"
        elif safepay_ready:
            chosen = "safepay"

    return {
        "configured": chosen is not None,
        "provider": chosen,
        "available_providers": {
            "stripe": stripe_ready,
            "safepay": safepay_ready,
        },
        "message": (
            f"Online checkout powered by {chosen.title()} with verified webhook confirmation."
            if chosen
            else "Online payment gateway setup required. Configure STRIPE_SECRET_KEY & STRIPE_WEBHOOK_SECRET (or SAFEPAY_SECRET_KEY & SAFEPAY_WEBHOOK_SECRET) in your environment variables to enable live paid subscriptions."
        ),
        "required_env_vars": [
            "STRIPE_SECRET_KEY",
            "STRIPE_WEBHOOK_SECRET",
            "STRIPE_CARBON_PRO_PRICE_ID / STRIPE_CARBON_BUSINESS_PRICE_ID",
            "STRIPE_SCHOLAR_PRO_PRICE_ID / STRIPE_SCHOLAR_MAX_PRICE_ID",
            "or SAFEPAY_SECRET_KEY, SAFEPAY_WEBHOOK_SECRET & SAFEPAY_*_PLAN_ID",
        ],
    }


def verify_safepay_hmac(raw_body: bytes, signature: str) -> bool:
    if not SAFEPAY_WEBHOOK_SECRET or not signature:
        return False
    supplied = signature.strip().lower()
    if supplied.startswith("sha256="):
        supplied = supplied[len("sha256="):]
    expected = hmac.new(SAFEPAY_WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)


def verify_stripe_signature(raw_body: bytes, header: str, tolerance_seconds: int = 300) -> bool:
    if not STRIPE_WEBHOOK_SECRET or not header:
        return False
    parts: dict[str, list[str]] = {}
    for item in header.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            parts.setdefault(k.strip(), []).append(v.strip())
    ts_list = parts.get("t") or []
    v1_list = parts.get("v1") or []
    if not ts_list or not v1_list:
        return False
    ts = ts_list[0]
    try:
        ts_int = int(ts)
    except ValueError:
        return False
    if abs(int(time.time()) - ts_int) > tolerance_seconds:
        return False
    signed_payload = f"{ts}.".encode("utf-8") + raw_body
    expected = hmac.new(STRIPE_WEBHOOK_SECRET.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in v1_list)


class CheckoutBody(BaseModel):
    product: str = Field(pattern="^(carbonos|scholaros|elvocareer)$")
    tier: str = Field(min_length=2, max_length=32)


@router.get("/config")
def payment_config():
    return detect_payment_gateway()


@router.get("/orders")
def my_payment_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(PaymentOrder)
        .filter(PaymentOrder.user_id == user.id)
        .order_by(PaymentOrder.id.desc())
        .limit(30)
        .all()
    )
    return {
        "orders": [
            {
                "reference": o.reference,
                "product": o.product,
                "tier": o.tier,
                "provider": o.provider,
                "amount_cents": o.amount_cents,
                "currency": o.currency,
                "status": o.status,
                "paid_at": o.paid_at.isoformat() if o.paid_at else None,
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
            for o in rows
        ]
    }


@router.post("/checkout")
def create_checkout(body: CheckoutBody, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    product = body.product.lower().strip()
    tier = body.tier.strip().title()
    if product not in PRODUCT_TIERS or tier not in PRODUCT_TIERS[product]:
        raise HTTPException(status_code=400, detail=f"Invalid tier '{body.tier}' for {product}.")
    if tier == "Basic":
        raise HTTPException(
            status_code=400,
            detail=f"{PRODUCT_CATALOG[product]['name']} Basic is FREE FOREVER. Use instant activation instead of checkout.",
        )

    gw = detect_payment_gateway()
    if not gw["configured"] or not gw["provider"]:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "payment_setup_required",
                "configured": False,
                "message": gw["message"],
                "required_env_vars": gw["required_env_vars"],
            },
        )

    provider = gw["provider"]
    reference = f"elvo_pay_{product}_{user.id}_{secrets.token_hex(6)}"
    amount_cents = PAID_AMOUNT_CENTS.get((product, tier), 0)

    if provider == "stripe":
        price_id = STRIPE_PRICE_IDS.get((product, tier), "")
        form_data: dict[str, Any] = {
            "mode": "subscription" if price_id else "payment",
            "success_url": f"{FRONTEND_URL}/dashboard?payment=return&ref={reference}",
            "cancel_url": f"{FRONTEND_URL}/dashboard?payment=cancelled&ref={reference}",
            "customer_email": user.email,
            "client_reference_id": reference,
            "metadata[reference]": reference,
            "metadata[user_id]": str(user.id),
            "metadata[product]": product,
            "metadata[tier]": tier,
            # Propagate identity onto the Stripe Subscription so every renewal
            # invoice.paid webhook carries reference/user/product/tier metadata.
            "subscription_data[metadata][reference]": reference,
            "subscription_data[metadata][user_id]": str(user.id),
            "subscription_data[metadata][product]": product,
            "subscription_data[metadata][tier]": tier,
        }
        if price_id:
            form_data["line_items[0][price]"] = price_id
            form_data["line_items[0][quantity]"] = "1"
        else:
            form_data["mode"] = "subscription"
            form_data["line_items[0][price_data][currency]"] = STRIPE_CURRENCY
            form_data["line_items[0][price_data][product_data][name]"] = f"ElvoLabs {PRODUCT_CATALOG[product]['name']} — {tier} (Monthly)"
            form_data["line_items[0][price_data][unit_amount]"] = str(amount_cents)
            form_data["line_items[0][price_data][recurring][interval]"] = "month"
            form_data["line_items[0][quantity]"] = "1"

        try:
            resp = httpx.post(
                "https://api.stripe.com/v1/checkout/sessions",
                data=form_data,
                auth=(STRIPE_SECRET_KEY, ""),
                timeout=20.0,
            )
            if resp.status_code >= 400:
                logger.error("Stripe checkout failed (HTTP %s)", resp.status_code)
                raise HTTPException(status_code=502, detail="Payment provider could not initialize checkout session.")
            session = resp.json()
            checkout_url = str(session.get("url") or "")
            session_id = str(session.get("id") or "")
        except httpx.HTTPError as exc:
            logger.error("Stripe transport error: %s", type(exc).__name__)
            raise HTTPException(status_code=502, detail="Could not reach Stripe checkout service.")

        order = PaymentOrder(
            reference=reference,
            user_id=user.id,
            product=product,
            tier=tier,
            provider="stripe",
            provider_session_id=session_id,
            amount_cents=amount_cents,
            currency=STRIPE_CURRENCY.upper(),
            status="pending",
            checkout_url=checkout_url,
        )
        db.add(order)
        db.commit()
        return {
            "provider": "stripe",
            "reference": reference,
            "checkout_url": checkout_url,
            "status": "pending",
            "message": "Complete payment in Stripe Checkout. Access activates automatically once payment is verified.",
        }

    # Safepay provider
    plan_id = SAFEPAY_PLAN_IDS.get((product, tier), "")
    if not plan_id:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "payment_setup_required",
                "configured": False,
                "message": f"Safepay plan ID is missing for {PRODUCT_CATALOG[product]['name']} {tier}. Configure the plan ID in environment variables.",
            },
        )
    try:
        resp = httpx.post(
            f"{SAFEPAY_HOST}/order/payments/v3/",
            headers={"Authorization": f"Bearer {SAFEPAY_SECRET_KEY}", "Content-Type": "application/json"},
            json={
                "merchant_api_key": SAFEPAY_SECRET_KEY,
                "intent": "CYBERSOURCE",
                "mode": "subscription",
                "plan_id": plan_id,
                "reference": reference,
                "redirect_url": f"{FRONTEND_URL}/dashboard?payment=return&ref={reference}",
                "cancel_url": f"{FRONTEND_URL}/dashboard?payment=cancelled&ref={reference}",
                "customer_email": user.email,
            },
            timeout=20.0,
        )
        if resp.status_code >= 400:
            logger.error("Safepay checkout failed (HTTP %s)", resp.status_code)
            raise HTTPException(status_code=502, detail="Safepay could not initialize checkout session.")
        payload = resp.json()
        data = payload.get("data") or {}
        token = str(data.get("token") or "")
        checkout_url = str(data.get("checkout_url") or f"{SAFEPAY_CHECKOUT_HOST}/checkout/pay?tracker={token}&env={SAFEPAY_ENV}")
    except httpx.HTTPError as exc:
        logger.error("Safepay transport error: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Could not reach Safepay checkout service.")

    order = PaymentOrder(
        reference=reference,
        user_id=user.id,
        product=product,
        tier=tier,
        provider="safepay",
        provider_session_id=token,
        amount_cents=amount_cents,
        currency="PKR",
        status="pending",
        checkout_url=checkout_url,
    )
    db.add(order)
    db.commit()
    return {
        "provider": "safepay",
        "reference": reference,
        "checkout_url": checkout_url,
        "status": "pending",
        "message": "Complete payment in Safepay Checkout. Access activates automatically once payment is verified.",
    }


@router.post("/webhook/stripe")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    if not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="Stripe webhook secret is not configured.")
    raw_body = await request.body()
    sig = request.headers.get("stripe-signature", "")
    if not verify_stripe_signature(raw_body, sig):
        raise HTTPException(status_code=401, detail="Invalid Stripe webhook signature.")
    try:
        event = json.loads(raw_body)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    event_id = str(event.get("id") or "")
    event_type = str(event.get("type") or "")
    obj = (event.get("data") or {}).get("object") or {}

    def _merged_metadata(*dicts: Any) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for d in dicts:
            if isinstance(d, dict):
                merged.update({str(k): v for k, v in d.items()})
        return merged

    # Stripe invoices expose subscription metadata under subscription_details
    # (and parent.subscription_details on newer API versions).
    sub_details = obj.get("subscription_details") or {}
    parent = obj.get("parent") or {}
    parent_details = (parent.get("subscription_details") or {}) if isinstance(parent, dict) else {}
    metadata = _merged_metadata(
        parent_details.get("metadata"),
        sub_details.get("metadata"),
        obj.get("metadata"),
    )
    reference = str(
        metadata.get("reference")
        or obj.get("client_reference_id")
        or ""
    ).strip()

    if event_type == "checkout.session.completed" and reference:
        payment_status = str(obj.get("payment_status") or "").lower()
        if payment_status not in {"paid", "no_payment_required"}:
            return {"received": True, "ignored": "payment_not_settled"}
        order = db.query(PaymentOrder).filter(PaymentOrder.reference == reference).first()
        if not order:
            return {"received": True, "ignored": "order_not_found"}
        if order.status == "paid":
            return {"received": True, "duplicate": True}
        activate_paid_from_verified_payment(db, order, event_id=event_id)
        return {"received": True, "activated": True, "reference": reference}

    if event_type == "invoice.paid":
        billing_reason = str(obj.get("billing_reason") or "").lower()
        order = db.query(PaymentOrder).filter(PaymentOrder.reference == reference).first() if reference else None
        if order is not None and order.status == "pending":
            # First recurring invoice settling before/alongside checkout.session.completed
            activate_paid_from_verified_payment(db, order, event_id=event_id)
            return {"received": True, "activated": True, "reference": reference}
        # Renewal charge: only extend on genuine subscription_cycle invoices so the
        # first-payment invoice.paid (subscription_create) never double-extends.
        if billing_reason == "subscription_cycle":
            user_id = int(metadata.get("user_id") or (order.user_id if order else 0) or 0)
            product = str(metadata.get("product") or (order.product if order else "")).lower().strip()
            tier = str(metadata.get("tier") or (order.tier if order else "")).strip().title()
            if user_id and product in PRODUCT_TIERS and tier in PRODUCT_TIERS[product]:
                snap = renew_paid_from_verified_payment(
                    db,
                    user_id=user_id,
                    product=product,
                    tier=tier,
                    provider="stripe",
                    amount_cents=int(order.amount_cents) if order else 0,
                    currency=str(order.currency) if order else STRIPE_CURRENCY.upper(),
                    event_id=event_id,
                    payment_ref=f"stripe_inv_{str(obj.get('id') or event_id)}"[:80],
                )
                return {"received": True, "renewed": True, "reference": reference or snap.get("product")}
        return {"received": True, "ignored": "not_a_renewal"}

    if event_type == "customer.subscription.deleted":
        sub_meta = obj.get("metadata") or {}
        user_id = int(sub_meta.get("user_id") or 0)
        product = str(sub_meta.get("product") or "").lower().strip()
        if user_id and product in PRODUCT_TIERS:
            mark_subscription_cancelled_at_gateway(db, user_id, product, event_id=event_id)
            return {"received": True, "cancelled": True, "product": product}
        return {"received": True, "ignored": "subscription_metadata_missing"}

    return {"received": True}


@router.post("/webhook/safepay")
async def safepay_webhook(request: Request, db: Session = Depends(get_db)):
    if not SAFEPAY_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="Safepay webhook secret is not configured.")
    raw_body = await request.body()
    sig = request.headers.get("x-sfpy-signature", "")
    if not verify_safepay_hmac(raw_body, sig):
        raise HTTPException(status_code=401, detail="Invalid Safepay webhook signature.")
    try:
        event = json.loads(raw_body)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    event_id = str(request.headers.get("x-sfpy-event-id") or event.get("id") or "")
    event_type = str(request.headers.get("x-sfpy-event-type") or event.get("type") or "").lower()
    data = event.get("data") or {}
    reference = str(data.get("reference") or "").strip()
    tx_status = str(data.get("transaction_status") or "").upper()

    success_types = {
        "subscription.payment.succeeded",
        "subscription.payment_succeeded",
        "payment.succeeded",
        "authorization.succeeded",
    }
    if event_type in success_types and reference:
        if tx_status and tx_status not in {"COMPLETE", "COMPLETED", "SUCCEEDED", "SUCCESS"}:
            return {"received": True, "ignored": "non_success_status"}
        order = db.query(PaymentOrder).filter(PaymentOrder.reference == reference).first()
        if not order:
            # Recurring Safepay charges may carry the subscription/token id rather
            # than the original checkout reference — try matching it directly.
            sub_ref = str(data.get("subscription_id") or data.get("order_token") or data.get("token") or "").strip()
            if sub_ref:
                order = (
                    db.query(PaymentOrder)
                    .filter(PaymentOrder.provider_session_id == sub_ref)
                    .order_by(PaymentOrder.id.desc())
                    .first()
                )
        if not order:
            return {"received": True, "ignored": "order_not_found"}
        if order.status == "paid":
            # A successful subscription.* event on an already-paid order is a
            # monthly renewal — extend the paid period instead of duplicating.
            if event_type.startswith("subscription."):
                renew_paid_from_verified_payment(
                    db,
                    user_id=order.user_id,
                    product=order.product,
                    tier=order.tier,
                    provider="safepay",
                    amount_cents=int(order.amount_cents or 0),
                    currency=order.currency or "PKR",
                    event_id=event_id or str(data.get("transaction_id") or data.get("payment_id") or ""),
                    payment_ref=f"safepay_ren_{secrets.token_hex(6)}",
                )
                return {"received": True, "renewed": True, "reference": order.reference}
            return {"received": True, "duplicate": True}
        activate_paid_from_verified_payment(db, order, event_id=event_id)
        return {"received": True, "activated": True, "reference": reference}

    return {"received": True}
