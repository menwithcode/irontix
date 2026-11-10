from datetime import timedelta

import pytest

from app.auth import service, tokens as tk
from app.auth.models import RefreshToken, User
from app.auth.passwords import DUMMY_PASSWORD_HASH, hash_password, verify_password
from app.platform import redis_clients as rc
from app.platform.config import load_config
from app.platform.db import session_scope
from app.platform.errors import RateLimited, Unauthorized, ValidationError


def _cfg():
    return load_config()


def test_dummy_password_hash_is_a_real_verifiable_argon2_hash():
    assert DUMMY_PASSWORD_HASH.startswith("$argon2")
    assert verify_password(DUMMY_PASSWORD_HASH, "not-a-real-password-timing-safety-constant")
    assert not verify_password(DUMMY_PASSWORD_HASH, "wrong")


def test_set_tokens_valid_after_ttl_tracks_configured_access_token_ttl(make_user):
    user = make_user()
    cfg = _cfg()
    tk.set_tokens_valid_after(user["user_id"], cfg)
    ttl = rc.durable().ttl(rc.key_tokens_valid_after(user["user_id"]))
    expected = int((cfg.access_token_ttl + timedelta(minutes=5)).total_seconds())
    assert ttl > 0
    assert ttl <= expected
    assert ttl > expected - 10


def test_refresh_rotation_still_works_normally_with_the_row_lock(make_user):
    import uuid
    unique = uuid.uuid4().hex[:8]
    with session_scope() as s:
        u = User(email=f"rotate.{unique}@example.com", password_hash=hash_password("A-good-long-passphrase-123"))
        s.add(u)
        s.flush()
        cfg = _cfg()
        raw_refresh, _row = tk.issue_refresh_token(s, cfg, u.id, "device-1")
        pair, user = tk.rotate_refresh_token(s, cfg, raw_refresh, "device-1")
        assert user.id == u.id
        assert pair.refresh_token != raw_refresh


def test_logout_does_not_revoke_another_users_refresh_token():
    import uuid
    unique = uuid.uuid4().hex[:8]
    with session_scope() as s:
        victim = User(email=f"victim.{unique}@example.com",
                      password_hash=hash_password("A-good-long-passphrase-123"))
        attacker = User(email=f"attacker.{unique}@example.com",
                        password_hash=hash_password("A-good-long-passphrase-123"))
        s.add_all([victim, attacker])
        s.flush()
        victim_id, attacker_id = victim.id, attacker.id
        cfg = _cfg()
        raw_refresh, row = tk.issue_refresh_token(s, cfg, victim_id, "victim-device")
        s.flush()
        row_id = row.id

    import time
    fake_claims = {"sub": attacker_id, "jti": f"fake-{unique}", "exp": int(time.time()) + 60}
    with session_scope() as s:
        service.logout(s, fake_claims, raw_refresh)

    with session_scope() as s:
        row = s.get(RefreshToken, row_id)
        assert row.revoked_at is None


def test_delete_account_succeeds_with_typed_delete(make_user):
    user = make_user()
    cfg = _cfg()
    with session_scope() as s:
        service.delete_account(s, cfg, user["user_id"], confirm="DELETE")

    with session_scope() as s:
        u = s.get(User, user["user_id"])
        assert u.deleted_at is not None


def test_delete_account_purges_data_and_frees_email_for_reregistration(make_user, client, google_signup):
    from app.gym.models import GymPlanEntry, GymProfile
    from sqlalchemy import func, select

    user = make_user()
    user_id = user["user_id"]
    cfg = _cfg()
    with session_scope() as s:
        email = s.get(User, user_id).email
        assert s.get(GymProfile, user_id) is not None
        assert s.scalar(select(func.count()).select_from(GymPlanEntry).where(GymPlanEntry.user_id == user_id)) > 0

    with session_scope() as s:
        service.delete_account(s, cfg, user_id, confirm="DELETE")

    with session_scope() as s:
        assert s.get(GymProfile, user_id) is None
        assert s.scalar(select(func.count()).select_from(GymPlanEntry).where(GymPlanEntry.user_id == user_id)) == 0

    new_user_data = google_signup(email, "device-new-signup")
    assert new_user_data["user_id"] != user_id
    with session_scope() as s:
        assert s.get(User, new_user_data["user_id"]).email == email
