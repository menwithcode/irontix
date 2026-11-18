import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app.activity.models import GpsActivity
from app.gym import rest_credits, service
from app.gym.loader import load_gym_exercises
from app.gym.models import GymPlanEntry, GymProfile, GymRecoveryLog, GymRestCredit, GymSetLog
from app.platform.db import session_scope

IST = timezone(timedelta(hours=5, minutes=30))
D = date


@pytest.fixture(scope="module", autouse=True)
def _seed(app):
    with session_scope() as s:
        load_gym_exercises(s)


def _plan(client, user):
    p = client.get("/v1/gym/plan", headers=user["headers"]).get_json()["days"]
    return {c: [e for e in p[c]] for c in p}


def _onboard(uid, day):
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc)


def _lift(uid, day, ex_id, n=3, reps=7, weight=20.0):
    with session_scope() as s:
        for i in range(1, n + 1):
            s.add(GymSetLog(user_id=uid, exercise_id=ex_id, logged_on=day, set_number=i, reps=reps, weight_kg=weight))


def _credit(uid, earned_on, used_for=None, by="lift"):
    with session_scope() as s:
        s.add(GymRestCredit(user_id=uid, earned_on=earned_on, earned_by=by, used_for=used_for,
                            used_at=datetime.now(timezone.utc) if used_for else None))


def _post_log(client, h, entry_id, sets=3):
    return client.post(f"/v1/gym/plan/{entry_id}/log", json={"sets": [{"reps": 7, "weight_kg": 20}] * sets, "confirmed": True}, headers=h)


# ---------------------------------------------------------------- earning
def test_lifting_on_a_rest_day_earns_one_credit_a_day(client, make_user, monkeypatch):
    user = make_user(plan_code="ppl_6day")
    plan = _plan(client, user)
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 8))                       # a Sunday: the 6-day plan's rest day
    r = _post_log(client, user["headers"], plan["push"][0]["entry_id"]).get_json()
    assert r["rest_credit"] == {"earned": True, "earned_by": "lift", "balance": 1}
    again = _post_log(client, user["headers"], plan["pull"][0]["entry_id"]).get_json()
    assert "rest_credit" not in again                                                       # one credit per rest day
    with session_scope() as s:
        assert rest_credits.balance(s, user["user_id"]) == 1


def test_no_credit_on_a_training_day_or_for_a_tiny_workout(client, make_user, monkeypatch):
    user = make_user(plan_code="ppl_6day")
    plan = _plan(client, user)
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 9))                       # a Monday: a training day
    assert "rest_credit" not in _post_log(client, user["headers"], plan["push"][0]["entry_id"]).get_json()
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 15))                      # a Sunday, but only 2 sets
    assert "rest_credit" not in _post_log(client, user["headers"], plan["push"][1]["entry_id"], sets=2).get_json()
    with session_scope() as s:
        assert rest_credits.balance(s, user["user_id"]) == 0


def test_the_three_day_plan_earns_on_any_of_its_rest_days(client, make_user, monkeypatch):
    user = make_user(plan_code="ppl_3day")
    plan = _plan(client, user)
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 10))                      # a Tuesday: a rest day on Mon/Wed/Fri
    assert _post_log(client, user["headers"], plan["push"][0]["entry_id"]).get_json()["rest_credit"]["earned"] is True


def test_run_and_cycle_earn_but_a_walk_becomes_the_recovery_day(client, make_user):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    sunday = D(2026, 11, 8)
    with session_scope() as s:
        assert rest_credits.on_activity_saved(s, uid, "run", sunday, 600) is None            # 10 minutes is too short
        assert rest_credits.on_activity_saved(s, uid, "run", sunday, 1200, 3000)["earned_by"] == "run"
        assert rest_credits.on_activity_saved(s, uid, "cycle", sunday, 1800, 10000) is None         # still one credit a day
        walk = rest_credits.on_activity_saved(s, uid, "walk", D(2026, 11, 3), 3000)
        assert walk == {"recovery_day": "used"} and rest_credits.balance(s, uid) == 1        # a walk never earns
        assert rest_credits.on_activity_saved(s, uid, "walk", D(2026, 11, 4), 3000) is None  # the week already has its recovery day
        assert s.scalar(select(func.count()).select_from(GymRecoveryLog).where(GymRecoveryLog.user_id == uid)) == 1


