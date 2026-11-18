from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.gym import service
from app.gym.models import GymExercise, GymPause, GymPlanEntry, GymProfile, GymSetLog, GymWeeklyReview
from app.platform.db import session_scope

WEEK = timedelta(days=7)


def _monday(offset_weeks=0):
    return service._week_start(service.today_ist()) + WEEK * offset_weeks


def _join_on_monday(user_id):
    """These tests use Monday-to-Sunday windows, so the person must have signed up on a Monday (windows start on the sign-up day)."""
    with session_scope() as s:
        m = _monday(-12)
        s.get(GymProfile, user_id).onboarded_at = datetime(m.year, m.month, m.day, 6, tzinfo=timezone.utc)


def _pick(**where):
    with session_scope() as s:
        stmt = select(GymExercise).where(GymExercise.start_weight_kg.is_not(None)).order_by(GymExercise.exercise_id)
        for k, v in where.items():
            stmt = stmt.where(getattr(GymExercise, k) == v)
        return s.scalars(stmt).first().exercise_id


def _entry(user_id, ex_id, review_from, weight=40.0, target=8, sets=3):
    with session_scope() as s:
        ex = s.get(GymExercise, ex_id)
        e = GymPlanEntry(user_id=user_id, day_category=ex.category, position=1, exercise_id=ex_id, sets=sets,
                         target_reps=target, working_weight_kg=weight, added_week=review_from - WEEK,
                         last_review_week=review_from)
        s.add(e)
        s.flush()
        return e.id


def _log(user_id, ex_id, day, rows):
    with session_scope() as s:
        for i, (reps, w) in enumerate(rows, start=1):
            s.add(GymSetLog(user_id=user_id, exercise_id=ex_id, logged_on=day, set_number=i, reps=reps, weight_kg=w))


def _close(user_id, week_monday):
    with session_scope() as s:
        return service.run_weekly_review(s, user_id, on=week_monday + WEEK)


def _state(entry_id):
    with session_scope() as s:
        e = s.get(GymPlanEntry, entry_id)
        return e.target_reps, float(e.working_weight_kg) if e.working_weight_kg is not None else None, e.ceiling_reached_at is not None


@pytest.fixture
def lifter(make_user):
    u = make_user(onboard=False)
    return u["user_id"], _pick(load_type="barbell_total", level="medium", is_curated=True)


def test_perfect_week_moves_the_target_up_one_rep(lifter):
    uid, ex = lifter
    wk = _monday(-3)
    e = _entry(uid, ex, wk)
    _log(uid, ex, wk, [(8, 40)] * 3)
    row = _close(uid, wk)[0]
    assert row["decision"] == "progress" and row["adherence_pct"] == 100.0 and row["sessions_done"] == 1
    assert _state(e)[:2] == (9, 40.0)


def test_middling_week_holds_and_a_bad_week_eases_back(lifter):
    uid, ex = lifter
    wk = _monday(-5)
    e = _entry(uid, ex, wk, target=10)
    _log(uid, ex, wk, [(10, 40), (7, 40), (7, 40)])                   # 8 of 10 reps on two sets: 80%
    assert _close(uid, wk)[0]["decision"] == "hold" and _state(e)[0] == 10
    wk2 = wk + WEEK
    _log(uid, ex, wk2, [(4, 40)] * 3)                                  # 40%
    row = _close(uid, wk2)[0]
    assert row["decision"] == "ease_back" and _state(e)[0] == 8       # two reps lower


def test_at_the_lowest_target_a_bad_week_lowers_the_weight(lifter):
    uid, ex = lifter
    wk = _monday(-2)
    e = _entry(uid, ex, wk, target=7, weight=40.0)
    _log(uid, ex, wk, [(3, 40)] * 3)
    row = _close(uid, wk)[0]
    assert row["decision"] == "ease_back" and _state(e)[:2] == (7, 40.0 - service._step_for(40.0))


def test_top_of_the_rep_range_adds_weight_and_resets_reps(lifter):
    uid, ex = lifter
    wk = _monday(-2)
    e = _entry(uid, ex, wk, target=13, weight=40.0)
    _log(uid, ex, wk, [(13, 40)] * 3)
    _close(uid, wk)
    assert _state(e)[:2] == (7, 45.0)


def test_a_weight_step_never_exceeds_twenty_percent_and_snaps_to_real_steps():
    assert service._step_for(12.5) == 2.5 and service._step_for(20.0) == 2.5
    assert service._step_for(25.0) == 5.0 and service._step_for(40.0) == 5.0 and service._step_for(None) == 5.0


