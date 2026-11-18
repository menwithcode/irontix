"""Parallel and double requests must never crash or duplicate anything.

The web app of a new person asks for profile, plan, today and dashboard at the same moment; a double tap on "Pause my
plan" or on the onboarding button sends the same request twice. Real parallel requests are used here."""
import threading
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.gym import per_set, service
from app.gym.models import GymExercise, GymPause, GymPlanEntry, GymProfile
from app.platform.db import session_scope


def _parallel(app, calls):
    """Run every call at the same moment, each with its own test client. Returns the results in order."""
    barrier = threading.Barrier(len(calls))
    out = [None] * len(calls)

    def run(i, fn):
        c = app.test_client()
        barrier.wait()
        try:
            out[i] = fn(c)
        except Exception as exc:                      # a crash inside the request shows up as a failed assertion below
            out[i] = repr(exc)

    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=90)
    return out


def test_parallel_first_calls_of_a_new_person_never_crash(app, make_user):
    for _ in range(6):                                # the race is timing dependent, so try several new people
        h = make_user(onboard=False)["headers"]
        calls = [lambda c, p=p: c.get(p, headers=h).status_code
                 for p in ("/v1/gym/profile", "/v1/gym/plan", "/v1/gym/today", "/v1/gym/dashboard")]
        assert _parallel(app, calls) == [200, 200, 200, 200]


def test_a_double_tap_on_pause_starts_one_break(app, client, make_user):
    user = make_user()
    h, uid = user["headers"], user["user_id"]
    results = _parallel(app, [lambda c: c.post("/v1/gym/pause", json={"reason": "busy"}, headers=h).status_code] * 6)
    assert sorted(results) == [201, 409, 409, 409, 409, 409], results           # one break, the rest refused cleanly
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymPause).where(GymPause.user_id == uid, GymPause.end_on.is_(None))) == 1
    assert client.post("/v1/gym/resume", headers=h).status_code == 200            # a single resume ends it
    with session_scope() as s:
        assert service.active_pause(s, uid) is None


def test_a_double_submit_of_onboarding_builds_one_plan(app, client, make_user):
    body = {"age": 30, "level": "easy", "plan_code": "ppl_3day"}
    reference = make_user()                                                       # one normal, single onboarding for comparison
    with session_scope() as s:
        expected = s.scalar(select(func.count()).select_from(GymPlanEntry).where(GymPlanEntry.user_id == reference["user_id"]))
    user = make_user(onboard=False)
    h, uid = user["headers"], user["user_id"]
    results = _parallel(app, [lambda c: c.post("/v1/gym/onboarding", json=body, headers=h).status_code] * 4)
    assert results == [201, 201, 201, 201], results                               # nobody gets a 500
    with session_scope() as s:
        ids = s.scalars(select(GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == uid)).all()
        assert len(ids) == len(set(ids)) == expected                              # one plan, no duplicates
        assert s.get(GymProfile, uid).onboarded_at is not None


# ---------------------------------------------------------------- the "welcome back" ease after a long break
def _resume_after_40_days(client, make_user, monkeypatch, engine):
    monkeypatch.setenv("GYM_PER_SET_ENGINE", "true" if engine else "false")
    user = make_user(plan_code="ppl_6day", level="medium")
    h, uid = user["headers"], user["user_id"]
    assert client.get("/v1/gym/plan", headers=h).status_code == 200            # reading the plan creates the per-set targets
    assert client.post("/v1/gym/pause", json={"reason": "busy"}, headers=h).status_code == 201
    with session_scope() as s:
        s.scalar(select(GymPause).where(GymPause.user_id == uid)).start_on = service.today_ist() - timedelta(days=39)

    def snapshot():
        with session_scope() as s:
            rows = s.scalars(select(GymPlanEntry).where(GymPlanEntry.user_id == uid)).all()
            entries = {e.id: (e.target_reps, float(e.working_weight_kg or 0), e.adjust_note) for e in rows}
            targets = {e.id: [(t["target_reps"], float(t["target_weight_kg"])) for t in per_set.get_targets(s, e)]
                       for e in rows if engine and per_set.uses_engine(s.get(GymExercise, e.exercise_id))}
            return entries, targets

    before = snapshot()
    r = client.post("/v1/gym/resume", headers=h)
    assert r.status_code == 200
    return r.get_json(), before, snapshot()


def test_a_break_never_lowers_the_targets_of_per_set_exercises(client, make_user, monkeypatch):
    body, (before_entries, before_targets), (after_entries, after_targets) = _resume_after_40_days(client, make_user, monkeypatch, True)
    assert body["days_paused"] >= 40 and body["eased_exercises"] == 0
    assert after_entries == before_entries and after_targets == before_targets     # nothing changed, and no "eased" note
    assert all(note is None for _, _, note in after_entries.values())
    assert before_targets, "the plan must have per-set targets for this test to mean anything"


