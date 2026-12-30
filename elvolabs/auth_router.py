"""Central authentication and profile router for ElvoLabs."""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from elvolabs.config import FRONTEND_URL, POLICY_VERSION, RESEND_API_KEY, RESEND_FROM_EMAIL
from elvolabs.database import get_db
from elvolabs.models import AuthSession, PasswordResetToken, User, UserProfile
from elvolabs.security import (
    check_rate_limit,
    clear_session_cookie,
    client_ip,
    get_current_user,
    hash_password,
    hmac_hash,
    issue_session,
    revoke_token,
    validate_password_strength,
    verify_password,
)
from elvolabs.subscriptions import (
    ensure_carbonos_user_mapping,
    ensure_user_entitlements,
    get_entitlement_snapshot,
    sync_carbonos_user_plan,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/elvolabs/auth", tags=["ElvoLabs Auth"])


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=120)
    business_name: str = Field(default="", max_length=150)
    accept_policies: bool = False


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(default="", max_length=120)
    business_name: str = Field(default="", max_length=150)
    institution: str = Field(default="", max_length=160)
    department: str = Field(default="", max_length=120)
    job_title: str = Field(default="", max_length=120)
    bio: str = Field(default="", max_length=1000)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


def serialize_user_account(db: Session, user: User) -> dict:
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    carbon_snap = get_entitlement_snapshot(db, user.id, "carbonos")
    scholar_snap = get_entitlement_snapshot(db, user.id, "scholaros")
    career_snap = get_entitlement_snapshot(db, user.id, "elvocareer")
    display_name = user.full_name or user.business_name or user.email.split("@")[0]
    initials = "".join(part[0].upper() for part in display_name.split()[:2] if part) or "EL"
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "business_name": user.business_name or display_name,
        "display_name": display_name,
        "initials": initials,
        "role": user.role,
        "is_admin": user.role == "admin",
        "disabled": user.disabled,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "policy_acceptance": {
            "policy_version": user.policy_version,
            "terms_accepted_at": user.terms_accepted_at.isoformat() if user.terms_accepted_at else None,
            "privacy_acknowledged_at": user.privacy_acknowledged_at.isoformat() if user.privacy_acknowledged_at else None,
        },
        "profile": {
            "institution": profile.institution if profile else "",
            "department": profile.department if profile else "",
            "job_title": profile.job_title if profile else "",
            "bio": profile.bio if profile else "",
        },
        "entitlements": {
            "carbonos": carbon_snap,
            "scholaros": scholar_snap,
            "elvocareer": career_snap,
        },
    }


