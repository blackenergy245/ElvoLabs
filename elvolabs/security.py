"""Security utilities: bcrypt password hashing, session-backed JWT, cookies, CSRF guard, rate limiting."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse

import bcrypt
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from elvolabs.config import (
    ALLOWED_ORIGINS,
    COOKIE_NAME,
    COOKIE_SECURE,
    SESSION_SECRET,
    TOKEN_TTL_HOURS,
)
from elvolabs.database import get_db
from elvolabs.models import AuthSession, User


# ---------------------------------------------------------------------------
# Password hashing & validation (bcrypt)
# ---------------------------------------------------------------------------

_COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "1234567890",
    "qwerty123", "letmein123", "admin123", "welcome1", "welcome123",
    "elvolabs123", "carbon123", "scholar123",
}


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        # Support bcrypt hashes (primary) and legacy CarbonOS scrypt hashes seamlessly
        if password_hash.startswith(("$2a$", "$2b$", "$2y$")):
            return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
        if "." in password_hash:
            salt_s, digest_s = password_hash.split(".", 1)
            salt = base64.urlsafe_b64decode(salt_s.encode())
            expected = base64.urlsafe_b64decode(digest_s.encode())
            actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
            return hmac.compare_digest(actual, expected)
        return False
    except Exception:
        return False


def validate_password_strength(password: str) -> Optional[str]:
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be at most 128 characters long."
    if password.lower() in _COMMON_PASSWORDS:
        return "That password is too common. Please choose a more unique password."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must include both letters and numbers."
    return None


# ---------------------------------------------------------------------------
# Client IP, hashing, rate limiting
# ---------------------------------------------------------------------------

def client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def hmac_hash(value: str) -> str:
    return hmac.new(SESSION_SECRET.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)


def check_rate_limit(key: str, max_events: int, window_seconds: int) -> bool:
    """In-memory sliding window rate limiter. Returns True if allowed, False if throttled."""
    now = time.time()
    cutoff = now - window_seconds
    events = [t for t in _RATE_BUCKETS[key] if t > cutoff]
    if len(events) >= max_events:
        _RATE_BUCKETS[key] = events
        return False
    events.append(now)
    _RATE_BUCKETS[key] = events
    return True


def reset_rate_limits() -> None:
    """Used by automated tests."""
    _RATE_BUCKETS.clear()


# ---------------------------------------------------------------------------
# JWT + DB-backed session tokens
# ---------------------------------------------------------------------------

def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def create_signed_token(user_id: int, email: str, role: str, jti: str, expires_at: datetime) -> str:
    now = int(time.time())
    exp = int(expires_at.timestamp())
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url(
        json.dumps(
            {"sub": str(user_id), "email": email, "role": role, "jti": jti, "iat": now, "exp": exp},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing = f"{header}.{payload}"
    sig = _b64url(hmac.new(SESSION_SECRET.encode("utf-8"), signing.encode("utf-8"), hashlib.sha256).digest())
    return f"{signing}.{sig}"


def decode_signed_token(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed token")
        header_b64, payload_b64, sig_b64 = parts
        signing = f"{header_b64}.{payload_b64}"
        expected = _b64url(hmac.new(SESSION_SECRET.encode("utf-8"), signing.encode("utf-8"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig_b64, expected):
            raise ValueError("Bad signature")
        data = json.loads(_b64url_decode(payload_b64))
        if int(data.get("exp", 0)) < int(time.time()):
            raise ValueError("Token expired")
        if not data.get("sub") or not data.get("jti"):
            raise ValueError("Missing claims")
        return data
    except Exception as exc:
        raise ValueError("Invalid or expired session") from exc


def issue_session(db: Session, user: User, request: Request, response: Response) -> tuple[str, datetime]:
    jti = secrets.token_hex(24)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=TOKEN_TTL_HOURS)
    sess = AuthSession(
        user_id=user.id,
        token_jti=jti,
        ip_hash=hmac_hash(client_ip(request)),
        user_agent=(request.headers.get("user-agent") or "")[:290],
        expires_at=expires_at,
    )
    db.add(sess)
    user.last_login_at = now
    db.commit()

    token = create_signed_token(user.id, user.email, user.role, jti, expires_at)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=TOKEN_TTL_HOURS * 3600,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path="/",
    )
    return token, expires_at


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=COOKIE_NAME, path="/", samesite="lax", httponly=True, secure=COOKIE_SECURE)


def _extract_token(request: Request) -> tuple[Optional[str], bool]:
    """Return (token, from_cookie)."""
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer "):
        tok = auth.split(" ", 1)[1].strip()
        if tok:
            return tok, False
    cookie_tok = request.cookies.get(COOKIE_NAME)
    if cookie_tok:
        return cookie_tok, True
    return None, False


def _verify_same_origin(request: Request) -> None:
    """Protect cookie-authenticated state-changing requests against CSRF."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin") or ""
    referer = request.headers.get("referer") or ""
    source = origin or referer
    if not source:
        return
    src_parsed = urlparse(source)
    src_host = (src_parsed.netloc or "").lower()
    req_host = (request.headers.get("host") or "").lower()
    if src_host and req_host and src_host == req_host:
        return
    src_origin = f"{src_parsed.scheme}://{src_parsed.netloc}".rstrip("/").lower()
    allowed_lower = {o.lower() for o in ALLOWED_ORIGINS}
    if src_origin in allowed_lower:
        return
    raise HTTPException(status_code=403, detail="Cross-origin request blocked by CSRF protection.")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token, from_cookie = _extract_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")
    if from_cookie:
        _verify_same_origin(request)
    try:
        claims = decode_signed_token(token)
        user_id = int(claims["sub"])
        jti = str(claims["jti"])
    except Exception:
        raise HTTPException(status_code=401, detail="Your session is invalid or expired. Please sign in again.")

    now = datetime.now(timezone.utc)
    sess = db.query(AuthSession).filter(AuthSession.token_jti == jti, AuthSession.user_id == user_id).first()
    if not sess or sess.revoked_at is not None:
        raise HTTPException(status_code=401, detail="Your session has been signed out or revoked.")
    exp = sess.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="Account not found.")
    if user.disabled:
        raise HTTPException(status_code=403, detail="This account has been disabled. Please contact support.")
    return user


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    try:
        return get_current_user(request, db)
    except HTTPException:
        return None


def require_admin(user: User = Depends(get_current_user)) -> User:
    if (user.role or "").lower() != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


def revoke_token(db: Session, request: Request) -> None:
    token, _ = _extract_token(request)
    if not token:
        return
    try:
        claims = decode_signed_token(token)
        jti = str(claims.get("jti") or "")
        if jti:
            sess = db.query(AuthSession).filter(AuthSession.token_jti == jti).first()
            if sess and sess.revoked_at is None:
                sess.revoked_at = datetime.now(timezone.utc)
                db.commit()
    except Exception:
        return