def test_without_the_engine_the_old_welcome_back_ease_still_applies(client, make_user, monkeypatch):
    body, (before_entries, _), (after_entries, _) = _resume_after_40_days(client, make_user, monkeypatch, False)
    assert body["eased_exercises"] > 0 and body["ease_pct"] == 20
    lowered = [i for i in before_entries if after_entries[i][1] < before_entries[i][1]]
    assert lowered and all(after_entries[i][2] and "Welcome back" in after_entries[i][2] for i in lowered)


def test_adding_the_same_exercise_twice_at_once_adds_it_once(app, client, make_user):
    user = make_user()
    h, uid = user["headers"], user["user_id"]
    with session_scope() as s:
        in_plan = set(s.scalars(select(GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == uid)))
        new_id = s.scalars(select(GymExercise.exercise_id).where(GymExercise.category == "push", GymExercise.exercise_id.not_in(in_plan))
                           .order_by(GymExercise.exercise_id)).first()
    results = _parallel(app, [lambda c: c.post("/v1/gym/plan", json={"exercise_id": new_id}, headers=h).status_code] * 6)
    assert sorted(results) == [201, 409, 409, 409, 409, 409], results                 # one add, the rest refused cleanly
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymPlanEntry).where(GymPlanEntry.user_id == uid, GymPlanEntry.exercise_id == new_id)) == 1


# ---------------------------------------------------------------- a double-submitted workout log
def _today_sets(uid, ex_id):
    with session_scope() as s:
        from app.gym.models import GymSetLog
        return [(r.set_number, r.reps, float(r.weight_kg)) for r in s.scalars(
            select(GymSetLog).where(GymSetLog.user_id == uid, GymSetLog.exercise_id == ex_id,
                                    GymSetLog.logged_on == service.today_ist()).order_by(GymSetLog.id))]


def _first_entry(client, h):
    e = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    return e["entry_id"], e["exercise"]["exercise_id"], e["working_weight_kg"]


def test_the_same_save_sent_twice_leaves_the_sets_once(client, make_user):
    user = make_user()
    h, uid = user["headers"], user["user_id"]
    eid, ex_id, w = _first_entry(client, h)
    body = {"sets": [{"reps": 8, "weight_kg": w}] * 3}
    assert client.post(f"/v1/gym/plan/{eid}/log", json=body, headers=h).status_code == 200
    assert client.post(f"/v1/gym/plan/{eid}/log", json=body, headers=h).status_code == 200
    assert _today_sets(uid, ex_id) == [(1, 8, w), (2, 8, w), (3, 8, w)]               # one copy, normal set numbers


def test_a_second_save_with_different_numbers_replaces_the_first(client, make_user):
    user = make_user()
    h, uid = user["headers"], user["user_id"]
    eid, ex_id, w = _first_entry(client, h)
    client.post(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 8, "weight_kg": w}] * 3}, headers=h)
    client.post(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 10, "weight_kg": w}] * 2}, headers=h)
    assert _today_sets(uid, ex_id) == [(1, 10, w), (2, 10, w)]


def test_six_parallel_saves_leave_one_copy(app, client, make_user):
    user = make_user()
    h, uid = user["headers"], user["user_id"]
    eid, ex_id, w = _first_entry(client, h)
    body = {"sets": [{"reps": 8, "weight_kg": w}] * 3}
    results = _parallel(app, [lambda c: c.post(f"/v1/gym/plan/{eid}/log", json=body, headers=h).status_code] * 6)
    assert results == [200] * 6, results
    assert _today_sets(uid, ex_id) == [(1, 8, w), (2, 8, w), (3, 8, w)]


def test_one_set_sent_three_times_does_not_earn_a_rest_day_credit(client, make_user, monkeypatch):
    from app.gym import rest_credits
    user = make_user(plan_code="ppl_6day")
    h, uid = user["headers"], user["user_id"]
    eid, ex_id, w = _first_entry(client, h)
    with session_scope() as s:
        profile = s.get(GymProfile, uid)
        d = service.today_ist()
        while rest_credits.planned_category(profile, d) != "rest":                    # the 6-day plan rests on Sunday
            d += timedelta(days=1)
    monkeypatch.setattr(service, "today_ist", lambda: d)
    one = {"sets": [{"reps": 8, "weight_kg": w}]}
    for _ in range(3):
        client.post(f"/v1/gym/plan/{eid}/log", json=one, headers=h)
    assert len(_today_sets(uid, ex_id)) == 1
    with session_scope() as s:
        assert rest_credits.balance(s, uid) == 0


