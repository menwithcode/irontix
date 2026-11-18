from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.gym import service
from app.gym.models import GymExercise, GymPause, GymPlanEntry, GymProfile, GymRecoveryLog, GymRecoveryWeek, GymSetLog, GymWeeklyReview
from app.platform.db import session_scope

WEEK = timedelta(days=7)


def _entry(uid, weight=45.0, review_from=None, pos=1, exercise_offset=0):
    wk = review_from or service._week_start(service.today_ist())
    with session_scope() as s:
        exs = s.scalars(select(GymExercise).where(GymExercise.load_type == "barbell_total", GymExercise.level == "medium",
                                                  GymExercise.is_curated.is_(True)).order_by(GymExercise.exercise_id)).all()
        ex = exs[exercise_offset]
        e = GymPlanEntry(user_id=uid, day_category=ex.category, position=pos, exercise_id=ex.exercise_id, sets=3,
                         target_reps=8, working_weight_kg=weight, added_week=wk - WEEK, last_review_week=wk)
        s.add(e)
        s.flush()
        return e.id


def _post(client, h, eid, sets, confirmed=True):
    return client.post(f"/v1/gym/plan/{eid}/log", json={"sets": sets, "confirmed": confirmed}, headers=h).get_json()


LIGHT = [{"reps": 12, "weight_kg": 10}] * 3
NORMAL = [{"reps": 8, "weight_kg": 45}] * 3


def _six_day(client, h):
    assert client.put("/v1/gym/profile", json={"plan_code": "ppl_6day"}, headers=h).status_code == 200


def test_the_first_light_day_of_a_week_counts_as_its_recovery_day(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    _six_day(client, h)
    eid = _entry(uid)
    r = _post(client, h, eid, LIGHT)
    assert r["recovery_day"] == "used" and "recovery day" in r["progression"]["message"] and "recovery_week_offer" not in r
    with session_scope() as s:
        assert s.scalar(select(GymRecoveryLog).where(GymRecoveryLog.user_id == uid, GymRecoveryLog.logged_on == service.today_ist())) is not None


def test_a_second_light_day_in_the_week_offers_a_recovery_week(client, make_user, monkeypatch):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    _six_day(client, h)
    eid = _entry(uid)
    monday = service._week_start(service.today_ist())
    monkeypatch.setattr(service, "today_ist", lambda: monday)
    _post(client, h, eid, LIGHT)
    eid2 = _entry(uid, pos=2, exercise_offset=1)
    monkeypatch.setattr(service, "today_ist", lambda: monday + timedelta(days=1))
    r = _post(client, h, eid2, LIGHT)
    assert r["recovery_week_offer"] is True and "recovery_day" not in r        # no recovery day left: it counts as an ordinary lighter session
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymRecoveryLog).where(GymRecoveryLog.user_id == uid)) == 1
        assert s.scalar(select(GymSetLog.flag).where(GymSetLog.user_id == uid, GymSetLog.logged_on == monday + timedelta(days=1))) is None


