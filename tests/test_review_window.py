"""The weekly update runs on each person's own 7-day window, which starts on the day they signed up.

Sign up on Wednesday 4 Nov and the first window is 4 to 10 Nov: it closes on Tuesday night and is judged the first time
the person opens the app from Wednesday 11 Nov. Streaks, the heat map and credit blocks still use Monday weeks."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.gym import per_set, rest_credits, service
from app.gym.loader import load_gym_exercises
from app.gym.models import (
    GymExercise, GymPause, GymPlanEntry, GymProfile, GymRecoveryWeek, GymRestCredit, GymSetLog, GymWeeklyReview,
)
from app.platform.db import session_scope

SIGNUP = date(2026, 11, 4)            # a Wednesday
D = timedelta


@pytest.fixture(scope="module", autouse=True)
def _seed(app):
    with session_scope() as s:
        load_gym_exercises(s)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("GYM_PER_SET_ENGINE", "true")


def _clock(monkeypatch, day):
    monkeypatch.setattr(service, "today_ist", lambda: day)


def _signup(make_user, monkeypatch, plan_code="ppl_3day", day=SIGNUP):
    """A real onboarding on a fixed day, so the plan, the sign-up time and the first review window are stamped by the app."""
    uid = make_user(onboard=False)["user_id"]
    monkeypatch.setattr(service, "today_ist", lambda: day)
    monkeypatch.setattr(service, "_now", lambda: datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc))
    with session_scope() as s:
        service.onboard(s, uid, age=30, level="easy", plan_code=plan_code)
    return uid


def _engine_entry(uid, skip=()):
    with session_scope() as s:
        rows = s.execute(select(GymPlanEntry, GymExercise).join(GymExercise, GymExercise.exercise_id == GymPlanEntry.exercise_id)
                         .where(GymPlanEntry.user_id == uid).order_by(GymPlanEntry.day_category, GymPlanEntry.position)).all()
        for e, ex in rows:
            if per_set.uses_engine(ex) and ex.exercise_id not in skip:
                return e.id, ex.exercise_id, float(ex.start_weight_kg)
    raise AssertionError("no engine exercise in the plan")


def _log(uid, ex_id, day, weight, reps=12, sets=3):
    with session_scope() as s:
        for n in range(1, sets + 1):
            s.add(GymSetLog(user_id=uid, exercise_id=ex_id, logged_on=day, set_number=n, reps=reps, weight_kg=weight))


def _review(uid, day, monkeypatch):
    _clock(monkeypatch, day)
    with session_scope() as s:
        return service.run_weekly_review(s, uid, on=day)


def _rows(rows, ex_id):
    return [r for r in rows if r["exercise_id"] == ex_id]


def _targets(eid):
    with session_scope() as s:
        return [(t["target_reps"], t["target_weight_kg"]) for t in per_set.get_targets(s, s.get(GymPlanEntry, eid))]


# ---------------------------------------------------------------- the window itself
def test_a_window_starts_on_the_signup_day(make_user, monkeypatch):
    uid = _signup(make_user, monkeypatch)
    with session_scope() as s:
        prof = s.get(GymProfile, uid)
        assert service.cycle_start(prof, date(2026, 11, 4)) == date(2026, 11, 4)
        assert service.cycle_start(prof, date(2026, 11, 10)) == date(2026, 11, 4)         # Tuesday night is still the first window
        assert service.cycle_start(prof, date(2026, 11, 11)) == date(2026, 11, 11)
        assert service.cycle_start(prof, date(2026, 11, 3)) == date(2026, 10, 28)         # before sign-up counts backwards in sevens


def test_the_first_window_is_judged_when_it_closes_not_a_week_later(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    assert _targets(eid)[0][0] == 8
    _log(uid, ex_id, date(2026, 11, 5), start)                         # 12 reps against the 8 asked, twice that week
    _log(uid, ex_id, date(2026, 11, 7), start)
    assert _review(uid, date(2026, 11, 10), monkeypatch) == []         # Tuesday: the window is still open
    rows = _review(uid, date(2026, 11, 11), monkeypatch)               # Wednesday: it has closed
    row = _rows(rows, ex_id)[0]
    assert row["week_start"] == "2026-11-04" and row["decision"] == "progress"
    assert _targets(eid)[0][0] > 8                                      # the first week's effort counted
    assert _review(uid, date(2026, 11, 11), monkeypatch) == []         # and it is judged only once


def test_weeks_away_are_caught_up_one_window_at_a_time(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    _log(uid, ex_id, date(2026, 11, 5), start)
    rows = _rows(_review(uid, date(2026, 12, 2), monkeypatch), ex_id)
    assert [r["week_start"] for r in rows] == ["2026-11-04", "2026-11-11", "2026-11-18", "2026-11-25"]
    assert [r["decision"] for r in rows] == ["progress", "empty_hold", "empty_hold", "empty_hold"]


def test_the_review_follows_each_persons_own_day(make_user, monkeypatch, on):
    """Two people with different sign-up days close their weeks on different days, so the work is spread over the week."""
    a = _signup(make_user, monkeypatch, day=date(2026, 11, 4))
    b = _signup(make_user, monkeypatch, day=date(2026, 11, 6))
    ea, xa, sa = _engine_entry(a)
    eb, xb, sb = _engine_entry(b)
    _log(a, xa, date(2026, 11, 5), sa)
    _log(b, xb, date(2026, 11, 7), sb)
    assert _rows(_review(a, date(2026, 11, 11), monkeypatch), xa)       # A's first window (4 to 10 Nov) has closed
    assert _review(b, date(2026, 11, 11), monkeypatch) == []            # B's (6 to 12 Nov) has not
    assert _rows(_review(b, date(2026, 11, 13), monkeypatch), xb)


# ---------------------------------------------------------------- exercises added or swapped mid-window
def test_an_exercise_added_mid_window_is_judged_when_that_window_closes(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    with session_scope() as s:
        in_plan = {e for e in s.scalars(select(GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == uid))}
        new = s.scalars(select(GymExercise).where(
            GymExercise.load_type == "barbell_total", GymExercise.start_weight_kg.is_not(None),
            GymExercise.exercise_id.not_in(in_plan)).order_by(GymExercise.exercise_id)).first()
        new_id, start = new.exercise_id, float(new.start_weight_kg)
    _clock(monkeypatch, date(2026, 11, 8))
    with session_scope() as s:
        entry = service.add_exercise(s, uid, new_id)
        row = s.get(GymPlanEntry, entry["entry_id"])
        assert row.added_week == SIGNUP and row.last_review_week == SIGNUP
    _log(uid, new_id, date(2026, 11, 9), start)
    rows = _rows(_review(uid, date(2026, 11, 11), monkeypatch), new_id)
    assert len(rows) == 1 and rows[0]["week_start"] == "2026-11-04" and rows[0]["decision"] != "empty_hold"


def test_a_swapped_exercise_with_no_sets_logged_is_held_without_penalty(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, _ = _engine_entry(uid)
    _clock(monkeypatch, date(2026, 11, 7))
    with session_scope() as s:
        new_id = service.swap_suggestions(s, uid, eid)["suggested"][0]["exercise_id"]
        service.swap_exercise(s, uid, eid, new_id)
    rows = _rows(_review(uid, date(2026, 11, 11), monkeypatch), new_id)
    assert len(rows) == 1 and rows[0]["decision"] == "empty_hold" and rows[0]["week_start"] == "2026-11-04"


def test_an_exercise_swapped_after_the_window_started_uses_only_its_own_sets(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    _log(uid, ex_id, date(2026, 11, 5), start)                          # sets of the OLD exercise belong to the old one
    _clock(monkeypatch, date(2026, 11, 7))
    with session_scope() as s:
        new_id = service.swap_suggestions(s, uid, eid)["suggested"][0]["exercise_id"]
        service.swap_exercise(s, uid, eid, new_id)
    rows = _review(uid, date(2026, 11, 11), monkeypatch)
    assert _rows(rows, ex_id) == []                                      # the old exercise is gone from the plan, its sets do not carry over
    assert _rows(rows, new_id)[0]["decision"] == "empty_hold"


# ---------------------------------------------------------------- old data and the other week rules
def test_a_chain_left_on_old_monday_weeks_joins_the_persons_own_windows(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    with session_scope() as s:
        s.get(GymPlanEntry, eid).last_review_week = date(2026, 11, 9)   # a Monday, from before windows followed sign-up
    _log(uid, ex_id, date(2026, 11, 12), start)
    rows = _rows(_review(uid, date(2026, 11, 18), monkeypatch), ex_id)
    assert [r["week_start"] for r in rows] == ["2026-11-11"]            # joins at the next window start, no overlap


def test_a_recovery_week_covering_four_days_makes_the_window_a_recovery_window(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    with session_scope() as s:
        s.add(GymRecoveryWeek(user_id=uid, week_start=date(2026, 11, 9)))   # Mon 9 to Sun 15 Nov
    _log(uid, ex_id, date(2026, 11, 5), start)
    _log(uid, ex_id, date(2026, 11, 12), start)
    rows = {r["week_start"]: r["decision"] for r in _rows(_review(uid, date(2026, 11, 18), monkeypatch), ex_id)}
    assert rows["2026-11-04"] == "progress"                             # only 2 of its days (9 and 10 Nov) overlap: judged
    assert rows["2026-11-11"] == "recovery_week"                        # 5 of its days overlap: not judged


def test_a_break_covering_four_days_of_the_window_is_paused(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    with session_scope() as s:
        s.add(GymPause(user_id=uid, start_on=date(2026, 11, 12), end_on=date(2026, 11, 16), reason="travelling"))
    rows = {r["week_start"]: r["decision"] for r in _rows(_review(uid, date(2026, 11, 18), monkeypatch), ex_id)}
    assert rows == {"2026-11-04": "empty_hold", "2026-11-11": "paused"}


def test_credit_covered_days_are_excused_in_the_window_they_fall_in(make_user, monkeypatch):
    uid = _signup(make_user, monkeypatch)
    with session_scope() as s:
        prof = s.get(GymProfile, uid)
        days = [d for d in (date(2026, 11, 4) + D(days=i) for i in range(14)) if rest_credits.planned_category(prof, d) != "rest"]
        covered = next(d for d in days if d >= date(2026, 11, 11))      # a planned training day in the second window
        s.add(GymRestCredit(user_id=uid, earned_on=covered - D(days=20), earned_by="lift", used_for=covered))
    with session_scope() as s:
        prof = s.get(GymProfile, uid)
        assert sum(rest_credits.excused_by_category(s, uid, date(2026, 11, 11), prof).values()) == 1
        assert rest_credits.excused_by_category(s, uid, date(2026, 11, 4), prof) == {}


# ---------------------------------------------------------------- what the screens read
def test_the_plan_counts_sessions_since_the_window_started(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    _log(uid, ex_id, date(2026, 11, 10), start)                         # last window's Tuesday
    _log(uid, ex_id, date(2026, 11, 12), start)                         # this window
    _clock(monkeypatch, date(2026, 11, 12))
    with session_scope() as s:
        days = service.get_plan(s, uid)["days"]
    entry = next(e for d in days.values() for e in d if e["entry_id"] == eid)
    assert entry["week"]["sessions_done"] == 1


def test_the_weekly_history_is_listed_by_window_start(make_user, monkeypatch, on):
    uid = _signup(make_user, monkeypatch)
    eid, ex_id, start = _engine_entry(uid)
    _log(uid, ex_id, date(2026, 11, 5), start)
    _clock(monkeypatch, date(2026, 11, 11))
    with session_scope() as s:
        weeks = service.weekly_reviews(s, uid)["weeks"]
        latest = service.weekly_latest(s, uid)
    assert [w["week_start"] for w in weeks] == ["2026-11-04"]
    assert latest and latest["week_start"] == "2026-11-04"
