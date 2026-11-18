from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.platform.config import Config
from app.platform.errors import Conflict, Forbidden, NotFound, ServicePaused, ValidationError
from app.relationships.models import ManagedRelationship

RELATION_TYPES = {"coach", "parent", "friend", "other"}
DEFAULT_MANAGED_AGE = 18
DEFAULT_MANAGED_LEVEL = "easy"
DEFAULT_MANAGED_PLAN = "ppl_3day"


def managed_display_name(session: Session, user_id: str) -> str | None:
    return session.scalar(
        select(ManagedRelationship.name).where(
            ManagedRelationship.managed_user_id == user_id,
            ManagedRelationship.status.in_(("active", "paused")),
        ).limit(1)
    )


def is_managed_account(session: Session, user_id: str) -> bool:
    return session.scalar(
        select(ManagedRelationship.id).where(
            ManagedRelationship.managed_user_id == user_id,
            ManagedRelationship.status.in_(("active", "paused")),
        ).limit(1)
    ) is not None


def is_service_paused(session: Session, user_id: str) -> bool:
    return session.scalar(
        select(ManagedRelationship.id).where(
            ManagedRelationship.managed_user_id == user_id,
            ManagedRelationship.status == "paused",
        ).limit(1)
    ) is not None


def _check_profile(age, level, plan_code) -> None:
    from app.gym.models import LEVELS, PLAN_CODES

    if isinstance(age, bool) or not isinstance(age, int) or not 1 <= age <= 120:
        raise ValidationError("Age must be a whole number between 1 and 120.")
    if level not in LEVELS:
        raise ValidationError(f"level must be one of {', '.join(LEVELS)}.")
    if plan_code not in PLAN_CODES:
        raise ValidationError(f"plan_code must be one of {', '.join(PLAN_CODES)}.")


def create_invite(session: Session, manager_user_id: str, relation_type: str, name: str, profile: dict | None = None) -> dict:
    """Creates the pending person. With `profile` ({age, level, plan_code}) the person and the plan choices are saved together:
    a bad age, level or plan refuses the whole request and nothing is created."""
    if profile is not None:
        _check_profile(profile.get("age"), profile.get("level"), profile.get("plan_code"))
    if relation_type not in RELATION_TYPES:
        raise ValidationError(f"relation_type must be one of {sorted(RELATION_TYPES)}.")
    name = (name or "").strip()
    if not name:
        raise ValidationError("Enter their name.")
    if len(name) > 100:
        raise ValidationError("Name must be 100 characters or fewer.")
    if "<" in name or ">" in name:
        raise ValidationError("Name cannot contain '<' or '>'.")
    if is_managed_account(session, manager_user_id):
        raise Forbidden("This account is managed by someone else, so it can't create plans for other people.")
    row = ManagedRelationship(
        manager_user_id=manager_user_id, relation_type=relation_type, name=name,
        status="pending", invite_token=secrets.token_urlsafe(32),
    )
    if profile is not None:
        row.pending_age, row.pending_level, row.pending_plan_code = profile["age"], profile["level"], profile["plan_code"]
    session.add(row)
    session.flush()
    return _out(row)


def list_my_relationships(session: Session, manager_user_id: str) -> list[dict]:
    rows = session.scalars(
        select(ManagedRelationship)
        .where(ManagedRelationship.manager_user_id == manager_user_id)
        .order_by(ManagedRelationship.created_at.desc())
    ).all()
    return [_out(r) for r in rows]


def set_pending_profile(session: Session, manager_user_id: str, relationship_id: str, *,
                        age, level, plan_code) -> dict:
    row = session.get(ManagedRelationship, relationship_id)
    if row is None or row.manager_user_id != manager_user_id:
        raise NotFound("No such managed relationship.")
    if row.status != "pending":
        raise Conflict("This invite has already been claimed.")
    _check_profile(age, level, plan_code)
    row.pending_age, row.pending_level, row.pending_plan_code = age, level, plan_code
    session.flush()
    return {"age": age, "level": level, "plan_code": plan_code}


def open_invite(session: Session, cfg: Config, invite_token: str, device_id: str):
    from app.auth import tokens as tk
    from app.auth.models import User
    from app.auth.passwords import hash_password
    from app.gym import service as gym_service

    row = session.scalar(
        select(ManagedRelationship)
        .where(ManagedRelationship.invite_token == invite_token)
        .with_for_update()
    )
    if row is None:
        raise NotFound("Unknown invite link.")
    if row.status == "revoked":
        raise Forbidden("This link has been revoked by whoever created it.")
    if row.status == "paused":
        raise ServicePaused()

    if row.status == "pending":
        user = User(email=f"managed+{secrets.token_hex(12)}@managed.invalid",
                    password_hash=hash_password(secrets.token_urlsafe(24)))
        session.add(user)
        session.flush()
        gym_service.onboard(
            session, user.id,
            age=row.pending_age if row.pending_age is not None else DEFAULT_MANAGED_AGE,
            level=row.pending_level or DEFAULT_MANAGED_LEVEL,
            plan_code=row.pending_plan_code or DEFAULT_MANAGED_PLAN)
        row.pending_age = row.pending_level = row.pending_plan_code = None
        row.managed_user_id = user.id
        row.status = "active"
        row.accepted_at = datetime.now(timezone.utc)
        session.flush()
    else:
        user = session.get(User, row.managed_user_id)
        if user is None:
            raise NotFound("The linked account no longer exists.")

    access, access_exp, _ = tk.issue_access_token(cfg, user.id)
    raw_refresh, refresh_row = tk.issue_refresh_token(session, cfg, user.id, device_id)
    pair = tk.TokenPair(access, raw_refresh, access_exp, refresh_row.expires_at)
    return pair, user, row


