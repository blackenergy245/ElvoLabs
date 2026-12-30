import base64
import hashlib
import hmac
import json
import secrets
import time
from app.config import SECRET_KEY, TOKEN_TTL_HOURS
import re
import time
from collections import defaultdict


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return base64.urlsafe_b64encode(salt).decode() + "." + base64.urlsafe_b64encode(digest).decode()


def verify_password(password: str, encoded: str) -> bool:
    try:
        salt_s, digest_s = encoded.split(".", 1)
        salt = base64.urlsafe_b64decode(salt_s.encode())
        expected = base64.urlsafe_b64decode(digest_s.encode())
        actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def create_token(user_id: int, email: str) -> str:
    now = int(time.time())
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps({"sub": str(user_id), "email": email, "iat": now, "exp": now + TOKEN_TTL_HOURS * 3600}, separators=(",", ":")).encode())
    signing = f"{header}.{payload}"
    signature = _b64(hmac.new(SECRET_KEY.encode(), signing.encode(), hashlib.sha256).digest())
    return f"{signing}.{signature}"


def decode_token(token: str) -> dict:
    try:
        header, payload, signature = token.split(".")
        signing = f"{header}.{payload}"
        expected = _b64(hmac.new(SECRET_KEY.encode(), signing.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid token signature")
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if int(data.get("exp", 0)) < int(time.time()):
            raise ValueError("Session expired")
        return data
    except Exception as exc:
        raise ValueError("Invalid or expired session") from exc

_PW_COMMON = {"password", "12345678", "qwerty123", "letmein", "admin123", "welcome1"}

def password_strength_problem(password: str) -> str | None:
    if len(password) < 10:
        return "Password must be at least 10 characters."
    if password.lower() in _PW_COMMON:
        return "That password is too common. Choose something unique."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain letters and numbers."
    return None


# --- in-memory rate limiter (per-process; fine for single-instance) ---
_RATE: dict[str, list[float]] = defaultdict(list)

def rate_limit(key: str, max_events: int, window_seconds: int) -> bool:
    """Returns True if allowed, False if throttled."""
    now = time.time()
    cutoff = now - window_seconds
    events = [t for t in _RATE[key] if t > cutoff]
    _RATE[key] = events
    if len(events) >= max_events:
        return False
    events.append(now)
    return True

# app/security.py  (append)
def is_admin(user) -> bool:
    try:
        return str((user["role"] if isinstance(user, dict) else user.role) or "").lower() == "admin"
    except Exception:
        return False
        