def test_deleting_the_activity_removes_the_credit_it_earned_unless_it_was_spent(client, make_user):
    uid = make_user(plan_code="ppl_6day")["user_id"]
    sunday = D(2026, 11, 8)
    with session_scope() as s:
        rest_credits.on_activity_saved(s, uid, "run", sunday, 1200)
        rest_credits.on_activity_deleted(s, uid, sunday)
        assert rest_credits.balance(s, uid) == 0
    _credit(uid, D(2026, 11, 1), used_for=D(2026, 11, 3), by="run")
    with session_scope() as s:
        rest_credits.on_activity_deleted(s, uid, D(2026, 11, 1))
        assert s.scalar(select(func.count()).select_from(GymRestCredit).where(GymRestCredit.user_id == uid)) == 1


# ---------------------------------------------------------------- using credits
def _six_day_with_gap(client, make_user):
    """Onboarded Thu 5 Nov, trained Thu to Mon (Sunday is the rest day), then missed Tue 10 and Wed 11. Today: Thu 12."""
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 11, 5))
    ex = _plan(client, user)["push"][0]["exercise"]["exercise_id"]
    for day in (5, 6, 7, 8, 9):
        _lift(uid, D(2026, 11, day), ex)
    return user, uid


def test_missed_days_are_listed_and_credits_cover_them_oldest_first(client, make_user):
    user, uid = _six_day_with_gap(client, make_user)
    _credit(uid, D(2026, 11, 1))
    _credit(uid, D(2026, 11, 8))
    on = D(2026, 11, 12)
    with session_scope() as s:
        st = rest_credits.status(s, uid, on)
        assert st["balance"] == 2 and st["usable"] == 2 and st["missed"] == ["2026-11-10", "2026-11-11"]
        assert st["suggestion"] == {"cover": ["2026-11-10", "2026-11-11"], "left": []}
        assert service.streak(s, uid, on=on)["current"] == 0                                  # nothing covered yet


def test_using_credits_keeps_the_streak(client, make_user, monkeypatch):
    user, uid = _six_day_with_gap(client, make_user)
    _credit(uid, D(2026, 11, 1))
    _credit(uid, D(2026, 11, 8))
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 12))
    h = user["headers"]
    r = client.post("/v1/gym/rest-credits/use", json={"days": ["2026-11-10", "2026-11-11"]}, headers=h)
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body["covered"] == ["2026-11-10", "2026-11-11"] and body["left_over"] == [] and body["status"]["balance"] == 0
    with session_scope() as s:
        assert service.streak(s, uid, on=D(2026, 11, 12))["current"] == 7                    # Thu 5 .. Wed 11, rest day included


def test_too_few_credits_cover_the_oldest_day_only(client, make_user, monkeypatch):
    user, uid = _six_day_with_gap(client, make_user)
    _credit(uid, D(2026, 11, 1))
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 12))
    st = client.get("/v1/gym/rest-credits", headers=user["headers"]).get_json()
    assert st["usable"] == 1 and st["suggestion"] == {"cover": ["2026-11-10"], "left": ["2026-11-11"]}
    r = client.post("/v1/gym/rest-credits/use", json={"days": ["2026-11-10", "2026-11-11"]}, headers=user["headers"]).get_json()
    assert r["covered"] == ["2026-11-10"] and r["left_over"] == ["2026-11-11"]
    with session_scope() as s:
        out = service.streak(s, uid, on=D(2026, 11, 12))
        assert out["current"] == 0 and out["best"] == 6                                       # the run holds up to the covered day only


