"""
app/subscriptions.py
Manual bank-transfer subscription system for CarbonOS.

Public surface:
  - create_subscriptions_router(current_user_dependency, plan_limits)
  - expire_stale_subscriptions()          # idempotent; safe to call on a loop
  - bootstrap_admin_from_env()            # one-time, idempotent
  - check_subscription_valid(user_row)    # used to force-downgrade expired on-read
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config import INITIAL_ADMIN_EMAILS, SUBSCRIPTION_PERIOD_DAYS
from app.db import connect
from app.security import is_admin

logger = logging.getLogger(__name__)

PLAN_COLUMN = "plan"  # users.plan


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------
def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        s = str(s).replace("T", " ").replace("Z", "")
        return datetime.strptime(s.split(".")[0], "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc
        )
    except Exception:
        return None


def _add_days(base: datetime | None, days: int) -> str:
    base = base or datetime.now(timezone.utc)
    return (base + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# Admin bootstrap
# ---------------------------------------------------------------------------
def bootstrap_admin_from_env() -> None:
    """Promote any emails in CARBON_INITIAL_ADMIN_EMAILS. Idempotent."""
    if not INITIAL_ADMIN_EMAILS:
        return
    with connect() as conn:
        for email in INITIAL_ADMIN_EMAILS:
            conn.execute(
                "UPDATE users SET role='admin' WHERE lower(email)=?",
                (email,),
            )
        conn.commit()


# ---------------------------------------------------------------------------
# Expiration sweep  (call from a background thread / cron / on-startup + on-read)
# ---------------------------------------------------------------------------
def expire_stale_subscriptions() -> int:
    """
    Downgrade to Basic any active subscription whose expires_at is in the past.
    Preserves all user data; only changes plan + status.
    Returns number of users downgraded.
    """
    now = _now_iso()
    downgraded = 0
    with connect() as conn:
        rows = conn.execute(
            """SELECT s.reference, s.user_id, s.plan, s.expires_at
               FROM subscriptions s
               WHERE s.status='active' AND s.expires_at IS NOT NULL
                 AND s.expires_at < ?""",
            (now,),
        ).fetchall()
        for r in rows:
            conn.execute(
                "UPDATE subscriptions SET status='expired', updated_at=? "
                "WHERE reference=?",
                (now, r["reference"]),
            )
            # Only downgrade if they don't have another active sub
            other = conn.execute(
                """SELECT 1 FROM subscriptions
                   WHERE user_id=? AND status='active'
                     AND (expires_at IS NULL OR expires_at >= ?)
                   LIMIT 1""",
                (r["user_id"], now),
            ).fetchone()
            if not other:
                conn.execute(
                    "UPDATE users SET plan='Basic' WHERE id=? AND plan != 'Basic'",
                    (r["user_id"],),
                )
            conn.execute(
                """INSERT INTO subscription_audit (user_id, actor_id, action, details_json)
                   VALUES (?, NULL, 'auto_expired', ?)""",
                (r["user_id"], json.dumps({
                    "reference": r["reference"],
                    "plan": r["plan"],
                    "expires_at": r["expires_at"],
                })),
            )
            conn.execute(
                """INSERT INTO notifications (user_id, kind, message)
                   VALUES (?, 'subscription_expired', ?)""",
                (r["user_id"],
                 f"Your {r['plan']} subscription has expired. Your account is now on "
                 f"the Basic plan. Contact us on WhatsApp to renew."),
            )
            downgraded += 1
        conn.commit()
    if downgraded:
        logger.info("Subscription sweep: downgraded %d user(s) to Basic", downgraded)
    return downgraded


# ---------------------------------------------------------------------------
# On-read guard: if the user's plan claims to be paid but they have no
# active subscription, force them to Basic immediately (belt-and-suspenders).
# ---------------------------------------------------------------------------
def reconcile_user_plan(user_row: dict) -> dict:
    if str(user_row.get("plan") or "Basic").lower() == "basic":
        return user_row
    now = _now_iso()
    with connect() as conn:
        active = conn.execute(
            """SELECT plan, expires_at FROM subscriptions
               WHERE user_id=? AND status='active'
                 AND (expires_at IS NULL OR expires_at >= ?)
               ORDER BY created_at DESC LIMIT 1""",
            (user_row["id"], now),
        ).fetchone()
        if active and active["plan"] == user_row["plan"]:
            return user_row
        # Either no active sub, or it names a different plan → trust the sub
        new_plan = active["plan"] if active else "Basic"
        conn.execute("UPDATE users SET plan=? WHERE id=?",
                     (new_plan, user_row["id"]))
        conn.commit()
        user_row = {**user_row, "plan": new_plan}
    return user_row


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class ActivateBody(BaseModel):
    user_id: int
    plan: str = Field(pattern="^(Pro|Business)$")
    amount: float = Field(gt=0)
    currency: str = Field(default="PKR", max_length=8)
    transaction_reference: str = Field(min_length=2, max_length=200)
    notes: str = Field(default="", max_length=1000)
    start_date: str | None = None   # ISO; default = now


class ExtendBody(BaseModel):
    user_id: int
    days: int = Field(default=SUBSCRIPTION_PERIOD_DAYS, ge=1, le=365)


class ChangePlanBody(BaseModel):
    user_id: int
    new_plan: str = Field(pattern="^(Pro|Business)$")
    amount: float | None = None
    transaction_reference: str | None = None
    notes: str = Field(default="", max_length=1000)


class RevokeBody(BaseModel):
    user_id: int
    reason: str = Field(default="", max_length=500)


# ---------------------------------------------------------------------------
# Router factory
# ---------------------------------------------------------------------------
def create_subscriptions_router(
    *,
    current_user_dependency: Callable[..., Any],
    plan_limits: dict[str, dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    def admin_dep(user=Depends(current_user_dependency)):
        if not is_admin(user):
            raise HTTPException(status_code=403, detail="Admin access required.")
        return user

    def _get_user_or_404(conn, user_id: int) -> dict:
        row = conn.execute(
            "SELECT id, email, business_name, plan, role, created_at, disabled "
            "FROM users WHERE id=?", (user_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="User not found.")
        return dict(row)

    def _log(conn, user_id, actor_id, action, details):
        conn.execute(
            """INSERT INTO subscription_audit (user_id, actor_id, action, details_json)
               VALUES (?, ?, ?, ?)""",
            (user_id, actor_id, action, json.dumps(details)),
        )

    # ----------------------------- ADMIN -----------------------------
    @router.get("/api/admin/overview")
    def admin_overview(admin=Depends(admin_dep)):
        now = _now_iso()
        with connect() as conn:
            total_users = conn.execute(
                "SELECT COUNT(*) n FROM users WHERE disabled=0").fetchone()["n"]
            active_pro = conn.execute(
                """SELECT COUNT(DISTINCT user_id) n FROM subscriptions
                   WHERE status='active' AND plan='Pro'
                     AND (expires_at IS NULL OR expires_at>=?)""", (now,)).fetchone()["n"]
            active_biz = conn.execute(
                """SELECT COUNT(DISTINCT user_id) n FROM subscriptions
                   WHERE status='active' AND plan='Business'
                     AND (expires_at IS NULL OR expires_at>=?)""", (now,)).fetchone()["n"]
            expired = conn.execute(
                "SELECT COUNT(*) n FROM subscriptions WHERE status='expired'"
            ).fetchone()["n"]
            pending = conn.execute(
                """SELECT COUNT(*) n FROM subscriptions WHERE status='pending'"""
            ).fetchone()["n"]
            recent = conn.execute(
                """SELECT s.reference, s.plan, s.expires_at, u.email, u.business_name
                   FROM subscriptions s JOIN users u ON u.id=s.user_id
                   WHERE s.status='active'
                   ORDER BY s.updated_at DESC LIMIT 8""").fetchall()
        return {
            "total_users": total_users,
            "active_pro": active_pro,
            "active_business": active_biz,
            "expired_subscriptions": expired,
            "pending_requests": pending,
            "recent_activations": [dict(r) for r in recent],
        }

    @router.get("/api/admin/subscriptions")
    def admin_list_subscriptions(admin=Depends(admin_dep), q: str = ""):
        now = _now_iso()
        sql = """
        SELECT u.id AS user_id, u.email, u.business_name, u.plan AS account_plan,
               u.disabled, u.role,
               s.reference, s.plan AS sub_plan, s.status AS sub_status,
               s.started_at, s.expires_at, s.created_at, s.updated_at
        FROM users u
        LEFT JOIN subscriptions s ON s.reference = (
            SELECT reference FROM subscriptions
            WHERE user_id=u.id
            ORDER BY (status='active') DESC, created_at DESC LIMIT 1
        )
        """
        params: tuple = ()
        if q.strip():
            sql += " WHERE lower(u.email) LIKE ? OR lower(u.business_name) LIKE ?"
            like = f"%{q.strip().lower()}%"
            params = (like, like)
        sql += " ORDER BY u.id DESC LIMIT 500"
        with connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {"now": now, "users": [dict(r) for r in rows]}

    @router.get("/api/admin/payments")
    def admin_payments(admin=Depends(admin_dep), user_id: int | None = None):
        sql = """
        SELECT p.*, u.email, u.business_name,
               a.email AS verified_by_email
        FROM payments p
        JOIN users u ON u.id=p.user_id
        LEFT JOIN users a ON a.id=p.verified_by
        """
        params: tuple = ()
        if user_id is not None:
            sql += " WHERE p.user_id=?"
            params = (user_id,)
        sql += " ORDER BY p.id DESC LIMIT 500"
        with connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {"payments": [dict(r) for r in rows]}

    @router.get("/api/admin/audit")
    def admin_audit(admin=Depends(admin_dep), user_id: int | None = None):
        sql = """SELECT sa.*, u.email, a.email AS actor_email
                 FROM subscription_audit sa
                 JOIN users u ON u.id=sa.user_id
                 LEFT JOIN users a ON a.id=sa.actor_id"""
        params: tuple = ()
        if user_id is not None:
            sql += " WHERE sa.user_id=?"
            params = (user_id,)
        sql += " ORDER BY sa.id DESC LIMIT 500"
        with connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {"audit": [dict(r) for r in rows]}

    # --------------------------- ACTIVATE ----------------------------
    @router.post("/api/admin/subscriptions/activate")
    def activate(body: ActivateBody, admin=Depends(admin_dep)):
        with connect() as conn:
            user = _get_user_or_404(conn, body.user_id)
            now = datetime.now(timezone.utc)
            start = _parse_iso(body.start_date) or now
            end = _add_days(start, SUBSCRIPTION_PERIOD_DAYS)
            ref = f"manual_{body.user_id}_{int(now.timestamp())}"

            try:
                conn.execute("BEGIN")
                conn.execute(
                    """INSERT INTO subscriptions
                       (reference, user_id, plan, plan_id, status,
                        started_at, expires_at, activated_by,
                        created_at, updated_at)
                       VALUES (?, ?, ?, 'manual', 'active', ?, ?, ?, ?, ?)""",
                    (ref, body.user_id, body.plan,
                     start.strftime("%Y-%m-%d %H:%M:%S"), end,
                     admin["id"], _now_iso(), _now_iso()),
                )
                conn.execute(
                    """INSERT INTO payments
                       (user_id, subscription_reference, plan, amount, currency,
                        transaction_reference, verified_by, verified_at,
                        period_start, period_end, notes)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (body.user_id, ref, body.plan, body.amount, body.currency,
                     body.transaction_reference, admin["id"], _now_iso(),
                     start.strftime("%Y-%m-%d %H:%M:%S"), end, body.notes),
                )
                conn.execute("UPDATE users SET plan=? WHERE id=?",
                             (body.plan, body.user_id))
                _log(conn, body.user_id, admin["id"], "activated",
                     {"plan": body.plan, "amount": body.amount,
                      "txn": body.transaction_reference,
                      "expires_at": end, "reference": ref})
                conn.execute(
                    """INSERT INTO notifications (user_id, kind, message)
                       VALUES (?, 'subscription_active', ?)""",
                    (body.user_id,
                     f"Your {body.plan} subscription is now active until {end} UTC."),
                )
                conn.commit()
            except HTTPException:
                conn.rollback(); raise
            except Exception as exc:
                conn.rollback()
                logger.exception("Activation failed: %s", type(exc).__name__)
                raise HTTPException(500, "Activation failed; no changes were saved.")

        return {"message": f"{user['email']} activated on {body.plan} until {end}.",
                "reference": ref, "expires_at": end}

    # ---------------------------- EXTEND -----------------------------
    @router.post("/api/admin/subscriptions/extend")
    def extend(body: ExtendBody, admin=Depends(admin_dep)):
        now = datetime.now(timezone.utc)
        with connect() as conn:
            user = _get_user_or_404(conn, body.user_id)
            sub = conn.execute(
                """SELECT * FROM subscriptions
                   WHERE user_id=? AND status='active'
                   ORDER BY created_at DESC LIMIT 1""",
                (body.user_id,),
            ).fetchone()
            if not sub:
                raise HTTPException(400, "User has no active subscription to extend.")
            base = _parse_iso(sub["expires_at"]) or now
            if base < now:
                base = now
            new_end = _add_days(base, body.days)
            conn.execute(
                "UPDATE subscriptions SET expires_at=?, updated_at=? WHERE reference=?",
                (new_end, _now_iso(), sub["reference"]),
            )
            _log(conn, body.user_id, admin["id"], "extended",
                 {"days": body.days, "new_expiry": new_end,
                  "reference": sub["reference"]})
            conn.execute(
                """INSERT INTO notifications (user_id, kind, message)
                   VALUES (?, 'subscription_extended', ?)""",
                (body.user_id,
                 f"Your {sub['plan']} subscription has been extended to {new_end} UTC."),
            )
            conn.commit()
        return {"message": f"Extended {user['email']} to {new_end}.",
                "expires_at": new_end}

    # -------------------------- CHANGE PLAN --------------------------
    @router.post("/api/admin/subscriptions/change-plan")
    def change_plan(body: ChangePlanBody, admin=Depends(admin_dep)):
        now = datetime.now(timezone.utc)
        with connect() as conn:
            user = _get_user_or_404(conn, body.user_id)
            sub = conn.execute(
                """SELECT * FROM subscriptions
                   WHERE user_id=? AND status='active'
                   ORDER BY created_at DESC LIMIT 1""",
                (body.user_id,),
            ).fetchone()
            if not sub:
                raise HTTPException(400, "User has no active subscription to change.")
            end = sub["expires_at"] or _add_days(now, SUBSCRIPTION_PERIOD_DAYS)
            conn.execute(
                "UPDATE subscriptions SET plan=?, updated_at=? WHERE reference=?",
                (body.new_plan, _now_iso(), sub["reference"]),
            )
            conn.execute("UPDATE users SET plan=? WHERE id=?",
                         (body.new_plan, body.user_id))
            if body.amount and body.transaction_reference:
                conn.execute(
                    """INSERT INTO payments
                       (user_id, subscription_reference, plan, amount, currency,
                        transaction_reference, verified_by, verified_at,
                        period_start, period_end, notes)
                       VALUES (?, ?, ?, ?, 'PKR', ?, ?, ?, ?, ?, ?)""",
                    (body.user_id, sub["reference"], body.new_plan,
                     body.amount, body.transaction_reference,
                     admin["id"], _now_iso(),
                     sub["started_at"], end, body.notes),
                )
            _log(conn, body.user_id, admin["id"], "changed_plan",
                 {"from": sub["plan"], "to": body.new_plan,
                  "reference": sub["reference"]})
            conn.execute(
                """INSERT INTO notifications (user_id, kind, message)
                   VALUES (?, 'subscription_changed', ?)""",
                (body.user_id,
                 f"Your subscription was changed to {body.new_plan}."),
            )
            conn.commit()
        return {"message": f"{user['email']} changed to {body.new_plan}."}

    # --------------------------- REVOKE ------------------------------
    @router.post("/api/admin/subscriptions/revoke")
    def revoke(body: RevokeBody, admin=Depends(admin_dep)):
        now = _now_iso()
        with connect() as conn:
            user = _get_user_or_404(conn, body.user_id)
            sub = conn.execute(
                """SELECT * FROM subscriptions
                   WHERE user_id=? AND status='active'
                   ORDER BY created_at DESC LIMIT 1""",
                (body.user_id,),
            ).fetchone()
            conn.execute(
                "UPDATE users SET plan='Basic' WHERE id=?", (body.user_id,))
            if sub:
                conn.execute(
                    """UPDATE subscriptions SET status='revoked', revoked_at=?,
                       updated_at=? WHERE reference=?""",
                    (now, now, sub["reference"]),
                )
            _log(conn, body.user_id, admin["id"], "revoked",
                 {"reason": body.reason,
                  "reference": sub["reference"] if sub else None})
            conn.execute(
                """INSERT INTO notifications (user_id, kind, message)
                   VALUES (?, 'subscription_revoked', ?)""",
                (body.user_id,
                 "Your paid subscription has been revoked. Your account is now on Basic."),
            )
            conn.commit()
        return {"message": f"Revoked paid access for {user['email']}."}

    @router.post("/api/admin/expire-now")
    def run_sweep(admin=Depends(admin_dep)):
        n = expire_stale_subscriptions()
        return {"downgraded": n}

    # --------------------- CUSTOMER-FACING VIEW ----------------------
    @router.get("/api/me/subscription")
    def my_subscription(user=Depends(current_user_dependency)):
        now = _now_iso()
        with connect() as conn:
            sub = conn.execute(
                """SELECT reference, plan, status, started_at, expires_at,
                          created_at, updated_at
                   FROM subscriptions WHERE user_id=?
                   ORDER BY (status='active') DESC, created_at DESC LIMIT 1""",
                (user["id"],),
            ).fetchone()
            notifs = conn.execute(
                """SELECT id, kind, message, created_at FROM notifications
                   WHERE user_id=? AND read_at IS NULL
                   ORDER BY id DESC LIMIT 5""",
                (user["id"],),
            ).fetchall()
        return {
            "plan": user["plan"],
            "subscription": dict(sub) if sub else None,
            "notifications": [dict(n) for n in notifs],
            "now": now,
            "period_days": SUBSCRIPTION_PERIOD_DAYS,
        }

    @router.post("/api/me/notifications/{notification_id}/ack")
    def ack_notification(notification_id: int,
                         user=Depends(current_user_dependency)):
        with connect() as conn:
            conn.execute(
                """UPDATE notifications SET read_at=? 
                   WHERE id=? AND user_id=?""",
                (_now_iso(), notification_id, user["id"]),
            )
            conn.commit()
        return {"ok": True}

    return router