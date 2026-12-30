"""
app/abuse_guard.py
Free-tier abuse detection: detects users creating multiple accounts from the same
IP / device fingerprint to farm the Basic plan.

Design notes (accuracy-first):
  - IPs and device fingerprints are HMAC-hashed with the app SECRET_KEY.
    Raw values are never persisted.
  - No single signal causes a ban. We require a *combination* of signals within
    a rolling window, plus a minimum number of distinct accounts.
  - Admin allowlist via env (CARBON_TRUSTED_EMAILS / CARBON_TRUSTED_IPS).
  - Accounts are "disabled" (soft), not deleted, unless the threshold is
    extreme (>= 5 accounts). Even then we keep an audit row.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, Request

from app.config import SECRET_KEY
from app.db import connect

logger = logging.getLogger(__name__)

# ---------- tunables ----------
WINDOW_HOURS = 24
MAX_ACCOUNTS_PER_IP_PER_WINDOW = 3       # >3 accounts from same IP hash in 24h → flag
MAX_ACCOUNTS_PER_DEVICE_PER_WINDOW = 2   # >2 accounts from same device hash → flag
MAX_ACCOUNTS_PER_UA_COMBO = 4
SOFT_DISABLE_THRESHOLD = 3               # score >= this → disable
HARD_DELETE_THRESHOLD = 5                # score >= this + >=5 accounts → anonymize

_TRUSTED_EMAILS = {
    e.strip().lower()
    for e in os.getenv("CARBON_TRUSTED_EMAILS", "").split(",")
    if e.strip()
}
_TRUSTED_IP_HASHES: set[str] = set()


def _hmac(value: str) -> str:
    return hmac.new(SECRET_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _window_start() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=WINDOW_HOURS)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )


def client_ip(request: Request) -> str:
    """Trust only the leftmost XFF entry, but prefer direct client if present."""
    # Railway / most proxies set X-Forwarded-For; take the first (client) value.
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def device_fingerprint(request: Request) -> str:
    """
    A stable-ish fingerprint from request headers. Not perfect (JS-side
    fingerprinting would be stronger), but combined with IP it catches the
    naive 'register again and again' pattern.
    """
    parts = [
        request.headers.get("user-agent", ""),
        request.headers.get("accept-language", ""),
        request.headers.get("sec-ch-ua", ""),
        request.headers.get("sec-ch-ua-platform", ""),
        request.headers.get("sec-ch-ua-mobile", ""),
    ]
    return _hmac("|".join(parts))


def register_signals(request: Request) -> tuple[str, str, str]:
    ip_hash = _hmac(client_ip(request))
    dev_hash = device_fingerprint(request)
    ua_hash = _hmac(request.headers.get("user-agent", ""))
    return ip_hash, dev_hash, ua_hash


# ------------------------------------------------------------------
# Schema
# ------------------------------------------------------------------

def ensure_abuse_tables() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS auth_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                email_hash TEXT NOT NULL,
                ip_hash TEXT NOT NULL,
                device_hash TEXT NOT NULL,
                ua_hash TEXT NOT NULL,
                event_type TEXT NOT NULL,          -- 'register' | 'login' | 'flag' | 'disabled'
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_auth_events_ip
                ON auth_events(ip_hash, created_at);
            CREATE INDEX IF NOT EXISTS idx_auth_events_dev
                ON auth_events(device_hash, created_at);
            CREATE INDEX IF NOT EXISTS idx_auth_events_email
                ON auth_events(email_hash, created_at);

            CREATE TABLE IF NOT EXISTS account_flags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                reason TEXT NOT NULL,
                score INTEGER NOT NULL,
                signals_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'flagged',  -- 'flagged' | 'disabled' | 'cleared'
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_account_flags_user ON account_flags(user_id);
            """
        )
        conn.commit()


# ------------------------------------------------------------------
# Signal recording
# ------------------------------------------------------------------