def _own_row_locked(session: Session, manager_user_id: str, relationship_id: str) -> ManagedRelationship:
    row = session.scalar(select(ManagedRelationship).where(ManagedRelationship.id == relationship_id).with_for_update())
    if row is None or row.manager_user_id != manager_user_id:
        raise NotFound("No such managed relationship.")
    return row


def pause_service(session: Session, manager_user_id: str, relationship_id: str) -> dict:
    """Pause service: the person's link and sign-in stop working (they see "Access paused") until the manager starts it again."""
    row = _own_row_locked(session, manager_user_id, relationship_id)
    if row.status == "paused":
        return _out(row)                                   # a second tap changes nothing
    if row.status != "active":
        raise Conflict("Only a person who has opened their link can be paused.")
    row.status = "paused"
    session.flush()
    return _out(row)


def start_service(session: Session, manager_user_id: str, relationship_id: str) -> dict:
    row = _own_row_locked(session, manager_user_id, relationship_id)
    if row.status == "active":
        return _out(row)
    if row.status != "paused":
        raise Conflict("Only a paused person can be started again.")
    row.status = "active"
    session.flush()
    return _out(row)


def revoke_relationship(session: Session, manager_user_id: str, relationship_id: str,
                        hard_delete: bool = False, sign_out: bool = False) -> str | None:
    row = session.get(ManagedRelationship, relationship_id)
    if row is None or row.manager_user_id != manager_user_id:
        raise NotFound("No such managed relationship.")
    to_sign_out = row.managed_user_id if sign_out else None
    if to_sign_out == manager_user_id:
        to_sign_out = None
    if hard_delete or row.status == "revoked":
        session.delete(row)
    else:
        row.status = "revoked"
        row.revoked_at = datetime.now(timezone.utc)
    if to_sign_out is not None:
        from app.auth import tokens as tk
        from app.auth.models import DevicePushToken
        tk.revoke_all_refresh_tokens(session, to_sign_out)
        session.query(DevicePushToken).filter(
            DevicePushToken.user_id == to_sign_out
        ).delete(synchronize_session=False)
    return to_sign_out


def clear_revoked_relationships(session: Session, manager_user_id: str) -> int:
    res = session.execute(delete(ManagedRelationship).where(
        ManagedRelationship.manager_user_id == manager_user_id,
        ManagedRelationship.status == "revoked"))
    return res.rowcount or 0


def require_active_relationship(session: Session, manager_user_id: str,
                                managed_user_id: str) -> ManagedRelationship:
    row = session.scalar(
        select(ManagedRelationship).where(
            ManagedRelationship.manager_user_id == manager_user_id,
            ManagedRelationship.managed_user_id == managed_user_id,
            ManagedRelationship.status == "active",
        )
    )
    if row is None:
        raise Forbidden("No active managed relationship with this user.")
    return row


def get_managed_activity(session: Session, manager_user_id: str, relationship_id: str) -> dict:
    from app.gym import service as gym_service

    row = session.get(ManagedRelationship, relationship_id)
    if row is None or row.manager_user_id != manager_user_id:
        raise NotFound("No such managed relationship.")
    if row.status != "active" or row.managed_user_id is None:
        raise Forbidden("This relationship is not active.")
    uid = row.managed_user_id
    return {
        "name": row.name, "relation_type": row.relation_type, "managed_user_id": uid,
        "profile": gym_service.profile_out(gym_service.get_profile(session, uid)),
        "streak": gym_service.streak(session, uid),
        "today": gym_service.today_view(session, uid),
        "recent_activity": gym_service.history(session, uid, days=30),
    }


def _out(row: ManagedRelationship) -> dict:
    return {
        "id": row.id, "manager_user_id": row.manager_user_id,
        "managed_user_id": row.managed_user_id, "name": row.name,
        "relation_type": row.relation_type,
        "status": row.status, "invite_token": row.invite_token,
        "created_at": row.created_at.isoformat(),
        "accepted_at": row.accepted_at.isoformat() if row.accepted_at else None,
        "pending_age": row.pending_age, "pending_level": row.pending_level,
        "pending_plan_code": row.pending_plan_code,
    }