def test_a_day_off_can_be_booked_ahead_and_given_back(client, make_user, monkeypatch):
    user, uid = _six_day_with_gap(client, make_user)
    _credit(uid, D(2026, 11, 1))
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 12))
    h = user["headers"]
    assert client.post("/v1/gym/rest-credits/use", json={"days": ["2026-11-13"]}, headers=h).status_code == 201
    today = service.today_view
    with session_scope() as s:
        assert today(s, uid, on=D(2026, 11, 13))["status"] == "rest_credit"
        assert today(s, uid, on=D(2026, 11, 13))["rest_credits"]["covered_today"] is True
    assert client.post("/v1/gym/rest-credits/release", json={"day": "2026-11-13"}, headers=h).status_code == 200
    assert client.post("/v1/gym/rest-credits/release", json={"day": "2026-11-13"}, headers=h).status_code == 422      # no longer covered
    assert client.post("/v1/gym/rest-credits/release", json={"day": "2026-11-10"}, headers=h).status_code == 422      # the past
    with session_scope() as s:
        assert rest_credits.balance(s, uid) == 1


def test_training_on_a_booked_day_gives_the_credit_back(client, make_user, monkeypatch):
    user, uid = _six_day_with_gap(client, make_user)
    plan = _plan(client, user)
    _credit(uid, D(2026, 11, 1))
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 12))
    assert client.post("/v1/gym/rest-credits/use", json={"days": ["2026-11-12"]}, headers=user["headers"]).status_code == 201
    r = _post_log(client, user["headers"], plan["pull"][0]["entry_id"]).get_json()
    assert r["rest_credit"]["returned"] is True and r["rest_credit"]["balance"] == 1


def test_use_refuses_bad_requests(client, make_user, monkeypatch):
    user, uid = _six_day_with_gap(client, make_user)
    h = user["headers"]
    monkeypatch.setattr(service, "today_ist", lambda: D(2026, 11, 12))
    use = lambda days: client.post("/v1/gym/rest-credits/use", json={"days": days}, headers=h)
    assert use(["2026-11-10"]).status_code == 409                                              # no credits yet
    _credit(uid, D(2026, 11, 1))
    assert use([]).status_code == 422 and use("2026-11-10").status_code == 422 and use(["soon"]).status_code == 422
    assert use(["2026-11-08"]).status_code == 422                                              # a rest day (and trained)
    assert use(["2026-11-09"]).status_code == 422                                              # already trained
    assert use(["2026-10-20"]).status_code == 422                                              # too far back
    assert use(["2026-11-30"]).status_code == 422                                              # too far ahead
    assert use(["2026-11-10"]).status_code == 201
    assert use(["2026-11-10"]).status_code == 409                                              # already covered


# ---------------------------------------------------------------- the block limit
def test_seven_covered_days_lock_the_rest_until_two_training_weeks_are_done(client, make_user):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 5))
    ex = _plan(client, user)["push"][0]["exercise"]["exercise_id"]
    for i in range(7):                                                                         # seven days already covered
        _credit(uid, D(2026, 9, 1) + timedelta(days=7 * i), used_for=D(2026, 11, 2) + timedelta(days=i))
    for i in range(10):                                                                        # and ten more banked
        _credit(uid, D(2026, 8, 1) + timedelta(days=7 * i))
    with session_scope() as s:
        st = rest_credits.status(s, uid, D(2026, 11, 9))
        assert st["balance"] == 10 and st["usable"] == 0 and st["locked"] is True
        assert st["block"] == {"used": 7, "cap": 7, "weeks_trained": 0, "weeks_needed": 2}
    for start in (D(2026, 11, 9), D(2026, 11, 16)):                                            # two full training weeks (6 days each)
        for i in range(6):
            _lift(uid, start + timedelta(days=i), ex)
    with session_scope() as s:
        mid = rest_credits.status(s, uid, D(2026, 11, 17))
        assert mid["block"]["weeks_trained"] == 1 and mid["usable"] == 0
        done = rest_credits.status(s, uid, D(2026, 11, 23))
        assert done["block"]["weeks_trained"] == 2 and done["usable"] == 7 and done["locked"] is False