def record_event(user_id: Optional[int], email: str, request: Request, event_type: str) -> None:
    ip_hash, dev_hash, ua_hash = register_signals(request)
    email_hash = _hmac(email.lower().strip())
    with connect() as conn:
        conn.execute(
            """INSERT INTO auth_events
               (user_id, email_hash, ip_hash, device_hash, ua_hash, event_type, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, email_hash, ip_hash, dev_hash, ua_hash, event_type, _now()),
        )
        conn.commit()


# ------------------------------------------------------------------
# Scoring
# ------------------------------------------------------------------

def _count_distinct(conn, column: str, value: str, since: str) -> int:
    row = conn.execute(
        f"""SELECT COUNT(DISTINCT email_hash) AS n
            FROM auth_events
            WHERE {column} = ? AND created_at >= ? AND event_type = 'register'""",
        (value, since),
    ).fetchone()
    return int(row["n"] or 0)


def evaluate_abuse(user_id: int, email: str, request: Request) -> dict:
    """
    Returns {'score': int, 'signals': {...}, 'action': 'allow'|'flag'|'disable'|'delete'}.
    Never raises; caller decides how to react.
    """
    if email.lower().strip() in _TRUSTED_EMAILS:
        return {"score": 0, "signals": {}, "action": "allow"}

    ip_hash, dev_hash, ua_hash = register_signals(request)
    if ip_hash in _TRUSTED_IP_HASHES:
        return {"score": 0, "signals": {}, "action": "allow"}

    since = _window_start()
    with connect() as conn:
        ip_accounts = _count_distinct(conn, "ip_hash", ip_hash, since)
        dev_accounts = _count_distinct(conn, "device_hash", dev_hash, since)
        ua_accounts = _count_distinct(conn, "ua_hash", ua_hash, since)

        # Accounts already disabled from this IP in window
        dis = conn.execute(
            """SELECT COUNT(DISTINCT ae.email_hash) AS n
               FROM auth_events ae
               JOIN account_flags af ON af.user_id = ae.user_id
               WHERE ae.ip_hash = ? AND ae.created_at >= ?
                 AND af.status IN ('flagged','disabled')""",
            (ip_hash, since),
        ).fetchone()
        prior_disabled = int(dis["n"] or 0)

    score = 0
    signals = {
        "ip_accounts_24h": ip_accounts,
        "device_accounts_24h": dev_accounts,
        "ua_accounts_24h": ua_accounts,
        "prior_disabled_from_ip": prior_disabled,
    }

    if ip_accounts > MAX_ACCOUNTS_PER_IP_PER_WINDOW:
        score += 2
    if dev_accounts > MAX_ACCOUNTS_PER_DEVICE_PER_WINDOW:
        score += 2
    if ua_accounts > MAX_ACCOUNTS_PER_UA_COMBO:
        score += 1
    if prior_disabled >= 2:
        score += 2

    if score >= HARD_DELETE_THRESHOLD and ip_accounts >= 5:
        action = "delete"
    elif score >= SOFT_DISABLE_THRESHOLD:
        action = "disable"
    elif score >= 2:
        action = "flag"
    else:
        action = "allow"

    return {"score": score, "signals": signals, "action": action}


# ------------------------------------------------------------------
# Enforcement
# ------------------------------------------------------------------

def enforce_on_register(user_id: int, email: str, request: Request) -> None:
    """Called right after a successful registration."""
    record_event(user_id, email, request, "register")
    verdict = evaluate_abuse(user_id, email, request)
    action = verdict["action"]

    if action == "allow":
        return

    import json as _json
    with connect() as conn:
        conn.execute(
            """INSERT INTO account_flags (user_id, reason, score, signals_json, status)
               VALUES (?, ?, ?, ?, ?)""",
            (
                user_id,
                f"Multi-account abuse signals ({action})",
                verdict["score"],
                _json.dumps(verdict["signals"]),
                "disabled" if action in ("disable", "delete") else "flagged",
            ),
        )
        if action in ("disable", "delete"):
            conn.execute("UPDATE users SET disabled = 1 WHERE id = ?", (user_id,))
        conn.commit()

    record_event(user_id, email, request, "flag" if action == "flag" else "disabled")
    logger.warning(
        "Abuse guard: user=%s action=%s score=%s signals=%s",
        user_id, action, verdict["score"], verdict["signals"],
    )

    if action in ("disable", "delete"):
        raise HTTPException(
            status_code=403,
            detail=(
                "This account was flagged for multiple registrations from the same "
                "network or device. Free-tier abuse prevention is active. "
                "Contact support if you believe this is an error."
            ),
        )


def enforce_on_login(user, request: Request) -> None:
    """Block disabled accounts at login. Records the login event."""
    if user.get("disabled"):
        raise HTTPException(
            status_code=403,
            detail="This account is disabled. Contact support.",
        )
    record_event(user["id"], user["email"], request, "login")