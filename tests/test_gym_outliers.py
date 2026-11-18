from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select

from app.gym import service
from app.gym.models import GymExercise, GymPlanEntry, GymProfile, GymSetLog
from app.platform.db import session_scope

WEEK = timedelta(days=7)


def _entry(uid, weight=45.0, target=8, review_from=None):
    wk = review_from or service._week_start(service.today_ist())
    with session_scope() as s:
        ex = s.scalars(select(GymExercise).where(GymExercise.load_type == "barbell_total", GymExercise.level == "medium",
                                                 GymExercise.is_curated.is_(True)).order_by(GymExercise.exercise_id)).first()
        e = GymPlanEntry(user_id=uid, day_category=ex.category, position=1, exercise_id=ex.exercise_id, sets=3,
                         target_reps=target, working_weight_kg=weight, added_week=wk - WEEK, last_review_week=wk)
        s.add(e)
        s.flush()
        prof = s.get(GymProfile, uid) or GymProfile(user_id=uid, level="easy", plan_code="ppl_3day")
        prof.onboarded_at = datetime(wk.year, wk.month, wk.day, 6, tzinfo=timezone.utc)     # windows start on the sign-up day: a Monday here
        s.add(prof)
        return e.id, ex.exercise_id


def _count(uid, ex_id, flag="any"):
    with session_scope() as s:
        q = select(func.count()).select_from(GymSetLog).where(GymSetLog.user_id == uid, GymSetLog.exercise_id == ex_id)
        if flag != "any":
            q = q.where(GymSetLog.flag == flag) if flag else q.where(GymSetLog.flag.is_(None))
        return s.scalar(q)


def _post(client, h, eid, sets, confirmed=False):
    return client.post(f"/v1/gym/plan/{eid}/log", json={"sets": sets, "confirmed": confirmed}, headers=h).get_json()