def test_a_partly_used_block_still_has_room(client, make_user):
    uid = make_user(plan_code="ppl_6day")["user_id"]
    _onboard(uid, D(2026, 10, 5))
    for i in range(3):
        _credit(uid, D(2026, 9, 1) + timedelta(days=7 * i), used_for=D(2026, 11, 2) + timedelta(days=i))
    for i in range(10):
        _credit(uid, D(2026, 8, 1) + timedelta(days=7 * i))
    with session_scope() as s:
        assert rest_credits.status(s, uid, D(2026, 11, 9))["usable"] == 4                       # 7 - 3 used


# ---------------------------------------------------------------- the weekly check
def _entries_ready_for_review(uid, since):
    with session_scope() as s:
        s.execute(update(GymPlanEntry).where(GymPlanEntry.user_id == uid).values(
            added_week=since - timedelta(days=7), last_review_week=since))


def _entry_of(client, user, category):
    return next(e for e in _plan(client, user)[category])


def test_a_covered_day_is_excused_in_the_weekly_check(client, make_user):
    user = make_user(plan_code="ppl_3day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 26))
    _entries_ready_for_review(uid, D(2026, 11, 2))
    _credit(uid, D(2026, 10, 25), used_for=D(2026, 11, 2))                                     # Monday of the week is covered, no training at all
    with session_scope() as s:
        rows = service.run_weekly_review(s, uid, on=D(2026, 11, 9))
    by = {}
    for r in rows:
        by.setdefault(r["decision"], 0)
        by[r["decision"]] += 1
    assert by.get("excused", 0) >= 1 and "ease_back" not in by and "empty_ease" not in by


def test_a_covered_day_stops_a_missed_session_from_counting_against_the_plan(client, make_user):
    def run(cover):
        user = make_user(plan_code="ppl_6day")
        uid = user["user_id"]
        _onboard(uid, D(2026, 10, 26))
        plan = _plan(client, user)                      # read the plan first: reading it closes any finished weeks
        _entries_ready_for_review(uid, D(2026, 11, 2))
        for day, cat in ((2, "push"), (3, "pull"), (4, "legs")):                               # one session of each, Mon to Wed
            e = plan[cat][0]
            _lift(uid, D(2026, 11, day), e["exercise"]["exercise_id"], weight=e["working_weight_kg"])
        if cover:
            _credit(uid, D(2026, 10, 25), used_for=D(2026, 11, 5))                              # Thursday is covered
        with session_scope() as s:
            rows = service.run_weekly_review(s, uid, on=D(2026, 11, 9))
        return {r["name"]: r["decision"] for r in rows}, plan["push"][0]["exercise"]["name"]

    plain, push_name = run(False)
    covered, push_name2 = run(True)
    assert plain[push_name] == "hold"                                                          # 1 of 2 sessions: held
    assert covered[push_name2] == "progress"                                                   # Thursday was Push's second session: excused


def test_a_finished_week_waits_for_unclaimed_credits_until_wednesday(client, make_user):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 26))
    _entries_ready_for_review(uid, D(2026, 11, 2))
    _credit(uid, D(2026, 10, 25))                                                              # an unused credit
    with session_scope() as s:
        assert service.run_weekly_review(s, uid, on=D(2026, 11, 9)) == []                       # Monday: still waiting, missed days can be claimed
        assert s.scalar(select(func.min(GymPlanEntry.last_review_week)).where(GymPlanEntry.user_id == uid)) == D(2026, 11, 2)
    with session_scope() as s:
        assert service.run_weekly_review(s, uid, on=D(2026, 11, 12)) != []                      # Thursday: the week closes as normal


def test_no_wait_without_credits(client, make_user):
    uid = make_user(plan_code="ppl_6day")["user_id"]
    _onboard(uid, D(2026, 10, 26))
    _entries_ready_for_review(uid, D(2026, 11, 2))
    with session_scope() as s:
        assert service.run_weekly_review(s, uid, on=D(2026, 11, 9)) != []


