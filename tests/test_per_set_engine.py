import itertools
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select, update

from app.gym import per_set, progression as pg, service
from app.gym.loader import load_gym_exercises
from app.gym.models import (
    GymExercise, GymPlanEntry, GymProfile, GymRecoveryWeek, GymSetLog, GymSetTarget, GymWeeklyReview,
)
from app.platform.db import session_scope

D = date
WEEK, ON = D(2026, 11, 2), D(2026, 11, 9)           # Monday 2 Nov; the check runs on Monday 9 Nov


@pytest.fixture(scope="module", autouse=True)
def _seed(app):
    with session_scope() as s:
        load_gym_exercises(s)


# ---------------------------------------------------------------- the maths on its own
def test_the_worked_examples_from_the_design():
    pick = lambda t: (t["reps"], t["weight"])
    assert pick(pg.next_target(12, 40, 5)) == (13, 40.0)       # one more rep: 13.05 rounds to 13, still inside the range
    assert pick(pg.next_target(13, 40, 5)) == (9, 45.0)        # over 13 reps: a step up, reps come down
    assert pick(pg.next_target(8, 40, 5)) == (9, 40.0)         # +1 rep
    assert pick(pg.next_target(4, 40, 5)) == (10, 35.0)        # under 8 reps: a step down
    assert pick(pg.next_target(13, 55, 5)) == (10, 60.0)


def test_gain_comes_from_the_step_and_slows_with_the_load():
    assert pg.weekly_gain(5, 40) == pytest.approx(0.025)
    assert pg.weekly_gain(5, 100) == pytest.approx(0.01)
    assert pg.weekly_gain(2.5, 20) == pytest.approx(0.025)


def test_a_step_is_never_a_huge_share_of_a_light_weight():
    assert pg.effective_step(5, 40) == 5
    assert pg.effective_step(5, 20) == 2.5                                                    # 20% of 20 kg is 4 kg: use 2.5
    assert pg.effective_step(5, 10) == 2.5
    out = pg.next_target(13, 20, 5)
    assert out["weight"] == 22.5 and pg.REP_LO <= out["reps"] <= pg.REP_HI


def test_the_weight_never_passes_the_level_ceiling():
    out = pg.next_target(13, 80, 5, ceiling=80)
    assert (out["reps"], out["weight"], out["capped"]) == (13, 80.0, True)
    out = pg.next_target(13, 77.5, 5, ceiling=80)                                              # a step would pass 80: go to 80 itself
    assert out["capped"] is True and out["weight"] == 80.0 and pg.REP_LO <= out["reps"] <= pg.REP_HI
    assert pg.next_target(13, 80, 5)["weight"] == 85.0                                         # no ceiling (Elite): keeps going


def test_the_weight_never_drops_below_the_floor():
    out = pg.next_target(3, 20, 5, floor_weight=17.5)
    assert out["weight"] >= 17.5 and out["reps"] == pg.REP_LO or pg.REP_LO <= out["reps"] <= pg.REP_HI


def test_rounding_goes_half_up():
    assert pg.half_up(8.5) == 9 and pg.half_up(8.49) == 8 and pg.half_up(12.5) == 13


def test_a_week_is_averaged_not_best_of():
    e, anchor = pg.aggregate_slot([(10, 35), (11, 35)])
    assert e == pytest.approx(47.25) and anchor == 35
    assert pg.aggregate_slot([(10, 35), (8, 40), (9, 40)])[1] == 40                            # the weight used most often
    assert pg.aggregate_slot([(10, 35), (9, 40)])[1] == 40                                     # a tie goes to the latest
    with pytest.raises(ValueError):
        pg.aggregate_slot([])


def test_overhead_press_week_with_two_sessions():
    nxt = lambda samples, step=5: pg.next_from_strength(*pg.aggregate_slot(samples)[:1], pg.aggregate_slot(samples)[1], step)
    assert (nxt([(10, 35), (11, 35)])["reps"], nxt([(10, 35), (11, 35)])["weight"]) == (12, 35.0)
    assert (nxt([(9, 35), (8, 35)])["reps"], nxt([(9, 35), (8, 35)])["weight"]) == (10, 35.0)
    assert (nxt([(7, 30), (9, 30)])["reps"], nxt([(7, 30), (9, 30)])["weight"]) == (9, 30.0)


def test_the_result_is_always_inside_the_rules():
    for reps, weight, step in itertools.product(range(1, 22), (10, 17.5, 20, 32.5, 40, 55, 80, 120), (2.5, 5)):
        out = pg.next_target(reps, weight, step)
        assert pg.REP_LO <= out["reps"] <= pg.REP_HI, (reps, weight, step, out)
        assert out["weight"] > 0 and out["weight"] % 2.5 == 0, (reps, weight, step, out)


