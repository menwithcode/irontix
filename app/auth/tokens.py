from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.models import RefreshToken, User
from app.platform import redis_clients as rc
from app.platform.config import Config
from app.platform.errors import Revoked, Unauthorized


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    access_expires_at: datetime
    refresh_expires_at: datetime


def issue_access_token(cfg: Config, user_id: str) -> tuple[str, datetime, str]:
    issued = now_utc()
    expires = issued + cfg.access_token_ttl
    jti = str(uuid.uuid4())
    payload = {
        "sub": user_id,
        "jti": jti,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
    }
    token = jwt.encode(
        payload,
        cfg.jwt_keys[cfg.jwt_current_kid],
        algorithm="HS256",
        headers={"kid": cfg.jwt_current_kid},
    )
    return token, expires, jti


def decode_access_token(cfg: Config, token: str) -> dict:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise Unauthorized("Malformed token") from exc

    kid = header.get("kid")
    secret = cfg.jwt_keys.get(kid) if kid else None
    if secret is None:
        raise Unauthorized("Unknown signing key")

    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized("Access token expired") from exc
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid token") from exc

    if not claims.get("jti"):
        raise Unauthorized("Token missing jti")
    return claims


def assert_not_revoked(claims: dict) -> None:
    r = rc.durable()
    jti, user_id, issued_at = claims["jti"], claims["sub"], claims["iat"]

    pipe = r.pipeline()
    pipe.exists(rc.key_revoked_jwt(jti))
    pipe.get(rc.key_tokens_valid_after(user_id))
    denylisted, valid_after = pipe.execute()

    if denylisted:
        raise Revoked("This session was ended")

    if valid_after is not None and int(issued_at) < int(float(valid_after)):
        raise Revoked("This session was ended")


def denylist_access_token(claims: dict) -> None:
    ttl = int(claims["exp"]) - int(now_utc().timestamp())
    if ttl > 0:
        rc.durable().setex(rc.key_revoked_jwt(claims["jti"]), ttl, "1")


def set_tokens_valid_after(user_id: str, cfg: Config, when: datetime | None = None) -> None:
    when = when or now_utc()
    rc.durable().setex(
        rc.key_tokens_valid_after(user_id),
        cfg.access_token_ttl + timedelta(minutes=5),
        str(int(when.timestamp())),
    )


def issue_refresh_token(
    session: Session,
    cfg: Config,
    user_id: str,
    device_id: str,
    *,
    chain_started_at: datetime | None = None,
) -> tuple[str, RefreshToken]:
    raw = secrets.token_urlsafe(48)
    issued = now_utc()
    row = RefreshToken(
        user_id=user_id,
        token_hash=hash_token(raw),
        device_id=device_id,
        expires_at=issued + cfg.refresh_token_ttl,
        chain_started_at=chain_started_at or issued,
    )
    session.add(row)
    return raw, row


def revoke_all_refresh_tokens(session: Session, user_id: str) -> int:
    rows = session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        )
    ).all()
    stamp = now_utc()
    for row in rows:
        row.revoked_at = stamp
    return len(rows)


class TheftDetected(Exception):

    def __init__(self, user_id: str, reason: str):
        super().__init__(reason)
        self.user_id = user_id
        self.reason = reason


def rotate_refresh_token(
    session: Session, cfg: Config, raw_token: str, device_id: str
) -> tuple[TokenPair, User]:
    token_hash = hash_token(raw_token)
    row = session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    if row is None:
        raise Unauthorized("Unknown refresh token")

    now = now_utc()

    if row.revoked_at is not None:
        raise TheftDetected(row.user_id, "revoked token presented")

    if row.rotated_at is not None:
        same_device = row.device_id == device_id
        if same_device and row.in_grace(now):
            fresh = session.scalar(
                select(RefreshToken)
                .where(
                    RefreshToken.user_id == row.user_id,
                    RefreshToken.device_id == device_id,
                    RefreshToken.rotated_at.is_(None),
                    RefreshToken.revoked_at.is_(None),
                )
                .order_by(RefreshToken.created_at.desc())
                .with_for_update()
            )
            if fresh is not None:
                user = session.get(User, row.user_id)
                access, access_exp, _ = issue_access_token(cfg, row.user_id)
                raw_new, new_row = issue_refresh_token(
                    session, cfg, row.user_id, device_id,
                    chain_started_at=fresh.chain_started_at,
                )
                fresh.rotated_at = now
                fresh.grace_until = now + cfg.refresh_grace
                return (
                    TokenPair(access, raw_new, access_exp, new_row.expires_at),
                    user,
                )
        reason = (
            "reused from a different device" if not same_device
            else "reused after grace period expired"
        )
        raise TheftDetected(row.user_id, reason)

    if row.expires_at <= now:
        raise Unauthorized("Refresh token expired")

    if now - row.chain_started_at >= cfg.refresh_absolute_cap:
        row.revoked_at = now
        raise Unauthorized("Session expired — please sign in again")

    if row.device_id != device_id:
        raise TheftDetected(row.user_id, "presented from a different device")

    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Account unavailable")

    row.rotated_at = now
    row.grace_until = now + cfg.refresh_grace
    raw_new, new_row = issue_refresh_token(
        session, cfg, user.id, device_id, chain_started_at=row.chain_started_at
    )
    access, access_exp, _ = issue_access_token(cfg, user.id)
    return TokenPair(access, raw_new, access_exp, new_row.expires_at), user