# ---------------------------------------------------------------- views, privacy, deletion
def test_the_heat_map_and_status_route_show_credits(client, make_user):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    day = service.today_ist() + timedelta(days=1)
    _credit(uid, D(2026, 10, 25), used_for=day)
    h = client.get("/v1/gym/dashboard", headers=user["headers"]).get_json()["heatmap"]
    assert any(c["credit"] and c["date"] == day.isoformat() for c in h)
    st = client.get("/v1/gym/rest-credits", headers=user["headers"]).get_json()
    assert set(st) >= {"balance", "usable", "locked", "block", "missed", "suggestion", "covered", "ahead", "rules"}
    assert client.get("/v1/gym/rest-credits").status_code == 401


def test_deleting_the_account_deletes_the_credits(client, make_user):
    user = make_user()
    _credit(user["user_id"], D(2026, 11, 1))
    assert client.delete("/v1/account", json={"confirm": "DELETE"}, headers=user["headers"]).status_code in (200, 204)
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymRestCredit).where(GymRestCredit.user_id == user["user_id"])) == 0


def test_training_a_muscle_day_that_was_excused_is_still_judged(client, make_user):
    user = make_user(plan_code="ppl_3day")
    uid = user["user_id"]
    _onboard(uid, D(2026, 10, 26))
    plan = _plan(client, user)                          # read the plan first: reading it closes any finished weeks
    _entries_ready_for_review(uid, D(2026, 11, 2))
    _credit(uid, D(2026, 10, 25), used_for=D(2026, 11, 2))              # Monday covered: Push is the excused muscle day
    push = plan["push"][0]
    _lift(uid, D(2026, 11, 3), push["exercise"]["exercise_id"], weight=push["working_weight_kg"])   # but Push was trained on Tuesday
    with session_scope() as s:
        rows = service.run_weekly_review(s, uid, on=D(2026, 11, 9))
    got = {r["name"]: r["decision"] for r in rows}
    assert got[push["exercise"]["name"]] == "progress"                  # trained and on target: it moves up, not "excused"


def test_a_rest_day_credit_needs_real_effort(client, make_user):
    from app.gym.models import GymExercise
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    sunday = D(2026, 11, 8)
    with session_scope() as s:
        weighted = s.scalars(select(GymExercise).where(GymExercise.load_type == "barbell_total", GymExercise.start_weight_kg > 0)).first().exercise_id
        body = s.scalars(select(GymExercise).where(GymExercise.load_type == "bodyweight_added")).first().exercise_id
        def sets(ex, reps, w, n=3):
            for i in range(n):
                s.add(GymSetLog(user_id=uid, exercise_id=ex, logged_on=sunday, set_number=i + 1, reps=reps, weight_kg=w))
            s.flush()
        sets(weighted, 1, 0)                                                              # 3 sets of 1 rep at 0 kg: no credit, and it says why
        out = rest_credits.on_lift_logged(s, uid, sunday)
        assert out["earned"] is False and "5 reps" in out["note"] and rest_credits.balance(s, uid) == 0
        s.execute(GymSetLog.__table__.delete().where(GymSetLog.user_id == uid))
        sets(weighted, 4, 40)                                                             # 4 reps: still no credit
        assert rest_credits.on_lift_logged(s, uid, sunday)["earned"] is False
        s.execute(GymSetLog.__table__.delete().where(GymSetLog.user_id == uid))
        sets(body, 5, 0)                                                                  # a bodyweight exercise: 5 reps and no weight counts
        assert rest_credits.on_lift_logged(s, uid, sunday)["earned_by"] == "lift"
        # cardio: a 50 m "run" of 20 minutes and a 999 m run earn nothing; 1 km in 15 minutes does
        assert rest_credits.on_activity_saved(s, uid, "run", D(2026, 11, 1), 1200, 50)["earned"] is False
        assert rest_credits.on_activity_saved(s, uid, "run", D(2026, 11, 1), 1200, 999)["earned"] is False
        assert rest_credits.on_activity_saved(s, uid, "run", D(2026, 11, 1), 900, 1000)["earned_by"] == "run"