def test_bad_input_is_refused():
    for bad in ((0, 40), (10, 0), (10, -5)):
        with pytest.raises(ValueError):
            pg.next_target(bad[0], bad[1], 5)


def test_beating_the_suggestions_climbs_faster():
    def run(extra):
        reps, weight = 10, 40.0
        for _ in range(6):
            did = min(13, reps + extra)
            nxt = pg.next_target(did, weight, 5)
            reps, weight = nxt["reps"], nxt["weight"]
        return weight
    assert run(0) == 45.0 and run(3) == 65.0 and run(3) > run(0)


# ---------------------------------------------------------------- the weekly update on real data
def _setup(client, make_user, *, load_type="barbell_total", weight=40.0, reps=8, dismissed=True, plan_code="ppl_6day", exercise=None):
    user = make_user(plan_code=plan_code)
    uid = user["user_id"]
    with session_scope() as s:
        ex = exercise and s.get(GymExercise, exercise) or s.scalars(select(GymExercise).where(
            GymExercise.load_type == load_type, GymExercise.start_weight_kg.is_not(None), GymExercise.start_weight_kg > 0,
            GymExercise.levelup_weight_kg.is_not(None)).order_by(GymExercise.exercise_id)).first()
        s.execute(delete(GymPlanEntry).where(GymPlanEntry.user_id == uid))
        s.flush()
        entry = GymPlanEntry(user_id=uid, day_category=ex.category, position=1, exercise_id=ex.exercise_id, sets=3,
                             target_reps=reps, working_weight_kg=weight, added_week=D(2026, 10, 26),
                             last_review_week=WEEK, ceiling_dismissed=dismissed)
        s.add(entry)
        s.flush()
        eid, ex_id = entry.id, ex.exercise_id
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 10, 5, 6, tzinfo=timezone.utc)
    return user, uid, eid, ex_id


def _log(uid, ex_id, day, sets, flag=None):
    with session_scope() as s:
        for n, (reps, weight) in enumerate(sets, start=1):
            s.add(GymSetLog(user_id=uid, exercise_id=ex_id, logged_on=day, set_number=n, reps=reps, weight_kg=weight,
                            flag=flag if isinstance(flag, str) else (flag[n - 1] if flag else None)))


def _review(uid, on=ON):
    with session_scope() as s:
        return service.run_weekly_review(s, uid, on=on)


def _targets(eid):
    with session_scope() as s:
        rows = s.scalars(select(GymSetTarget).where(GymSetTarget.entry_id == eid).order_by(GymSetTarget.set_number)).all()
        e = s.get(GymPlanEntry, eid)
        return [(r.target_reps, float(r.target_weight_kg)) for r in rows], (e.target_reps, float(e.working_weight_kg))


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("GYM_PER_SET_ENGINE", "true")