def test_lifting_lighter_lowers_the_score(lifter):
    uid, ex = lifter
    wk = _monday(-2)
    e = _entry(uid, ex, wk, target=8, weight=40.0)
    _log(uid, ex, wk, [(8, 20)] * 3)                                   # right reps, half the weight: 50%
    row = _close(uid, wk)[0]
    assert row["adherence_pct"] == 50.0 and row["decision"] == "ease_back" and _state(e)[0] == 7


def test_six_day_plan_expects_two_sessions_so_one_perfect_session_only_holds(make_user):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    _join_on_monday(uid)
    ex = _pick(load_type="barbell_total", level="medium", is_curated=True)
    wk = _monday(-3)
    e = _entry(uid, ex, wk)
    _log(uid, ex, wk, [(8, 40)] * 3)
    row = _close(uid, wk)[0]
    assert row["sessions_expected"] == 2 and row["sessions_done"] == 1 and row["decision"] == "hold"
    assert row["adherence_pct"] == 50.0 and _state(e)[0] == 8
    wk2 = wk + WEEK
    _log(uid, ex, wk2, [(8, 40)] * 3)
    _log(uid, ex, wk2 + timedelta(days=3), [(8, 40)] * 3)
    row = _close(uid, wk2)[0]
    assert row["decision"] == "progress" and row["sessions_done"] == 2 and _state(e)[0] == 9


def test_three_day_plan_needs_only_one_session(make_user):
    uid = make_user(plan_code="ppl_3day")["user_id"]
    _join_on_monday(uid)
    ex = _pick(load_type="barbell_total", level="medium", is_curated=True)
    wk = _monday(-2)
    _entry(uid, ex, wk)
    _log(uid, ex, wk, [(8, 40)] * 3)
    assert _close(uid, wk)[0]["sessions_expected"] == 1


def test_empty_weeks_hold_first_then_ease_back_gently(lifter):
    uid, ex = lifter
    wk = _monday(-3)
    e = _entry(uid, ex, wk, target=10, weight=40.0)
    with session_scope() as s:
        rows = service.run_weekly_review(s, uid, on=_monday())
    assert [r["decision"] for r in rows] == ["empty_hold", "empty_ease", "empty_hold"]
    assert _state(e)[:2] == (7, 35.0)                                  # 10% off, snapped to 2.5 kg, reps back to 7


def test_kept_fixed_exercises_are_never_changed(lifter):
    uid, ex = lifter
    wk = _monday(-2)
    e = _entry(uid, ex, wk)
    with session_scope() as s:
        s.get(GymPlanEntry, e).locked = True
    _log(uid, ex, wk, [(8, 40)] * 3)
    assert _close(uid, wk)[0]["decision"] == "locked" and _state(e)[:2] == (8, 40.0)


def test_a_paused_week_is_skipped_without_penalty(lifter):
    uid, ex = lifter
    wk = _monday(-2)
    e = _entry(uid, ex, wk, target=9)
    with session_scope() as s:
        s.add(GymPause(user_id=uid, start_on=wk - timedelta(days=1), end_on=wk + timedelta(days=6), reason="injured"))
    row = _close(uid, wk)[0]
    assert row["decision"] == "paused" and _state(e)[0] == 9


def test_each_week_is_reviewed_once_only(lifter):
    uid, ex = lifter
    wk = _monday(-2)
    _entry(uid, ex, wk)
    _log(uid, ex, wk, [(8, 40)] * 3)
    assert len(_close(uid, wk)) == 1 and _close(uid, wk) == []
    with session_scope() as s:
        assert len(s.scalars(select(GymWeeklyReview).where(GymWeeklyReview.user_id == uid)).all()) == 1


