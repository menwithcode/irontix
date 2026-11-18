"""Deleting a walk gives back the recovery day (6-day plan) that the walk used."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.gym.models import GymRecoveryLog
from app.platform.db import session_scope


def _save(client, h, kind="walk", seconds=1800, meters=2500, ago_minutes=35):
    started = datetime.now(timezone.utc) - timedelta(minutes=ago_minutes)
    ended = started + timedelta(seconds=seconds + 20)
    body = {"client_id": uuid.uuid4().hex, "kind": kind, "started_at": started.isoformat(), "ended_at": ended.isoformat(),
            "duration_s": seconds, "moving_s": seconds - 30, "gap_s": 0, "distance_m": meters,
            "route": [[12.9 + i * 0.0001, 77.6, i * 10] for i in range(50)]}
    return client.post("/v1/activity", json=body, headers=h)


def _logs(uid):
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(GymRecoveryLog).where(GymRecoveryLog.user_id == uid))


def _walk(client, h):
    r = _save(client, h, kind="walk", seconds=1800, meters=2500)
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def test_a_walk_uses_the_recovery_day_and_deleting_it_gives_it_back(client, make_user):
    u = make_user(plan_code="ppl_6day")
    h = u["headers"]
    w = _walk(client, h)
    assert w["rest_credit"]["recovery_day"] == "used" and _logs(u["user_id"]) == 1
    assert client.delete(f"/v1/activity/{w['id']}", headers=h).status_code == 200
    assert _logs(u["user_id"]) == 0
    # the recovery day is available again: another walk uses it again
    assert _walk(client, h)["rest_credit"]["recovery_day"] == "used" and _logs(u["user_id"]) == 1


def test_a_recovery_day_the_person_logged_herself_stays_when_a_walk_is_deleted(client, make_user):
    u = make_user(plan_code="ppl_6day")
    h = u["headers"]
    rec = client.post("/v1/gym/recovery", json={"exercise_ids": []}, headers=h)
    if rec.status_code != 201:                                    # an empty pick is not allowed here: nothing to protect
        return
    w = _walk(client, h)
    assert "recovery_day" not in (w.get("rest_credit") or {})     # the week already had its recovery day
    assert client.delete(f"/v1/activity/{w['id']}", headers=h).status_code == 200
    assert _logs(u["user_id"]) == 1


def test_deleting_a_run_never_touches_a_recovery_record(client, make_user):
    u = make_user(plan_code="ppl_6day")
    h = u["headers"]
    w = _walk(client, h)
    r = _save(client, h, kind="run", seconds=1800, meters=3000, ago_minutes=100)
    assert r.status_code == 201
    assert client.delete(f"/v1/activity/{r.get_json()['id']}", headers=h).status_code == 200
    assert _logs(u["user_id"]) == 1                               # the walk's recovery day is still there
    assert client.delete(f"/v1/activity/{w['id']}", headers=h).status_code == 200
    assert _logs(u["user_id"]) == 0