@router.post("/register", status_code=201)
def register(body: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if not check_rate_limit(f"elvo_reg:{ip}", max_events=10, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Too many registration attempts. Please try again later.")

    if not body.accept_policies:
        raise HTTPException(
            status_code=422,
            detail="Please agree to the Terms of Service and acknowledge the Privacy Policy to create an account.",
        )

    pw_err = validate_password_strength(body.password)
    if pw_err:
        raise HTTPException(status_code=422, detail=pw_err)

    email = body.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An ElvoLabs account with this email already exists.")

    full_name = body.full_name.strip()
    business_name = body.business_name.strip() or full_name or email.split("@")[0]
    accepted_at = datetime.now(timezone.utc)

    user = User(
        email=email,
        full_name=full_name,
        business_name=business_name,
        password_hash=hash_password(body.password),
        role="user",
        disabled=False,
        terms_accepted_at=accepted_at,
        privacy_acknowledged_at=accepted_at,
        policy_version=POLICY_VERSION,
    )
    db.add(user)
    db.flush()
    db.add(UserProfile(user_id=user.id))
    db.commit()
    db.refresh(user)

    # Create independent inactive entitlements for both products
    ents = ensure_user_entitlements(db, user.id)
    ensure_carbonos_user_mapping(db, user)
    sync_carbonos_user_plan(user, ents["carbonos"])

    token, expires_at = issue_session(db, user, request, response)
    return {
        "message": "Account created successfully.",
        "token": token,
        "expires_at": expires_at.isoformat(),
        "user": serialize_user_account(db, user),
    }


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    email = body.email.lower().strip()
    if not check_rate_limit(f"elvo_login_ip:{ip}", max_events=25, window_seconds=300):
        raise HTTPException(status_code=429, detail="Too many sign-in attempts. Please wait a few minutes.")
    if not check_rate_limit(f"elvo_login_email:{email}", max_events=12, window_seconds=300):
        raise HTTPException(status_code=429, detail="Too many sign-in attempts for this account. Please wait a few minutes.")

    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if user.disabled:
        raise HTTPException(status_code=403, detail="This account has been disabled. Please contact ElvoLabs support.")

    ents = ensure_user_entitlements(db, user.id)
    ensure_carbonos_user_mapping(db, user)
    sync_carbonos_user_plan(user, ents["carbonos"])

    token, expires_at = issue_session(db, user, request, response)
    return {
        "message": "Signed in successfully.",
        "token": token,
        "expires_at": expires_at.isoformat(),
        "user": serialize_user_account(db, user),
    }


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    revoke_token(db, request)
    clear_session_cookie(response)
    return {"message": "Signed out successfully."}


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"user": serialize_user_account(db, user)}


@router.patch("/profile")
def update_profile(body: ProfileUpdateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.full_name.strip():
        user.full_name = body.full_name.strip()
    if body.business_name.strip():
        user.business_name = body.business_name.strip()
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if not profile:
        profile = UserProfile(user_id=user.id)
        db.add(profile)
    profile.institution = body.institution.strip()
    profile.department = body.department.strip()
    profile.job_title = body.job_title.strip()
    profile.bio = body.bio.strip()
    db.commit()
    db.refresh(user)
    return {"message": "Profile updated successfully.", "user": serialize_user_account(db, user)}


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    err = validate_password_strength(body.new_password)
    if err:
        raise HTTPException(status_code=422, detail=err)
    user.password_hash = hash_password(body.new_password)
    # Revoke all active sessions on password change
    now = datetime.now(timezone.utc)
    db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)).update(
        {"revoked_at": now}
    )
    db.commit()
    return {"message": "Password changed successfully. Please sign in again."}


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    email = body.email.lower().strip()
    if not check_rate_limit(f"elvo_forgot:{ip}", 8, 3600) or not check_rate_limit(f"elvo_forgot_e:{email}", 3, 3600):
        raise HTTPException(status_code=429, detail="Too many password reset requests. Try again later.")

    generic = "If an account exists for that email, a password reset link has been sent."
    user = db.query(User).filter(User.email == email).first()
    if not user or user.disabled:
        return {"message": generic}

    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)
    ).update({"used_at": now})
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hmac_hash(raw_token),
            expires_at=now + timedelta(minutes=30),
        )
    )
    db.commit()

    if RESEND_API_KEY and RESEND_FROM_EMAIL:
        link = f"{FRONTEND_URL}/login?reset={raw_token}"
        try:
            httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json={
                    "from": RESEND_FROM_EMAIL,
                    "to": [email],
                    "subject": "Reset your ElvoLabs password",
                    "text": f"Reset your ElvoLabs password (expires in 30 minutes):\n{link}",
                },
                timeout=15.0,
            )
        except Exception as exc:
            logger.warning("Password reset email failed: %s", type(exc).__name__)
    else:
        logger.info("Password reset token generated for %s (Resend email not configured).", email)

    return {"message": generic}


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    if not check_rate_limit(f"elvo_reset:{client_ip(request)}", 15, 3600):
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")
    err = validate_password_strength(body.password)
    if err:
        raise HTTPException(status_code=422, detail=err)

    th = hmac_hash(body.token)
    now = datetime.now(timezone.utc)
    row = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == th).first()
    if not row or row.used_at is not None:
        raise HTTPException(status_code=400, detail="This reset link is invalid or already used.")
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp < now:
        raise HTTPException(status_code=400, detail="This reset link has expired. Request a new one.")

    user = db.query(User).filter(User.id == row.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Account not found.")
    user.password_hash = hash_password(body.password)
    row.used_at = now
    db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)).update(
        {"revoked_at": now}
    )
    db.commit()
    return {"message": "Password updated successfully. You can now sign in."}