def test_reaching_the_ceiling_in_a_weekly_review_creates_a_milestone(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    ex = _pick(load_type="barbell_total", level="medium", is_curated=True)
    with session_scope() as s:
        ceiling = float(s.get(GymExercise, ex).levelup_weight_kg)
    start = ceiling - service._step_for(ceiling)
    wk = _monday(-2)
    e = _entry(uid, ex, wk, target=13, weight=start)
    _log(uid, ex, wk, [(13, start)] * 3)
    _close(uid, wk)
    assert _state(e)[2] is True
    m = client.get(f"/v1/gym/plan/{e}/milestone", headers=h)
    assert m.status_code == 200 and m.get_json()["type"] == "ceiling" and m.get_json()["suggestions"]
    assert client.post(f"/v1/gym/plan/{e}/continue", headers=h).status_code == 200
    assert client.get(f"/v1/gym/plan/{e}/milestone", headers=h).status_code == 422


def test_lighter_weights_are_followed_immediately(client, make_user):
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    ex = _pick(load_type="barbell_total", level="medium", is_curated=True)
    e = _entry(uid, ex, _monday(), weight=40.0, target=10)
    r = client.post(f"/v1/gym/plan/{e}/log", json={"sets": [{"reps": 8, "weight_kg": 35}] * 3}, headers=h).get_json()
    assert r["progression"]["type"] == "adapt" and r["progression"]["next_weight_kg"] == 35.0
    assert _state(e)[:2] == (8, 35.0)


def test_logging_reports_this_weeks_progress(client, make_user):
    user = make_user(plan_code="ppl_6day")
    h = user["headers"]
    first = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    r = client.post(f"/v1/gym/plan/{first['entry_id']}/log", json={"sets": [{"reps": first["target_reps"], "weight_kg": first["working_weight_kg"]}] * 3}, headers=h).get_json()
    assert r["session"]["on_target"] is True and r["session"]["sessions_expected"] == 2
    assert r["progression"]["type"] == "logged" and "1 of 2" in r["progression"]["message"]
    again = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    assert again["week"] == {"sessions_done": 1, "expected": 2}


def test_plan_read_closes_finished_weeks_and_the_history_endpoint_lists_them(client, make_user):
    user = make_user()
    uid, h = user["user_id"], user["headers"]
    _join_on_monday(uid)
    first = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    ex = first["exercise"]["exercise_id"]
    base = _monday(-3)
    with session_scope() as s:
        e = s.get(GymPlanEntry, first["entry_id"])
        e.last_review_week, e.added_week = base, base - WEEK
        wgt = float(e.working_weight_kg)
    for i in range(3):
        _log(uid, ex, base + WEEK * i, [(7 + i, wgt)] * 3)
    plan = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    assert plan["target_reps"] == 10                                    # 7 -> 8 -> 9 -> 10 over three perfect weeks
    wk = client.get("/v1/gym/weekly", headers=h).get_json()["weeks"]
    assert len(wk) == 3 and wk[0]["summary"]["progress"] >= 1 and wk[0]["items"][0]["reason"]
    today = client.get("/v1/gym/today", headers=h).get_json()
    assert today["weekly"] and today["weekly"]["progress"] >= 1


def test_pause_freezes_the_streak_and_logging_resumes(client, make_user):
    user = make_user(plan_code="ppl_6day")
    uid, h = user["user_id"], user["headers"]
    assert client.post("/v1/gym/pause", json={"reason": "injured"}, headers=h).status_code == 201
    assert client.post("/v1/gym/pause", json={"reason": "sick"}, headers=h).status_code == 409
    today = client.get("/v1/gym/today", headers=h).get_json()
    assert today["status"] == "paused" and today["pause"]["reason"] == "injured"
    assert client.get("/v1/gym/streak", headers=h).get_json()["current"] >= 1
    first = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    r = client.post(f"/v1/gym/plan/{first['entry_id']}/log", json={"sets": [{"reps": 7, "weight_kg": first["working_weight_kg"]}]}, headers=h).get_json()
    assert r["resumed"]["status"] == "resumed"
    assert client.get("/v1/gym/today", headers=h).get_json()["status"] != "paused"
    assert client.post("/v1/gym/resume", headers=h).status_code == 422


def test_pause_reason_is_validated(client, make_user):
    h = make_user()["headers"]
    assert client.post("/v1/gym/pause", json={"reason": "bored"}, headers=h).status_code == 422
    assert client.post("/v1/gym/pause", json={}, headers=h).status_code == 422


def test_returning_after_a_long_break_eases_the_weights(client, make_user):
    user = make_user(level="medium")
    uid, h = user["user_id"], user["headers"]
    before = {e["entry_id"]: e["working_weight_kg"] for e in client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"]}
    with session_scope() as s:
        s.add(GymPause(user_id=uid, start_on=service.today_ist() - timedelta(days=30), reason="injured"))
    out = client.post("/v1/gym/resume", headers=h).get_json()
    assert out["days_paused"] == 31 and out["ease_pct"] == 20 and out["eased_exercises"] >= 1
    after = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"]
    assert any(e["working_weight_kg"] < before[e["entry_id"]] and e["target_reps"] == 7 and "Welcome back" in (e["adjust_note"] or "") for e in after)
    note = next(e for e in after if e["adjust_note"])
    assert client.post(f"/v1/gym/plan/{note['entry_id']}/ack", headers=h).get_json()["adjust_note"] is None


def test_lock_endpoint(client, make_user):
    h = make_user()["headers"]
    e = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]["entry_id"]
    assert client.put(f"/v1/gym/plan/{e}/lock", json={"locked": True}, headers=h).get_json()["locked"] is True
    assert client.put(f"/v1/gym/plan/{e}/lock", json={"locked": "yes"}, headers=h).status_code == 422


def test_swapping_starts_a_fresh_unreviewed_exercise(client, make_user):
    h = make_user()["headers"]
    e = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    alt = client.get(f"/v1/gym/plan/{e['entry_id']}/alternatives?limit=1", headers=h).get_json()["items"][0]
    client.put(f"/v1/gym/plan/{e['entry_id']}/lock", json={"locked": True}, headers=h)
    refused = client.post(f"/v1/gym/plan/{e['entry_id']}/swap", json={"exercise_id": alt["exercise_id"]}, headers=h)
    assert refused.status_code == 409 and refused.get_json()["error"]["code"] == "exercise_locked"        # the person must confirm first
    still = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    assert still["exercise"]["exercise_id"] == e["exercise"]["exercise_id"] and still["locked"] is True    # nothing changed
    swapped = client.post(f"/v1/gym/plan/{e['entry_id']}/swap", json={"exercise_id": alt["exercise_id"], "confirm_unlock": True}, headers=h).get_json()
    assert swapped["locked"] is False and swapped["target_reps"] == 7
    assert client.get("/v1/gym/weekly", headers=h).get_json()["weeks"] == []


def test_a_stale_tab_cannot_skew_last_weeks_judgement(lifter, monkeypatch):
    uid, ex = lifter
    wk = _monday(-1)
    e = _entry(uid, ex, wk, target=8, weight=40.0)
    _log(uid, ex, wk, [(8, 40)] * 3)                                   # a perfect week
    monkeypatch.setattr(service, "today_ist", lambda: wk + WEEK)        # Monday: the user logs without reading the plan first
    with session_scope() as s:
        r = service.log_sets(s, uid, e, [{"reps": 8, "weight_kg": 35}] * 3)
    assert r["progression"]["type"] == "adapt"                          # the instant rule still follows the lighter weight
    with session_scope() as s:
        row = s.scalars(select(GymWeeklyReview).where(GymWeeklyReview.user_id == uid)).one()
    assert row.decision == "progress" and float(row.old_weight_kg) == 40.0 and row.new_target_reps == 9


# ---------------------------------------------------------------- assisted exercises: the assistance is learned from what is logged
def _assisted(make_user):
    uid = make_user(plan_code="ppl_6day")["user_id"]
    _join_on_monday(uid)
    with session_scope() as s:
        ex = s.scalars(select(GymExercise).where(GymExercise.name.ilike("%assist%"), GymExercise.start_weight_kg.is_(None))
                       .order_by(GymExercise.exercise_id)).first().exercise_id
    return uid, ex


def test_an_assisted_exercise_at_the_top_of_the_range_lowers_the_assistance_it_learned(make_user):
    uid, ex = _assisted(make_user)
    wk = _monday(-3)
    e = _entry(uid, ex, wk, weight=None, target=13)
    _log(uid, ex, wk, [(13, 30)] * 3)                                   # 13 reps with 30 kg of help
    _log(uid, ex, wk + timedelta(days=3), [(13, 30)] * 3)
    row = _close(uid, wk)[0]
    assert row["decision"] == "progress" and row["old_weight_kg"] == 30.0 and row["new_weight_kg"] == 25.0
    assert _state(e)[:2] == (7, 25.0)                                   # less help, reps reset: the message is true


def test_an_assisted_exercise_with_no_assistance_logged_holds_with_a_clear_message(make_user):
    uid, ex = _assisted(make_user)
    wk = _monday(-3)
    e = _entry(uid, ex, wk, weight=None, target=13)
    with session_scope() as s:
        for i in range(3):
            for d in (0, 3):
                s.add(GymSetLog(user_id=uid, exercise_id=ex, logged_on=wk + timedelta(days=d), set_number=i + 1, reps=13, weight_kg=None))
    row = _close(uid, wk)[0]
    assert row["decision"] == "hold" and "Log the assistance" in row["reason"]
    assert _state(e)[0] == 13                                           # the reps are not reset


def test_a_learned_assistance_is_shown_in_the_plan_even_before_the_top(make_user, client):
    uid, ex = _assisted(make_user)
    wk = _monday(-3)
    e = _entry(uid, ex, wk, weight=None, target=8)
    _log(uid, ex, wk, [(8, 25)] * 3)
    _log(uid, ex, wk + timedelta(days=3), [(8, 25)] * 3)
    _close(uid, wk)
    assert _state(e)[1] == 25.0