# ---------------------------------------------------------------- water, recovery week and recovery day arriving twice
def test_parallel_first_water_writes_never_crash_and_leave_one_row(app, client, make_user):
    from app.gym.models import GymWaterLog
    user = make_user()
    h, uid = user["headers"], user["user_id"]
    results = _parallel(app, [lambda c, n=n: c.put("/v1/gym/water", json={"glasses": n}, headers=h).status_code for n in (1, 2, 3, 4, 5, 6)])
    assert results == [200] * 6, results
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymWaterLog).where(GymWaterLog.user_id == uid)) == 1


def test_parallel_recovery_week_starts_give_one_success_and_clean_refusals(app, client, make_user):
    h = make_user()["headers"]
    results = _parallel(app, [lambda c: c.post("/v1/gym/recovery-week", headers=h).status_code] * 6)
    assert sorted(results) == [201, 409, 409, 409, 409, 409], results


def test_parallel_recovery_day_logs_give_one_success_and_clean_refusals(app, client, make_user, monkeypatch):
    from app.gym import rest_credits
    user = make_user(plan_code="ppl_6day")
    h, uid = user["headers"], user["user_id"]
    with session_scope() as s:
        profile = s.get(GymProfile, uid)
        d = service.today_ist()
        while rest_credits.planned_category(profile, d) != "rest":
            d += timedelta(days=1)
    monkeypatch.setattr(service, "today_ist", lambda: d)                                       # a rest day: the recovery day is available
    results = _parallel(app, [lambda c: c.post("/v1/gym/recovery", json={}, headers=h).status_code] * 6)
    assert sorted(results) == [201, 422, 422, 422, 422, 422], results                          # one logged, the rest "only one per week"


# ---------------------------------------------------------------- an edit from a stale screen is refused
def test_an_edit_from_a_stale_screen_is_refused_and_a_retry_or_a_fresh_one_works(client, make_user):
    user = make_user()
    h, uid = user["headers"], user["user_id"]
    eid, ex_id, w = _first_entry(client, h)
    client.post(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 8, "weight_kg": w}] * 3}, headers=h)
    base = [{"reps": 8, "weight_kg": w}] * 3
    laptop = [{"reps": 8, "weight_kg": w}, {"reps": 8, "weight_kg": w}, {"reps": 10, "weight_kg": w}]
    phone = [{"reps": 9, "weight_kg": w}, {"reps": 8, "weight_kg": w}, {"reps": 8, "weight_kg": w}]
    put = lambda sets, b: client.put(f"/v1/gym/plan/{eid}/log", json={"sets": sets, "base": b} if b is not None else {"sets": sets}, headers=h)
    assert put(laptop, base).status_code == 200                                         # the first edit from this base works
    r = put(phone, base)                                                                # the phone still thinks set 3 is 8 reps
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "workout_changed"
    assert _today_sets(uid, ex_id)[2] == (3, 10, w)                                     # the laptop's edit survived
    assert put(laptop, base).status_code == 200                                         # a retry after a lost reply (already saved) is accepted
    assert put(phone, laptop).status_code == 200                                        # a screen that reloaded can save
    assert put(laptop, None).status_code == 200                                         # an older app without a base works as before
    assert put(laptop, "nope").status_code == 422


def test_water_taps_from_two_screens_add_up(app, client, make_user):
    h = make_user()["headers"]
    add = lambda n: client.post("/v1/gym/water/add", json={"delta": n}, headers=h)
    assert add(1).get_json()["glasses"] == 1 and add(1).get_json()["glasses"] == 2          # screen one taps twice
    r = add(1).get_json()                                                                    # screen two, still showing 0, taps once
    assert r["glasses"] == 3 and r["before"] == 2                                            # it adds up and says there were already 2
    assert add(-1).get_json()["glasses"] == 2 and add(-30).get_json()["glasses"] == 0        # never below 0
    assert add(30).get_json()["glasses"] == 30 and add(1).get_json()["glasses"] == 30        # never above the limit
    for bad in (0, 31, "1", True, None, 1.5):
        assert client.post("/v1/gym/water/add", json={"delta": bad}, headers=h).status_code == 422
    results = _parallel(app, [lambda c: c.post("/v1/gym/water/add", json={"delta": -30}, headers=h).status_code] * 1)
    h2 = make_user()["headers"]
    results = _parallel(app, [lambda c: c.post("/v1/gym/water/add", json={"delta": 1}, headers=h2).status_code] * 8)
    assert results == [200] * 8 and client.get("/v1/gym/water", headers=h2).get_json()["glasses"] == 8     # eight at once: none lost