def test_a_mixed_session_does_not_use_up_the_recovery_day(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid = _entry(uid)
    r = _post(client, h, eid, [{"reps": 8, "weight_kg": 45}, {"reps": 8, "weight_kg": 45}, {"reps": 8, "weight_kg": 10}])
    assert "recovery_day" not in r and "recovery_week_offer" not in r
    with session_scope() as s:
        assert s.scalar(select(GymRecoveryLog).where(GymRecoveryLog.user_id == uid)) is None


def test_a_recovery_week_asks_nothing_and_changes_nothing(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid = _entry(uid, weight=45.0)
    assert client.post("/v1/gym/recovery-week", headers=h).status_code == 201
    assert client.post("/v1/gym/recovery-week", headers=h).status_code == 409
    r = client.post(f"/v1/gym/plan/{eid}/log", json={"sets": LIGHT}, headers=h).get_json()          # no confirmed flag needed
    assert r["status"] == "saved" and "Recovery week" in r["progression"]["message"] and "recovery_day" not in r
    with session_scope() as s:
        e = s.get(GymPlanEntry, eid)
        assert (e.target_reps, float(e.working_weight_kg)) == (8, 45.0)                              # the plan did not follow
        assert s.scalar(select(GymSetLog.flag).where(GymSetLog.user_id == uid)) == "light"
    assert client.delete("/v1/gym/recovery-week", headers=h).status_code == 200
    assert client.delete("/v1/gym/recovery-week", headers=h).status_code == 422


def test_a_recovery_week_is_not_judged_and_is_listed(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    wk = service._week_start(service.today_ist()) - WEEK
    eid = _entry(uid, review_from=wk)
    with session_scope() as s:
        s.add(GymRecoveryWeek(user_id=uid, week_start=wk))
    with session_scope() as s:
        rows = service.run_weekly_review(s, uid, on=wk + WEEK)
    assert rows[0]["decision"] == "recovery_week"
    weeks = client.get("/v1/gym/weekly", headers=h).get_json()["weeks"]
    assert weeks[0]["summary"]["recovery_week"] == 1


def test_recovery_weeks_keep_the_streak_but_a_holiday_does_not(client, make_user):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    ex = service.get_plan  # noqa: F841 (plan is read below)
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 11, 2, 6, tzinfo=timezone.utc)
        plan = service.get_plan(s, uid)
        ids = {c: plan["days"][c][0]["exercise"]["exercise_id"] for c in plan["days"]}
        for d, cat in ((2, "push"), (3, "pull"), (4, "legs")):
            for n in range(1, 4):
                s.add(GymSetLog(user_id=uid, exercise_id=ids[cat], logged_on=date(2026, 11, d), set_number=n, reps=8, weight_kg=20))
    on = date(2026, 11, 8)                                                                   # Sunday, a rest day
    with session_scope() as s:
        assert service.streak(s, uid, on=on)["current"] == 1                                 # Thursday to Saturday were missed; only Sunday counts
        s.add(GymRecoveryWeek(user_id=uid, week_start=date(2026, 11, 2)))
    with session_scope() as s:
        assert service.streak(s, uid, on=on)["current"] == 7                                 # the whole week counts
        s.query(GymRecoveryWeek).filter(GymRecoveryWeek.user_id == uid).delete()
        s.add(GymPause(user_id=uid, start_on=date(2026, 11, 5), end_on=date(2026, 11, 7), reason="travelling"))
    with session_scope() as s:
        assert service.streak(s, uid, on=on)["current"] == 1                                 # a holiday pauses progress, not the streak rule
        s.query(GymPause).filter(GymPause.user_id == uid).delete()
        s.add(GymPause(user_id=uid, start_on=date(2026, 11, 5), end_on=date(2026, 11, 7), reason="injured"))
    with session_scope() as s:
        assert service.streak(s, uid, on=on)["current"] == 7                                 # an injury keeps it safe


def test_a_holiday_still_pauses_the_weekly_check(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    wk = service._week_start(service.today_ist()) - 2 * WEEK
    eid = _entry(uid, review_from=wk)
    with session_scope() as s:
        s.add(GymPause(user_id=uid, start_on=wk, end_on=wk + timedelta(days=13), reason="travelling"))
    with session_scope() as s:
        rows = service.run_weekly_review(s, uid, on=wk + 2 * WEEK)
    assert [r["decision"] for r in rows] == ["paused", "paused"]


def test_today_shows_the_pause_kind_and_suggests_a_recovery_week_after_four_weeks(client, make_user):
    user = make_user()
    uid, h = user["user_id"], user["headers"]
    t = client.get("/v1/gym/today", headers=h).get_json()
    assert t["recovery_week"] == {"active": False, "suggested": False}                       # brand new: nothing to suggest
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime.now(timezone.utc) - timedelta(days=40)
    assert client.get("/v1/gym/today", headers=h).get_json()["recovery_week"] == {"active": False, "suggested": True}
    client.post("/v1/gym/recovery-week", headers=h)
    assert client.get("/v1/gym/today", headers=h).get_json()["recovery_week"] == {"active": True, "suggested": False}
    client.delete("/v1/gym/recovery-week", headers=h)
    with session_scope() as s:
        s.add(GymRecoveryWeek(user_id=uid, week_start=service._week_start(service.today_ist()) - 2 * WEEK))
    assert client.get("/v1/gym/today", headers=h).get_json()["recovery_week"]["suggested"] is False   # one was taken recently
    client.post("/v1/gym/pause", json={"reason": "travelling"}, headers=h)
    paused = client.get("/v1/gym/today", headers=h).get_json()
    assert paused["pause"]["freezes_streak"] is False
    client.post("/v1/gym/resume", headers=h)
    client.post("/v1/gym/pause", json={"reason": "injured"}, headers=h)
    assert client.get("/v1/gym/today", headers=h).get_json()["pause"]["freezes_streak"] is True


def test_the_three_day_plan_has_no_recovery_day_only_a_recovery_week(client, make_user):
    user = make_user()                                                   # default: the 3-day plan
    uid, h = user["user_id"], user["headers"]
    today = client.get("/v1/gym/today", headers=h).get_json()
    assert today["recovery_available"] is False and today["recovery_cover"] is None
    r = client.post("/v1/gym/recovery", json={}, headers=h)
    assert r.status_code == 422 and "recovery week" in r.get_json()["error"]["message"]
    plan = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    out = client.post(f"/v1/gym/plan/{plan['entry_id']}/log", json={"sets": [{"reps": 12, "weight_kg": 5}] * 3, "confirmed": True}, headers=h).get_json()
    assert out["recovery_week_offer"] is True and "recovery_day" not in out and out["progression"]["type"] != "light"     # outside a recovery week it counts as lighter
    with session_scope() as s:
        assert s.scalar(select(GymRecoveryLog).where(GymRecoveryLog.user_id == uid)) is None
    assert client.post("/v1/gym/recovery-week", headers=h).status_code == 201          # the recovery week still works


def test_confirmed_sets_move_the_usual_weight(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid = _entry(uid, weight=45.0)
    _post(client, h, eid, [{"reps": 8, "weight_kg": 20}] * 3)                         # confirmed light day: now part of the history
    with session_scope() as s:
        e = s.get(GymPlanEntry, eid)
        ex = s.get(GymExercise, e.exercise_id)
        assert service._typical_weight(s, uid, ex, e) == 20.0                          # the middle of the recent sets, light ones included


def test_a_drop_of_exactly_a_quarter_is_light_and_a_smaller_drop_is_not(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    eid = _entry(uid, weight=40.0)
    ok = client.post(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 8, "weight_kg": 32}] * 3}, headers=h).get_json()    # 20% lower
    assert ok["status"] == "saved"
    eid2 = _entry(uid, weight=40.0, pos=2, exercise_offset=1)
    asked = client.post(f"/v1/gym/plan/{eid2}/log", json={"sets": [{"reps": 8, "weight_kg": 30}] * 3}, headers=h).get_json()  # 25% lower
    assert asked["status"] == "confirm_weights" and asked["outliers"][0]["kind"] == "light"


# ---------------------------------------------------------------- after a recovery the usual weight is the normal weight again
def _log_day(uid, eid, day, weight, flag=None, n=3):
    with session_scope() as s:
        for i in range(n):
            s.add(GymSetLog(user_id=uid, exercise_id=eid, logged_on=day, set_number=i + 1, reps=8, weight_kg=weight, flag=flag))


def test_the_usual_weight_ignores_a_recovery_week_and_a_recovery_day(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    entry = _entry(uid, weight=45.0)
    with session_scope() as s:
        e = s.get(GymPlanEntry, entry)
        ex_id = e.exercise_id
    today = service.today_ist()
    for d in (28, 21):
        _log_day(uid, ex_id, today - timedelta(days=d), 45.0)                                   # two normal weeks
    wk = service._week_start(today) - timedelta(days=7)
    with session_scope() as s:
        s.add(GymRecoveryWeek(user_id=uid, week_start=wk))                                      # a recovery week
    for d in (0, 2, 4):
        _log_day(uid, ex_id, wk + timedelta(days=d), 20.0, flag="light")                        # 9 light sets in it
    out = client.post(f"/v1/gym/plan/{entry}/log", json={"sets": [{"reps": 8, "weight_kg": 45}] * 3}, headers=h).get_json()
    assert out["status"] == "saved", out                                                        # no "is that weight right?" back at the normal weight


def test_light_sessions_without_a_recovery_week_move_the_usual_weight_on_the_three_day_plan(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    entry = _entry(uid, weight=45.0)
    with session_scope() as s:
        ex_id = s.get(GymPlanEntry, entry).exercise_id
        ex = s.get(GymExercise, ex_id)
        today = service.today_ist()
    wk = service._week_start(today) - timedelta(days=7)
    for d in (0, 2, 4):
        _log_day(uid, ex_id, wk + timedelta(days=d), 20.0, flag="light")                        # light sets, but no recovery week or day
    with session_scope() as s:
        assert service._typical_weight(s, uid, ex, s.get(GymPlanEntry, entry)) == 20.0          # they are just lighter lifting: they count
    with session_scope() as s:
        s.add(GymRecoveryWeek(user_id=uid, week_start=wk))
    with session_scope() as s:
        assert service._typical_weight(s, uid, ex, s.get(GymPlanEntry, entry)) == 45.0          # inside a recovery week they do not
