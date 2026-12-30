"""
app/password_reset.py — "Forgot password" flow for Carbon OS.

Design (accuracy- and security-first):
  * POST /api/auth/forgot   -> always answers with the same generic message (no account enumeration).
  * POST /api/auth/reset    -> exchanges a single-use token for a new password.
  * Tokens are 256-bit random values. Only an HMAC of the token is stored, never the token itself.
  * Tokens expire after RESET_TTL_MINUTES, are single-use, and any older tokens for the user are revoked
    whenever a new one is issued or a password is changed.
  * Per-IP and per-email rate limits (in-process limiter from app.security).
  * Email is sent through Resend, the same provider used for research reports
    (RESEND_API_KEY + RESEND_FROM_EMAIL). Set CARBON_APP_URL to your public site URL (e.g. https://carbonos.example).
  * For local development only: CARBON_DEV_RETURN_RESET_LINK=1 returns the link in the API response
    instead of emailing it. Never enable that in production.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field

logger = logging.getLogger(__name__)
RESEND_API_URL = "https://api.resend.com/emails"
RESET_TTL_MINUTES = 30
GENERIC = "If an account exists for that email, a password reset link is on its way. It expires in 30 minutes."


class ForgotBody(BaseModel):
    email: EmailStr


class ResetBody(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=10, max_length=128)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def ensure_reset_tables(connect: Callable[[], Any]) -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS password_resets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TEXT NOT NULL,
                used_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_password_resets_user ON password_resets(user_id, created_at);
            """
        )
        conn.commit()


def _email_html(link: str, business: str) -> str:
    safe_link = html.escape(link, quote=True)
    name = html.escape(business or "there")
    return (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f4f6f8;font-family:Arial,sans-serif;color:#17202a">'
        '<main style="max-width:520px;margin:auto;background:#fff;padding:28px;border-radius:12px">'
        '<p style="font-size:12px;letter-spacing:1px;color:#64748b;font-weight:bold">CARBON OS</p>'
        f"<h1 style=\"font-size:22px\">Reset your password</h1><p>Hi {name}, we received a request to reset your Carbon OS password.</p>"
        f'<p><a href="{safe_link}" style="display:inline-block;background:#2fbf94;color:#06201a;font-weight:bold;padding:12px 22px;border-radius:99px;text-decoration:none">Choose a new password</a></p>'
        f"<p style=\"font-size:13px;color:#64748b\">This link expires in {RESET_TTL_MINUTES} minutes and works once. "
        "If you did not request this, you can safely ignore this email; your password will not change.</p>"
        f'<p style="font-size:12px;color:#94a3b8;word-break:break-all">Or paste this link into your browser:<br>{safe_link}</p>'
        "</main></body></html>"
    )


def create_password_reset_router(
    *,
    connect: Callable[[], Any],
    secret_key: str,
    client_ip: Callable[[Request], str],
    rate_limit: Callable[[str, int, int], bool],
    hash_password: Callable[[str], str],
    password_strength_problem: Callable[[str], str | None],
) -> APIRouter:
    router = APIRouter()

    def token_hash(token: str) -> str:
        return hmac.new(secret_key.encode(), token.encode(), hashlib.sha256).hexdigest()

    def app_url(request: Request) -> str:
        configured = os.getenv("CARBON_APP_URL", "").strip().rstrip("/")
        return configured or str(request.base_url).rstrip("/")

    @router.post("/api/auth/forgot")
    def forgot(body: ForgotBody, request: Request):
        ip = client_ip(request)
        email = body.email.lower().strip()
        if not rate_limit(f"forgot-ip:{ip}", 8, 3600) or not rate_limit(f"forgot-email:{email}", 3, 3600):
            raise HTTPException(status_code=429, detail="Too many reset requests. Please try again later.")
        with connect() as conn:
            user = conn.execute("SELECT id, business_name, disabled FROM users WHERE email = ?", (email,)).fetchone()
        if not user or user["disabled"]:
            return {"message": GENERIC}  # same answer whether or not the account exists
        token = secrets.token_urlsafe(32)
        with connect() as conn:
            conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (_fmt(_now()), user["id"]))
            conn.execute(
                "INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
                (user["id"], token_hash(token), _fmt(_now() + timedelta(minutes=RESET_TTL_MINUTES))),
            )
            conn.commit()
        link = f"{app_url(request)}/?reset={token}"
        if os.getenv("CARBON_DEV_RETURN_RESET_LINK") == "1":
            return {"message": GENERIC, "dev_reset_link": link}
        api_key = os.getenv("RESEND_API_KEY", "").strip()
        sender = os.getenv("RESEND_FROM_EMAIL", "").strip()
        if not api_key or not sender:
            logger.error("Password reset requested but RESEND_API_KEY / RESEND_FROM_EMAIL are not configured.")
            return {"message": GENERIC}
        try:
            r = httpx.post(
                RESEND_API_URL,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "from": sender, "to": [email], "subject": "Reset your Carbon OS password",
                    "text": f"Reset your Carbon OS password (link expires in {RESET_TTL_MINUTES} minutes, works once):\n{link}\n\nIf you did not request this, ignore this email.",
                    "html": _email_html(link, user["business_name"]),
                },
                timeout=15.0,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            logger.error("Reset email failed (%s)", type(exc).__name__)
        return {"message": GENERIC}

    @router.get("/api/auth/reset/check")
    def check(token: str):
        with connect() as conn:
            row = conn.execute("SELECT expires_at, used_at FROM password_resets WHERE token_hash = ?", (token_hash(token),)).fetchone()
        ok = bool(row and not row["used_at"] and row["expires_at"] >= _fmt(_now()))
        return {"valid": ok}

    @router.post("/api/auth/reset")
    def reset(body: ResetBody, request: Request):
        if not rate_limit(f"reset-ip:{client_ip(request)}", 15, 3600):
            raise HTTPException(status_code=429, detail="Too many attempts. Please try again later.")
        problem = password_strength_problem(body.password)
        if problem:
            raise HTTPException(status_code=422, detail=problem)
        th = token_hash(body.token)
        with connect() as conn:
            row = conn.execute("SELECT id, user_id, expires_at, used_at FROM password_resets WHERE token_hash = ?", (th,)).fetchone()
            if not row or row["used_at"] or row["expires_at"] < _fmt(_now()):
                raise HTTPException(status_code=400, detail="This reset link is invalid or has expired. Request a new one.")
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.password), row["user_id"]))
            conn.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (_fmt(_now()), row["user_id"]))
            conn.commit()
        return {"message": "Password updated. You can now sign in with your new password."}

    return router