def test_a_much_heavier_weight_asks_first_then_saves_as_a_possible_record(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid, ex = _entry(uid, weight=45.0)
    r = _post(client, h, eid, [{"reps": 8, "weight_kg": 90}] * 3)
    assert r["status"] == "confirm_weights" and r["average_kg"] == 45.0 and r["saved"] is False
    assert [o["kind"] for o in r["outliers"]] == ["heavy"] * 3
    assert _count(uid, ex) == 0                                                  # nothing saved until the user says yes
    r = _post(client, h, eid, [{"reps": 8, "weight_kg": 90}] * 3, confirmed=True)
    assert r["status"] == "saved" and r["new_record"]["weight_kg"] == 90 and r["flags"] == {"heavy": 3, "light": 0}
    assert _count(uid, ex, "heavy") == 3
    with session_scope() as s:                                                   # and it changed nothing in the plan
        e = s.get(GymPlanEntry, eid)
        assert (e.target_reps, float(e.working_weight_kg)) == (8, 45.0)


def test_a_much_lighter_weight_is_a_quiet_light_day(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    assert client.put("/v1/gym/profile", json={"plan_code": "ppl_6day"}, headers=h).status_code == 200     # the 6-day plan has a recovery day
    eid, ex = _entry(uid, weight=45.0)
    r = _post(client, h, eid, [{"reps": 12, "weight_kg": 10}] * 3)
    assert r["status"] == "confirm_weights" and r["outliers"][0]["kind"] == "light" and _count(uid, ex) == 0
    r = _post(client, h, eid, [{"reps": 12, "weight_kg": 10}] * 3, confirmed=True)
    assert r["status"] == "saved" and r["progression"]["type"] == "light" and "recovery day" in r["progression"]["message"] and r["new_record"] is None
    with session_scope() as s:                                                   # the plan did not follow the light day
        assert float(s.get(GymPlanEntry, eid).working_weight_kg) == 45.0
    assert _count(uid, ex, "light") == 3


def test_flagged_sets_never_count_for_the_weekly_plan(client, make_user, monkeypatch):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    wk = service._week_start(service.today_ist())
    monkeypatch.setattr(service, "today_ist", lambda: wk)           # a Monday, a training day: logging on a rest day would earn a credit and delay the review
    eid, ex = _entry(uid, weight=45.0, review_from=wk)
    _post(client, h, eid, [{"reps": 8, "weight_kg": 90}] * 3, confirmed=True)     # a record attempt, no normal sessions
    with session_scope() as s:
        rows = service.run_weekly_review(s, uid, on=wk + WEEK)
    assert rows[0]["decision"] == "empty_hold" and rows[0]["sessions_done"] == 0


def test_a_mixed_session_is_judged_on_the_normal_sets_only(client, make_user, monkeypatch):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    wk = service._week_start(service.today_ist())
    monkeypatch.setattr(service, "today_ist", lambda: wk)           # a Monday, a training day: logging on a rest day would earn a credit and delay the review
    eid, ex = _entry(uid, weight=45.0, review_from=wk)
    sets = [{"reps": 8, "weight_kg": 45}, {"reps": 8, "weight_kg": 45}, {"reps": 8, "weight_kg": 10}]
    r = _post(client, h, eid, sets)
    assert r["status"] == "confirm_weights" and [o["set"] for o in r["outliers"]] == [3]
    _post(client, h, eid, sets, confirmed=True)
    with session_scope() as s:
        row = service.run_weekly_review(s, uid, on=wk + WEEK)[0]
    assert row["decision"] == "progress" and row["adherence_pct"] == 100.0          # the light set is not a penalty


def test_a_second_session_in_a_row_at_the_new_level_is_the_new_normal(client, make_user, monkeypatch):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid, ex = _entry(uid, weight=45.0)
    start = date(2026, 11, 10)
    monkeypatch.setattr(service, "today_ist", lambda: start)
    assert _post(client, h, eid, [{"reps": 8, "weight_kg": 20}] * 3)["status"] == "confirm_weights"
    first = _post(client, h, eid, [{"reps": 8, "weight_kg": 20}] * 3, confirmed=True)
    assert first["progression"]["type"] == "adapt" and first["progression"]["next_weight_kg"] == 20.0     # no recovery left on the 3-day plan: it counts, the plan follows
    monkeypatch.setattr(service, "today_ist", lambda: start + timedelta(days=2))
    r = _post(client, h, eid, [{"reps": 8, "weight_kg": 20}] * 3)                  # no question the second time
    assert r["status"] == "saved"
    with session_scope() as s:
        assert float(s.get(GymPlanEntry, eid).working_weight_kg) == 20.0


def test_the_average_comes_from_recent_normal_sets_not_the_plan_weight(client, make_user, advance_day):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid, ex = _entry(uid, weight=45.0)
    _post(client, h, eid, [{"reps": 8, "weight_kg": 60}] * 3)                      # 60 is only +15 (not +22.5): normal
    advance_day()
    r = _post(client, h, eid, [{"reps": 8, "weight_kg": 130}] * 3)                 # heavy against an average of 60, not 45
    assert r["status"] == "confirm_weights" and r["average_kg"] == 60.0


def test_editing_todays_sets_also_asks_and_deletes_nothing_until_confirmed(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid, ex = _entry(uid, weight=45.0)
    _post(client, h, eid, [{"reps": 8, "weight_kg": 45}] * 3)
    r = client.put(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 8, "weight_kg": 450}] * 3}, headers=h).get_json()
    assert r["status"] == "confirm_weights" and _count(uid, ex, None) == 3          # the original sets are untouched
    r = client.put(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 8, "weight_kg": 450}] * 3, "confirmed": True}, headers=h).get_json()
    assert r["status"] == "saved" and _count(uid, ex, "heavy") == 3 and _count(uid, ex, None) == 0


def test_assisted_exercises_are_never_flagged(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    with session_scope() as s:
        e = GymPlanEntry(user_id=uid, day_category="pull", position=1, exercise_id="0017", working_weight_kg=20.0, target_reps=8)
        s.add(e)
        s.flush()
        eid = e.id
    assert _post(client, h, eid, [{"reps": 8, "weight_kg": 60}] * 3)["status"] == "saved"