def test_each_set_is_worked_out_from_what_was_done(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    _log(uid, ex_id, D(2026, 11, 2), [(12, 40), (8, 40), (12, 35)])
    rows = _review(uid)
    assert len(rows) == 1 and rows[0]["decision"] == "progress"
    sets, entry = _targets(eid)
    assert sets[0] == (13, 40.0) and sets[1] == (9, 40.0)
    third = pg.next_target(12, 35, 5)
    assert sets[2] == (third["reps"], third["weight"])
    assert entry == (13, 40.0)                                                              # the older fields follow set 1
    assert "Set 1: 8x40 -> 13x40" in rows[0]["reason"] and "Set 2: 8x40 -> 9x40" in rows[0]["reason"]


def test_two_sessions_in_a_week_are_averaged(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user, weight=35.0)
    _log(uid, ex_id, D(2026, 11, 2), [(10, 35), (9, 35), (7, 30)])
    _log(uid, ex_id, D(2026, 11, 5), [(11, 35), (8, 35), (9, 30)])
    _review(uid)
    assert _targets(eid)[0] == [(12, 35.0), (10, 35.0), (9, 30.0)]


def test_a_missing_set_copies_the_set_before_it(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    _log(uid, ex_id, D(2026, 11, 2), [(8, 80), (5, 80)])                                    # only two sets, the second one failed early
    _review(uid)
    sets, _ = _targets(eid)
    assert sets[0] == (8, 80.0) and sets[1] == (8, 75.0) and sets[2] == sets[1]


def test_a_week_with_nothing_logged_changes_nothing(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    rows = _review(uid)
    assert rows[0]["decision"] == "empty_hold" and rows[0]["new_target_reps"] == 8 and rows[0]["new_weight_kg"] == 40.0
    assert _targets(eid)[0] == []                                                           # nothing was stored


def test_very_light_or_heavy_sets_that_were_flagged_are_left_out(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    _log(uid, ex_id, D(2026, 11, 2), [(12, 70), (9, 40), (9, 40)], flag=["heavy", None, None])
    _review(uid)
    sets, _ = _targets(eid)
    assert sets[0] == (8, 40.0) or sets[0][1] <= 40.0                                       # the flagged 70 kg set did not lift set 1
    assert sets[1][1] == 40.0


def test_sets_beyond_the_third_are_ignored(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    _log(uid, ex_id, D(2026, 11, 2), [(9, 40), (9, 40), (9, 40), (13, 100)])
    _review(uid)
    sets, _ = _targets(eid)
    assert all(w == 40.0 for _, w in sets)


def test_fixed_and_recovery_week_exercises_do_not_change(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    with session_scope() as s:
        s.get(GymPlanEntry, eid).locked = True
    _log(uid, ex_id, D(2026, 11, 2), [(13, 40), (13, 40), (13, 40)])
    assert _review(uid)[0]["decision"] == "locked" and _targets(eid)[0] == []
    user2, uid2, eid2, ex2 = _setup(client, make_user)
    with session_scope() as s:
        s.add(GymRecoveryWeek(user_id=uid2, week_start=WEEK))
    _log(uid2, ex2, D(2026, 11, 2), [(13, 40), (13, 40), (13, 40)])
    assert _review(uid2)[0]["decision"] == "recovery_week" and _targets(eid2)[0] == []


def test_breaks_and_credits_never_lower_a_target(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    with session_scope() as s:
        e, ex = s.get(GymPlanEntry, eid), s.get(GymExercise, ex_id)
        week_days = {WEEK + timedelta(days=i) for i in range(7)}
        assert per_set.review_week(s, uid, e, ex, WEEK, week_days, 2, False)["decision"] == "paused"
        assert per_set.review_week(s, uid, e, ex, WEEK + timedelta(days=7), set(), 0, False)["decision"] == "excused"
        assert (e.target_reps, float(e.working_weight_kg)) == (8, 40.0)


def test_reaching_the_ceiling_starts_the_level_up_choice(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user, dismissed=False)
    with session_scope() as s:
        ceiling = float(s.get(GymExercise, ex_id).levelup_weight_kg)
        s.get(GymPlanEntry, eid).working_weight_kg = ceiling
    _log(uid, ex_id, D(2026, 11, 2), [(13, ceiling), (12, ceiling), (11, ceiling)])
    rows = _review(uid)
    assert "Level up" in rows[0]["reason"]
    sets, _ = _targets(eid)
    assert all(w <= ceiling for _, w in sets)                                               # never above the ceiling
    with session_scope() as s:
        from app.gym import levels
        assert levels.has_pending(s, uid, ex_id)
    _log(uid, ex_id, D(2026, 11, 10), [(13, ceiling)] * 3)
    assert _review(uid, on=D(2026, 11, 16))[0]["decision"] == "hold"                         # waits for the choice


def test_bodyweight_and_assisted_exercises_keep_the_older_check(client, make_user, on):
    assert per_set.applies_to("barbell_total", False, 20) and per_set.applies_to("dumbbell_each", False, 10) and per_set.applies_to("stack", False, 30)
    assert not per_set.applies_to("bodyweight_added", False, 0.0)                           # Push-Up, Pull-Up
    assert not per_set.applies_to("stack", True, None)                                      # assisted machines
    with session_scope() as s:
        pull_up = s.scalars(select(GymExercise).where(GymExercise.name == "Pull-Up")).first()
        assisted = s.scalars(select(GymExercise).where(GymExercise.start_weight_kg.is_(None),
                                                       GymExercise.name.ilike("%assisted%"))).first()
        assert not per_set.uses_engine(pull_up) and not per_set.uses_engine(assisted)
    user, uid, eid, _ = _setup(client, make_user, exercise=pull_up.exercise_id, weight=0.0, reps=7)
    _log(uid, pull_up.exercise_id, D(2026, 11, 2), [(8, 0), (8, 0), (8, 0)])
    _review(uid)
    assert _targets(eid)[0] == []                                                           # no per-set targets were made


def test_with_the_switch_off_nothing_changes(client, make_user, monkeypatch):
    monkeypatch.delenv("GYM_PER_SET_ENGINE", raising=False)
    user, uid, eid, ex_id = _setup(client, make_user, reps=7)
    _log(uid, ex_id, D(2026, 11, 2), [(12, 40), (8, 40), (12, 35)])
    _review(uid)
    assert _targets(eid)[0] == []
    plan = client.get("/v1/gym/plan", headers=user["headers"]).get_json()["days"]
    assert all("set_targets" not in e for c in plan for e in plan[c])


def test_the_plan_shows_three_targets_and_keeps_the_older_fields(client, make_user, on):
    user = make_user(plan_code="ppl_6day")
    plan = client.get("/v1/gym/plan", headers=user["headers"]).get_json()["days"]
    weighted = [e for c in plan for e in plan[c] if e["exercise"]["load_type"] in per_set.ENGINE_LOAD_TYPES and not e["exercise"]["is_assisted"]]
    bodyweight = [e for c in plan for e in plan[c] if e["exercise"]["load_type"] == "bodyweight_added"]
    assert weighted
    for e in weighted:
        assert [t["set_number"] for t in e["set_targets"]] == [1, 2, 3]
        assert all(t["target_reps"] == 8 for t in e["set_targets"])                          # week 1 starts at the bottom of the range
        assert e["target_reps"] == 8 and e["working_weight_kg"] == e["set_targets"][0]["target_weight_kg"]
    assert all("set_targets" not in e for e in bodyweight)
    assert all(e["target_reps"] == 7 for e in bodyweight)


def test_swapping_resets_the_set_targets(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    _log(uid, ex_id, D(2026, 11, 2), [(12, 40), (8, 40), (12, 35)])
    _review(uid)
    assert _targets(eid)[0]
    with session_scope() as s:                                                              # the heavy week may have opened a level-up choice: answer it first, as a person now must
        from app.gym import levels
        for prompt in s.scalars(select(levels.GymLevelPrompt).where(levels.GymLevelPrompt.user_id == uid, levels.GymLevelPrompt.resolved_at.is_(None))):
            if prompt.kind == "level_up":
                levels.resolve(s, uid, prompt.id, "keep")
    with session_scope() as s:
        entry = s.get(GymPlanEntry, eid)
        ex = s.get(GymExercise, ex_id)
        new = s.scalars(select(GymExercise).where(GymExercise.muscle_group == ex.muscle_group,
                                                  GymExercise.exercise_id != ex_id, GymExercise.load_type == ex.load_type,
                                                  GymExercise.start_weight_kg > 0)).first()
        service.swap_exercise(s, uid, eid, new.exercise_id)
    sets, entry = _targets(eid)
    assert sets == [] and entry[0] == 8


def test_logging_lighter_sets_no_longer_changes_the_plan_straight_away(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user, weight=40.0, reps=9)
    with session_scope() as s:
        s.get(GymPlanEntry, eid).last_review_week = service._week_start(service.today_ist())
    r = client.post(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 9, "weight_kg": 35}] * 3, "confirmed": True}, headers=user["headers"])
    assert r.status_code == 200 and r.get_json()["progression"]["type"] != "adapt"
    assert _targets(eid)[1] == (9, 40.0)                                                   # the weekly update will follow instead


def test_a_week_is_only_reviewed_once(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user)
    _log(uid, ex_id, D(2026, 11, 2), [(9, 40), (9, 40), (9, 40)])
    _review(uid)
    first = _targets(eid)
    assert _review(uid) == []
    assert _targets(eid) == first
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymWeeklyReview).where(GymWeeklyReview.user_id == uid)) == 1


def test_following_the_plan_exactly_still_progresses_at_heavy_weights(client, make_user, on):
    """At 80 kg the weekly gain is under half a rep. The exact target is kept, so doing what the app asks still moves up."""
    with session_scope() as s:
        hip_thrust = s.scalars(select(GymExercise).where(GymExercise.name == "Barbell Hip Thrust (Bench)")).first().exercise_id   # ceiling 100 kg
    user, uid, eid, ex_id = _setup(client, make_user, weight=80.0, reps=8, exercise=hip_thrust)
    seen = []
    for week in range(5):
        monday = WEEK + timedelta(days=7 * week)
        with session_scope() as s:
            entry = s.get(GymPlanEntry, eid)
            sets = per_set.get_targets(s, entry)
        _log(uid, ex_id, monday, [(t["target_reps"], t["target_weight_kg"]) for t in sets])
        _review(uid, on=monday + timedelta(days=7))
        seen.append(_targets(eid)[0][0])
    assert seen[0] == (8, 80.0)                                       # week 1: under half a rep, so no visible change yet
    assert seen[-1] != seen[0] and (seen[-1][0] > 8 or seen[-1][1] > 80.0)


def test_falling_short_starts_again_from_what_was_done(client, make_user, on):
    user, uid, eid, ex_id = _setup(client, make_user, weight=40.0, reps=10)
    _log(uid, ex_id, WEEK, [(6, 40), (6, 40), (6, 40)])             # far under the plan of 10 x 40
    _review(uid)
    reps, weight = _targets(eid)[0][0]
    assert weight < 40.0 or reps < 10                               # the target follows the person down


# ---------------------------------------------------------------- a week with very different loads must never lock anyone out
def test_a_light_day_and_a_heavy_day_in_one_week_still_get_a_target():
    e, anchor = pg.aggregate_slot([(15, 32.5), (3, 57.5)])
    assert e < anchor                                              # the case that used to raise an error and lock the person out
    out = pg.next_from_strength(e, anchor, 5.0)
    assert (out["reps"], out["weight"]) == (10, 42.5)              # between the light day (15 x 32.5) and the heavy day (3 x 57.5)


def test_a_week_that_averages_below_one_rep_never_raises_and_stays_inside_the_rules():
    import random
    rnd = random.Random(7)
    for _ in range(20000):
        sessions = [(rnd.randint(1, 30), rnd.choice([x * 2.5 for x in range(1, 81)])) for _ in range(rnd.choice([1, 2, 2, 3]))]
        e, anchor = pg.aggregate_slot(sessions)
        step = rnd.choice([2.5, 5.0])
        out = pg.next_from_strength(e, anchor, step, ceiling=rnd.choice([None, anchor * 1.5 + 10]), floor_weight=max(step, pg.snap(0.5 * anchor)))
        assert pg.REP_LO <= out["reps"] <= pg.REP_HI and out["weight"] > 0 and out["weight"] % 2.5 == 0, (sessions, out)


def test_the_fix_changes_nothing_where_the_old_rule_worked():
    # the new starting weight is only used when the strength is at or below the weight; every other call is unchanged
    assert pg.next_target(12, 40.0, 5.0)["reps"] == 13 and pg.next_target(12, 40.0, 5.0)["weight"] == 40.0
    assert pg.next_target(13, 40.0, 5.0)["reps"] == 9 and pg.next_target(13, 40.0, 5.0)["weight"] == 45.0
    with pytest.raises(ValueError):
        pg.next_target(0, 40.0, 5.0)                                # zero reps is still refused as bad input


def test_one_failing_set_keeps_its_old_target_and_never_breaks_the_week(monkeypatch):
    old = [{"set_number": i, "target_reps": 8, "target_weight_kg": 40.0, "target_strength": None} for i in (1, 2, 3)]
    data = {k: [(10, 40.0, D(2026, 11, 2))] for k in (1, 2, 3)}
    real, calls = pg.next_from_strength, {"n": 0}

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom")
        return real(*a, **kw)

    monkeypatch.setattr(pg, "next_from_strength", flaky)
    problems = []
    new, copied = per_set.compute(data, old, 5.0, ceiling=None, floor_weight=20.0, problems=problems)
    assert problems == [2] and new[1] == old[1] and copied == [False, True, False]
    assert new[0]["target_reps"] > 8 and new[2]["target_reps"] > 8


def test_a_light_and_a_heavy_session_work_end_to_end_without_an_error(client, make_user, on):
    with session_scope() as s:
        hip = s.scalars(select(GymExercise).where(GymExercise.name == "Barbell Hip Thrust (Bench)")).first().exercise_id     # ceiling 100 kg
    user, uid, eid, ex_id = _setup(client, make_user, weight=32.5, reps=8, exercise=hip)           # six-day plan: two sessions a week
    _log(uid, ex_id, D(2026, 11, 2), [(15, 32.5)] * 3)             # Monday: light, high reps
    _log(uid, ex_id, D(2026, 11, 5), [(3, 57.5)] * 3)              # Thursday: heavy, low reps
    rows = _review(uid)
    assert len(rows) == 1 and "could not work out" not in rows[0]["reason"]
    assert _targets(eid)[0] == [(10, 42.5)] * 3
    h = user["headers"]
    for path in ("/v1/gym/plan", "/v1/gym/today", "/v1/gym/weekly", "/v1/gym/dashboard", "/v1/gym/levels"):
        assert client.get(path, headers=h).status_code == 200, path
    r = client.post(f"/v1/gym/plan/{eid}/log", json={"sets": [{"reps": 10, "weight_kg": 42.5}] * 3}, headers=h)
    assert r.status_code == 200
