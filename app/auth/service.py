from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import tokens as tk
from app.auth.models import (
    DeletionRequest, DevicePushToken, RefreshToken, User,
)
from app.auth.passwords import (
    hash_password,
)
from app.platform.config import Config
from app.platform.errors import Conflict, Forbidden, Unauthorized, ValidationError

RESET_ACK = "If an account exists for that address, a reset link has been sent."


def _normalise_email(email: str) -> str:
    return email.strip().lower()


def _hash_user_id(user_id: str) -> str:
    return hashlib.sha256(user_id.encode()).hexdigest()


def google_login(session: Session, cfg: Config, info: dict, device_id: str
                 ) -> tuple[User, tk.TokenPair, bool]:
    from app.auth.passwords import hash_password

    if not info.get("email_verified"):
        raise ValidationError("Your Google email address is not verified.")
    sub = info["sub"]
    email = _normalise_email(info["email"])
    if len(email) > 320:
        raise ValidationError("Email address is too long.")

    is_new = False
    user = session.scalar(select(User).where(User.google_sub == sub))
    if user is None:
        user = session.scalar(select(User).where(User.email == email))
        if user is not None and user.is_active:
            user.google_sub = sub
            if user.email_verified_at is None:
                user.email_verified_at = tk.now_utc()
            session.flush()
        elif user is None:
            user = User(email=email, password_hash=hash_password(secrets.token_urlsafe(24)),
                        google_sub=sub, auth_provider="google", email_verified_at=tk.now_utc())
            session.add(user)
            try:
                session.flush()
                is_new = True
            except IntegrityError:
                session.rollback()
                user = (session.scalar(select(User).where(User.google_sub == sub))
                        or session.scalar(select(User).where(User.email == email)))
                if user is None:
                    raise Conflict("Could not create the account. Please try again.")
    if user is None or not user.is_active:
        raise Unauthorized("This account is not available.")

    access, access_exp, _ = tk.issue_access_token(cfg, user.id)
    raw_refresh, refresh_row = tk.issue_refresh_token(session, cfg, user.id, device_id)
    return user, tk.TokenPair(access, raw_refresh, access_exp, refresh_row.expires_at), is_new


def refresh(session: Session, cfg: Config, raw_refresh: str,
            device_id: str) -> tuple[User, tk.TokenPair]:
    try:
        pair, user = tk.rotate_refresh_token(session, cfg, raw_refresh, device_id)
    except tk.TheftDetected as theft:
        handle_theft(session, cfg, theft.user_id, theft.reason)
        raise Unauthorized(
            "Your session was ended for security reasons. Please sign in again."
        ) from theft
    return user, pair


def handle_theft(session: Session, cfg: Config, user_id: str, reason: str) -> None:
    tk.revoke_all_refresh_tokens(session, user_id)
    session.query(DevicePushToken).filter(
        DevicePushToken.user_id == user_id
    ).delete(synchronize_session=False)
    session.commit()

    tk.set_tokens_valid_after(user_id, cfg)

    import logging
    logging.getLogger("security").critical(
        "refresh_token_theft_detected user_id=%s reason=%s", user_id, reason
    )
    try:
        from flask import g
        from app.platform.db import session_scope
        from app.platform.models import record_issue
        with session_scope() as issue_session:
            record_issue(
                issue_session, issue_type="session_theft",
                message=f"Refresh token theft detected: {reason}",
                user_id=user_id, request_id=getattr(g, "request_id", None),
            )
    except Exception:
        logging.getLogger("security").exception(
            "Failed to record theft detection as an issue (user_id=%s)", user_id
        )


def logout(session: Session, claims: dict, raw_refresh: str | None, device_id: str | None = None) -> None:
    tk.denylist_access_token(claims)
    if not raw_refresh and device_id:
        # No refresh token was sent: end every refresh token of this device, so a sign-out that forgot (or failed to
        # send) the token still cannot be used again. Other devices are untouched.
        for row in session.scalars(select(RefreshToken).where(
                RefreshToken.user_id == claims["sub"], RefreshToken.device_id == device_id, RefreshToken.revoked_at.is_(None))):
            row.revoked_at = tk.now_utc()
    if raw_refresh:
        row = session.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == tk.hash_token(raw_refresh)
            )
        )
        if row is not None and row.user_id == claims["sub"] and row.revoked_at is None:
            row.revoked_at = tk.now_utc()


def logout_all(session: Session, cfg: Config, claims: dict) -> int:
    """Sign out on every device: all refresh tokens end, and every access token issued up to now is refused. The
    'valid after' time is the next whole second, so a token issued in this same second is refused too."""
    tk.denylist_access_token(claims)
    n = tk.revoke_all_refresh_tokens(session, claims["sub"])
    tk.set_tokens_valid_after(claims["sub"], cfg, tk.now_utc() + timedelta(seconds=1))
    return n


def _purge_user_data(session: Session, user_id: str) -> None:
    from app.relationships.models import (
        ManagedRelationship,
    )
    rel_ids = session.scalars(
        select(ManagedRelationship.id).where(
            or_(ManagedRelationship.manager_user_id == user_id,
                ManagedRelationship.managed_user_id == user_id)
        )
    ).all()
    if rel_ids:
        session.execute(
            delete(ManagedRelationship).where(ManagedRelationship.id.in_(rel_ids))
        )

    from app.gym.service import purge_user_gym_data
    purge_user_gym_data(session, user_id)

    session.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))
    session.execute(delete(DevicePushToken).where(DevicePushToken.user_id == user_id))


def delete_account(session: Session, cfg: Config, user_id: str, *, confirm: str = "",
                   pitr_days: int = 35) -> None:
    from app.relationships.service import is_managed_account

    user = session.get(User, user_id)
    if user is None or not user.is_active:
        return
    if is_managed_account(session, user_id):
        raise Forbidden(
            "This account is managed by someone else — only they can delete it."
        )
    if (confirm or "").strip().upper() != "DELETE":
        raise ValidationError("Type DELETE to confirm deleting your account.")

    now = tk.now_utc()
    user.deleted_at = now
    user.email = f"deleted_{user.id}_{int(now.timestamp())}@deleted.invalid"
    user.google_sub = None

    tk.revoke_all_refresh_tokens(session, user_id)
    tk.set_tokens_valid_after(user_id, cfg)

    _purge_user_data(session, user_id)

    session.add(DeletionRequest(
        user_id_hash=_hash_user_id(user_id),
        completed_at=now,
        purge_after=now,
    ))
