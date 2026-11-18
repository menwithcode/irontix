"""Odd input must get a normal 4xx answer, never a 500: ids too big for the database, NUL characters, extreme GPS times."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.platform.models import AppIssue
from app.platform.db import session_scope

NUL = chr(0)
BIG = ("2147483648", "3000000000", "99999999999999999999")


def _issues():
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(AppIssue)) or 0


# ---------------------------------------------------------------- Fix 1: ids too big for the database
@pytest.mark.parametrize("big", BIG)
def test_a_too_big_id_is_a_404_on_plan_activity_and_level_prompt_routes(client, make_user, big):
    h = make_user()["headers"]
    before = _issues()
    calls = [client.post(f"/v1/gym/plan/{big}/log", json={"sets": [{"reps": 8, "weight_kg": 20}]}, headers=h),
             client.put(f"/v1/gym/plan/{big}/log", json={"sets": [{"reps": 8, "weight_kg": 20}]}, headers=h),
             client.post(f"/v1/gym/plan/{big}/swap", json={"exercise_id": "0001"}, headers=h),
             client.delete(f"/v1/gym/plan/{big}", headers=h),
             client.get(f"/v1/gym/plan/{big}/alternatives", headers=h),
             client.post(f"/v1/gym/level-prompts/{big}/resolve", json={"action": "keep"}, headers=h),
             client.get(f"/v1/activity/{big}", headers=h),
             client.delete(f"/v1/activity/{big}", headers=h)]
    assert [r.status_code for r in calls] == [404] * len(calls)
    assert all(r.get_json()["error"]["code"] == "not_found" for r in calls)
    assert _issues() == before                                                    # no error row, no alert


def test_zero_and_negative_ids_are_404_and_normal_ids_still_work(client, make_user):
    h = make_user()["headers"]
    for bad in ("0", "-1"):
        assert client.delete(f"/v1/gym/plan/{bad}", headers=h).status_code == 404
    plan = client.get("/v1/gym/plan", headers=h).get_json()["days"]
    entry = plan["push"][0]["entry_id"]
    r = client.post(f"/v1/gym/plan/{entry}/log", json={"sets": [{"reps": 8, "weight_kg": plan["push"][0]["working_weight_kg"]}] * 3}, headers=h)
    assert r.status_code == 200
    assert client.get("/v1/gym/plan/%d/alternatives" % entry, headers=h).status_code == 200
    assert client.post("/v1/gym/level-prompts/1/resolve", json={"action": "keep"}, headers=h).status_code == 404    # not found, not a crash


# ---------------------------------------------------------------- Fix 2: NUL characters
def test_a_nul_character_is_refused_with_422_everywhere(client, make_user):
    h = make_user()["headers"]
    before = _issues()
    calls = [client.post("/v1/gym/plan", json={"exercise_id": "ab" + NUL + "cd"}, headers=h),
             client.post("/v1/gym/plan/1/swap", json={"exercise_id": "x" + NUL}, headers=h),
             client.post("/v1/gym/plan", json={"nested": [{"deep": {"k": "a" + NUL}}]}, headers=h),
             client.post("/v1/gym/plan", json={"a" + NUL: 1}, headers=h),
             client.get("/v1/gym/exercises?q=a%00b", headers=h),
             client.get("/v1/gym/exercises?muscle_group=chest&q=" + NUL, headers=h),
             client.post("/v1/activity", json={"client_id": "abcdefgh" + NUL}, headers=h),
             client.post("/v1/relationships/open", json={"token": "x" + NUL}),             # no login needed
             client.post("/v1/relationships", json={"name": "Asha" + NUL, "age": 30}, headers=h)]
    assert [r.status_code for r in calls] == [422] * len(calls)
    assert all(r.get_json()["error"]["code"] == "validation_failed" for r in calls)
    assert _issues() == before


def test_normal_text_with_emoji_accents_and_newlines_is_untouched(client, make_user):
    h = make_user()["headers"]
    r = client.post("/v1/gym/plan", json={"exercise_id": "café \U0001F4AA\nok"}, headers=h)
    assert r.status_code == 404                                                       # an unknown exercise, a normal answer
    assert client.get("/v1/gym/exercises?q=caf%C3%A9%20%F0%9F%92%AA", headers=h).status_code == 200


# ---------------------------------------------------------------- Fix 4: extreme GPS times
@pytest.mark.parametrize("started,ended", [
    ("0001-01-01T00:00:00+05:30", "0001-01-01T00:30:00+05:30"), ("9999-12-31T23:59:59-05:00", "9999-12-31T23:59:59-04:00"),
    ("0001-01-01T00:00:00Z", "0001-01-01T00:30:00Z"), ("9999-12-31T23:00:00Z", "9999-12-31T23:30:00Z"),
    ("0001-01-01T00:00:00-05:00", "0001-01-01T00:30:00-05:00"), ("9999-12-31T23:00:00+05:30", "9999-12-31T23:30:00+05:30")])
def test_extreme_gps_years_are_a_422_never_a_500(client, make_user, started, ended):
    h = make_user()["headers"]
    before = _issues()
    r = client.post("/v1/activity", json={"client_id": uuid.uuid4().hex, "kind": "run", "started_at": started, "ended_at": ended,
                                          "duration_s": 1800, "moving_s": 1700, "gap_s": 0, "distance_m": 5000, "route": []}, headers=h)
    assert r.status_code == 422, r.get_json()
    assert _issues() == before


def test_end_before_start_and_a_far_future_end_are_422_and_a_normal_save_works(client, make_user):
    h = make_user()["headers"]
    now = datetime.now(timezone.utc)

    def save(start, end):
        return client.post("/v1/activity", json={"client_id": uuid.uuid4().hex, "kind": "run", "started_at": start.isoformat(),
                                                 "ended_at": end.isoformat(), "duration_s": 1800, "moving_s": 1700, "gap_s": 0,
                                                 "distance_m": 5000, "route": [[12.9 + i * 0.0001, 77.6, i * 10] for i in range(50)]}, headers=h)
    assert save(now - timedelta(minutes=30), now - timedelta(minutes=60)).status_code == 422
    assert save(now + timedelta(days=2), now + timedelta(days=2, minutes=30)).status_code == 422
    assert save(now - timedelta(minutes=90), now - timedelta(minutes=60)).status_code in (200, 201)
