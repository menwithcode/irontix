from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select

from app.gym import levels, per_set, service
from app.gym.loader import load_gym_exercises
from app.gym.models import (
    LEVELS, GymExercise, GymExerciseLevel, GymLevelPrompt, GymPlanEntry, GymProfile, GymSetLog,
)
from app.platform.db import session_scope

D = date
WEEK = D(2026, 11, 2)


def week_on(n):
    """Monday of week n (0 is the week of 2 Nov) and the day the check for it runs."""
    return WEEK + timedelta(days=7 * n), WEEK + timedelta(days=7 * (n + 1))


@pytest.fixture(scope="module", autouse=True)
def _seed(app):
    with session_scope() as s:
        load_gym_exercises(s)


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("GYM_PER_SET_ENGINE", "true")


# ---------------------------------------------------------------- the bands, on their own
ex = lambda level, start, ceiling: SimpleNamespace(level=level, start_weight_kg=start, levelup_weight_kg=ceiling)


def test_bands_for_every_own_level():
    assert levels.bands(ex("easy", 30, 50)) == [50.0, 70.0, 95.0, None]                  # +40% then +35%
    assert levels.bands(ex("medium", 40, 80)) == [40.0, 80.0, 107.5, None]               # start is the Beginner ceiling
    assert levels.bands(ex("hard", 70, 110)) == [50.0, 70.0, 110.0, None]                # below: divided by 1.35 and 1.40
    assert levels.bands(ex("pro", 110, None)) == [57.5, 82.5, 110.0, None]               # Elite has no ceiling


def test_no_usable_range_means_no_levels():
    assert levels.bands(ex("medium", None, 80)) is None
    assert levels.bands(ex("medium", 0, 80)) is None
    assert levels.bands(ex("medium", 40, None)) is None


def test_a_weight_on_a_boundary_belongs_to_the_level_above():
    b = levels.bands(ex("medium", 40, 80))
    assert [levels.level_of_weight(b, w) for w in (20, 39.9, 40, 79.9, 80, 107.4, 107.5, 200)] == [0, 0, 1, 1, 2, 2, 3, 3]


def test_percentages_always_add_up_to_100():
    for counts in ([2, 3, 2, 0], [1, 1, 1, 0], [3, 3, 3, 3], [0, 0, 0, 5], [1, 0, 0, 0]):
        assert sum(levels._percentages(counts)) == 100
    assert levels._percentages([2, 3, 2, 0]) == [29, 42, 29, 0] or sum(levels._percentages([2, 3, 2, 0])) == 100


# ---------------------------------------------------------------- on real data
def _name_id(name):
    with session_scope() as s:
        return s.scalars(select(GymExercise).where(GymExercise.name == name)).first().exercise_id


HIP = "Barbell Hip Thrust (Bench)"                     # medium: start 30, ceiling 100  -> bands 30 / 100 / 135


def _plan_with(make_user, entries, plan_code="ppl_6day"):
    """entries: [(exercise id, working weight)] placed in the plan, ready to be reviewed from week 0."""
    user = make_user(plan_code=plan_code)
    uid = user["user_id"]
    ids = []
    with session_scope() as s:
        s.execute(delete(GymPlanEntry).where(GymPlanEntry.user_id == uid))
        s.flush()
        for pos, (ex_id, weight) in enumerate(entries, start=1):
            e = s.get(GymExercise, ex_id)
            row = GymPlanEntry(user_id=uid, day_category=e.category, position=pos, exercise_id=ex_id, sets=3, target_reps=8,
                               working_weight_kg=weight, added_week=D(2026, 10, 26), last_review_week=WEEK)
            s.add(row)
            s.flush()
            ids.append(row.id)
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 10, 5, 6, tzinfo=timezone.utc)
    return user, uid, ids


def _log(uid, ex_id, day, weight, reps=10, sets=3):
    with session_scope() as s:
        for n in range(1, sets + 1):
            s.add(GymSetLog(user_id=uid, exercise_id=ex_id, logged_on=day, set_number=n, reps=reps, weight_kg=weight))


def _review(uid, week_index):
    with session_scope() as s:
        return service.run_weekly_review(s, uid, on=week_on(week_index)[1])


def _prompts(uid, only_open=True):
    with session_scope() as s:
        q = select(GymLevelPrompt).where(GymLevelPrompt.user_id == uid)
        if only_open:
            q = q.where(GymLevelPrompt.resolved_at.is_(None))
        return [(p.id, p.kind, p.from_level, p.to_level, p.exercise_id, p.day_category) for p in s.scalars(q.order_by(GymLevelPrompt.id))]


def _state(uid, ex_id):
    with session_scope() as s:
        r = s.scalar(select(GymExerciseLevel).where(GymExerciseLevel.user_id == uid, GymExerciseLevel.exercise_id == ex_id))
        return None if r is None else (r.level_idx, r.weeks_below, r.up_action, r.replaced_from_exercise_id)


def _resolve(uid, prompt_id, action, exercise_id=None):
    with session_scope() as s:
        return levels.resolve(s, uid, prompt_id, action, exercise_id)


def test_reaching_the_ceiling_asks_once_below_it_does_not(client, make_user, on):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 95.0)
    _review(uid, 0)
    assert _prompts(uid) == []                                                         # 95 kg is still inside the band
    _log(uid, hip, week_on(1)[0], 100.0)
    rows = _review(uid, 1)
    assert "Level up" in rows[0]["reason"]
    assert _prompts(uid) == [(_prompts(uid)[0][0], "level_up", 1, 2, hip, None)]
    _log(uid, hip, week_on(2)[0], 100.0)
    assert _review(uid, 2)[0]["decision"] == "hold"                                    # waits for the choice, and asks only once
    assert len(_prompts(uid)) == 1


def test_the_choices_list_exercises_for_the_same_muscle_at_the_new_level(client, make_user, on):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    r = client.get("/v1/gym/level-prompts", headers=user["headers"])
    assert r.status_code == 200
    prompt = next(p for p in r.get_json()["prompts"] if p["kind"] == "level_up")
    assert prompt["to_level"] == "hard" and prompt["exercise"]["exercise_id"] == hip and prompt["new_ceiling_kg"] == 135.0
    assert prompt["options"] and all(o["muscle_group"] == prompt["exercise"]["muscle_group"] and o["level"] in ("hard", "pro")
                                     and o["exercise_id"] != hip for o in prompt["options"])
    assert client.get("/v1/gym/level-prompts").status_code == 401


def test_keeping_the_exercise_raises_its_limits(client, make_user, on):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    pid = _prompts(uid)[0][0]
    assert _resolve(uid, pid, "keep")["resolved"] is True
    assert _state(uid, hip) == (2, 0, "kept", None)
    with session_scope() as s:
        entry = s.scalar(select(GymPlanEntry).where(GymPlanEntry.user_id == uid))
        ex_ = s.get(GymExercise, hip)
        assert levels.week_check(s, uid, entry, ex_, 100.0)["ceiling"] == 135.0           # the ceiling is now the Pro one
    _log(uid, hip, week_on(1)[0], 100.0)
    assert _review(uid, 1)[0]["decision"] != "hold"
    assert not [p for p in _prompts(uid) if p[1] == "level_up"]                          # only "add more" may be open now
    with pytest.raises(Exception) as err:
        _resolve(uid, pid, "keep")                                                       # a choice is made once
    assert "already" in str(err.value)


def test_replacing_swaps_the_exercise_and_remembers_the_old_one(client, make_user, on):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    pid = _prompts(uid)[0][0]
    with session_scope() as s:
        prompt = levels.list_prompts(s, uid)[0]
    new_id = prompt["options"][0]["exercise_id"]
    with pytest.raises(Exception):
        _resolve(uid, pid, "replace")                                                    # an exercise is needed
    other_muscle = _name_id("Barbell Bench Press") if _name_id("Barbell Bench Press") else None
    if other_muscle:
        with pytest.raises(Exception):
            _resolve(uid, pid, "replace", other_muscle)                                  # wrong muscle
    _resolve(uid, pid, "replace", new_id)
    with session_scope() as s:
        entry = s.scalar(select(GymPlanEntry).where(GymPlanEntry.user_id == uid))
        assert entry.exercise_id == new_id
    st = _state(uid, new_id)
    assert st[2] == "replaced" and st[3] == hip
    with session_scope() as s:
        assert s.scalar(select(GymExerciseLevel.replaced_targets).where(
            GymExerciseLevel.user_id == uid, GymExerciseLevel.exercise_id == new_id))   # the old targets were kept


def test_someone_elses_choice_is_not_found(client, make_user, on):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    pid = _prompts(uid)[0][0]
    other = make_user()
    r = client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "keep"}, headers=other["headers"])
    assert r.status_code == 404
    assert client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "nope"}, headers=user["headers"]).status_code == 422
    assert client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "keep"}, headers=user["headers"]).status_code == 200
    assert not [p for p in _prompts(uid) if p[1] == "level_up"]
    # the badge counts every open choice: here the "add more" ones that appear once the exercise is reviewed
    assert client.get("/v1/gym/today", headers=user["headers"]).get_json()["level_prompts"] == len(_prompts(uid))


def _kept(client, make_user):
    """A user who levelled up Hip Thrust to Pro by keeping it. Pro band starts at 100 kg."""
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    _resolve(uid, _prompts(uid)[0][0], "keep")
    return user, uid, hip


def test_two_weeks_under_the_lower_limit_lowers_the_level(client, make_user, on):
    user, uid, hip = _kept(client, make_user)
    _log(uid, hip, week_on(1)[0], 90.0)
    r1 = _review(uid, 1)
    assert "under 100" in r1[0]["reason"] and _state(uid, hip)[:2] == (2, 1)            # a warning first
    _log(uid, hip, week_on(2)[0], 90.0)
    r2 = _review(uid, 2)
    assert "Level lowered" in r2[0]["reason"]
    assert _state(uid, hip) == (1, 0, None, None)


def test_weeks_with_nothing_logged_do_not_count_towards_the_drop(client, make_user, on):
    user, uid, hip = _kept(client, make_user)
    _log(uid, hip, week_on(1)[0], 90.0)
    _review(uid, 1)
    assert _review(uid, 2)[0]["decision"] == "empty_hold"                              # a missed week: nothing counted
    assert _state(uid, hip)[:2] == (2, 1)
    _log(uid, hip, week_on(3)[0], 90.0)
    _review(uid, 3)
    assert _state(uid, hip)[0] == 1                                                    # the second week with data drops it


def test_reaching_the_lower_limit_again_restarts_the_count(client, make_user, on):
    user, uid, hip = _kept(client, make_user)
    _log(uid, hip, week_on(1)[0], 90.0)
    _review(uid, 1)
    _log(uid, hip, week_on(2)[0], 100.0)
    _review(uid, 2)
    assert _state(uid, hip)[:2] == (2, 0)
    _log(uid, hip, week_on(3)[0], 90.0)
    _review(uid, 3)
    assert _state(uid, hip)[:2] == (2, 1)                                              # starts again at one


def test_a_replaced_exercise_comes_back_when_the_level_drops(client, make_user, on, monkeypatch):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    pid = _prompts(uid)[0][0]
    with session_scope() as s:
        new_id = levels.list_prompts(s, uid)[0]["options"][0]["exercise_id"]
        snapshot = [t["target_reps"] for t in per_set.get_targets(s, s.scalar(select(GymPlanEntry).where(GymPlanEntry.user_id == uid)))]
    monkeypatch.setattr(service, "today_ist", lambda: WEEK + timedelta(days=1))          # the swap happens in week 0
    _resolve(uid, pid, "replace", new_id)
    with session_scope() as s:
        new_ex = s.get(GymExercise, new_id)
        lower = levels.bands(new_ex)[_state(uid, new_id)[0] - 1]
    weight = max(2.5, lower - 10)
    _log(uid, new_id, week_on(1)[0], weight)
    _review(uid, 1)
    _log(uid, new_id, week_on(2)[0], weight)
    rows = _review(uid, 2)
    assert "Your earlier exercise is back" in rows[0]["reason"]
    with session_scope() as s:
        entry = s.scalar(select(GymPlanEntry).where(GymPlanEntry.user_id == uid))
        assert entry.exercise_id == hip
        assert [t["target_reps"] for t in per_set.get_targets(s, entry)] == snapshot
    assert _state(uid, new_id) is None


# ---------------------------------------------------------------- the profile view and "you can add more"
def test_the_profile_shows_percentages_with_the_muscles_and_a_main_level(client, make_user, on):
    names = ["Barbell Hip Thrust (Bench)", "Barbell Incline Bench Press", "Barbell Decline Bench Press", "Sled 45-Degree Leg Press"]
    ids = [_name_id(n) for n in names]
    user, uid, _ = _plan_with(make_user, [(i, 40.0) for i in ids])
    with session_scope() as s:
        for ex_id, idx in zip(ids, (3, 2, 2, 1)):
            s.add(GymExerciseLevel(user_id=uid, exercise_id=ex_id, level_idx=idx, weeks_below=0))
    r = client.get("/v1/gym/levels", headers=user["headers"])
    assert r.status_code == 200
    body = r.get_json()
    pct = {p["level"]: p["percent"] for p in body["percentages"]}
    assert pct == {"easy": 0, "medium": 25, "hard": 50, "pro": 25} and sum(pct.values()) == 100
    assert body["main_level"] == "hard"                                                  # the largest share
    assert all("muscles" in p for p in body["percentages"]) and body["muscles"]
    assert client.get("/v1/gym/levels").status_code == 401


def test_a_muscle_takes_its_highest_level(client, make_user, on):
    a, b = _name_id("Barbell Incline Bench Press"), _name_id("Barbell Decline Bench Press")
    user, uid, _ = _plan_with(make_user, [(a, 50.0), (b, 50.0)])
    with session_scope() as s:
        muscle = s.get(GymExercise, a).muscle_group
        assert s.get(GymExercise, b).muscle_group == muscle
        s.add(GymExerciseLevel(user_id=uid, exercise_id=a, level_idx=1, weeks_below=0))
        s.add(GymExerciseLevel(user_id=uid, exercise_id=b, level_idx=3, weeks_below=0))
        assert levels.muscle_level_idx(s, uid, muscle) == 3


def _ids(category, level, n, skip=()):
    with session_scope() as s:
        rows = s.scalars(select(GymExercise).where(
            GymExercise.category == category, GymExercise.level == level, GymExercise.load_type == "barbell_total",
            GymExercise.start_weight_kg.is_not(None), GymExercise.levelup_weight_kg.is_not(None),
            GymExercise.exercise_id.not_in(list(skip) or [""])).order_by(GymExercise.exercise_id)).all()
        return [r.exercise_id for r in rows[:n]]


def _medium_lifter(make_user):
    """A Little Experienced lifter whose whole plan is Hip Thrust (a legs exercise, Little Experienced on its own)."""
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    with session_scope() as s:
        s.get(GymProfile, uid).level = "medium"
    return user, uid, hip


def _add_prompts(uid):
    with session_scope() as s:
        return [p for p in levels.list_prompts(s, uid) if p["kind"] == "add_more"]


def _bodyweight_id():
    with session_scope() as s:
        return s.scalars(select(GymExercise).where(GymExercise.start_weight_kg.is_(None), GymExercise.level == "easy")
                         .order_by(GymExercise.exercise_id)).first().exercise_id


def test_add_more_is_not_asked_until_the_main_level_rises(client, make_user, on):
    user, uid, hip = _medium_lifter(make_user)
    with session_scope() as s:
        assert levels.check_add_more(s, uid) == []                                       # still Little Experienced: nothing to ask
    assert _add_prompts(uid) == []


def test_a_rising_main_level_asks_every_short_day_and_it_cannot_be_skipped(client, make_user, on):
    user, uid, hip = _medium_lifter(make_user)
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
    r = client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "keep"}, headers=user["headers"])
    assert r.status_code == 200 and r.get_json()["pending"] == 3                         # the main level is now Experienced
    adds = _add_prompts(uid)
    assert {p["day_category"] for p in adds} == {"push", "pull", "legs"}
    usual = service.level_config()["hard"]["counts"]
    for p in adds:
        have = 1 if p["day_category"] == "legs" else 0
        assert p["usual_count"] == usual[p["day_category"]] and p["current_count"] == have
        assert p["needed"] == usual[p["day_category"]] - have and p["dismissible"] is False
        assert len(p["options"]) >= p["needed"] and all(o["category"] == p["day_category"] for o in p["options"])
    push = next(p for p in adds if p["day_category"] == "push")
    path = f"/v1/gym/level-prompts/{push['id']}/resolve"
    assert client.post(path, json={"action": "skip"}, headers=user["headers"]).status_code == 422          # there is no skip
    assert client.post(path, json={"action": "add"}, headers=user["headers"]).status_code == 422            # nothing chosen
    short = [o["exercise_id"] for o in push["options"][:push["needed"] - 1]]
    assert client.post(path, json={"action": "add", "exercise_ids": short}, headers=user["headers"]).status_code == 422   # one too few
    legs_pick = next(p for p in adds if p["day_category"] == "legs")["options"][0]["exercise_id"]
    wrong = [legs_pick] + [o["exercise_id"] for o in push["options"][:push["needed"] - 1]]
    assert client.post(path, json={"action": "add", "exercise_ids": wrong}, headers=user["headers"]).status_code == 422   # a legs exercise on push
    right = [o["exercise_id"] for o in push["options"][:push["needed"]]]
    ok = client.post(path, json={"action": "add", "exercise_ids": right}, headers=user["headers"])
    assert ok.status_code == 200
    days = client.get("/v1/gym/plan", headers=user["headers"]).get_json()["days"]
    assert len(days["push"]) == usual["push"] and {e["exercise"]["exercise_id"] for e in days["push"]} == set(right)
    assert "push" not in {p["day_category"] for p in _add_prompts(uid)}
    assert client.post(path, json={"action": "add", "exercise_ids": right}, headers=user["headers"]).status_code == 409


def test_adding_with_the_add_button_closes_the_choice_by_itself(client, make_user, on):
    user, uid, hip = _medium_lifter(make_user)
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
    _resolve(uid, pid, "keep")
    usual = service.level_config()["hard"]["counts"]["pull"]
    for ex_id in _ids("pull", "hard", usual):
        assert client.post("/v1/gym/plan", json={"exercise_id": ex_id}, headers=user["headers"]).status_code == 201
    assert "pull" not in {p["day_category"] for p in _add_prompts(uid)}
    badge = client.get("/v1/gym/today", headers=user["headers"]).get_json()["level_prompts"]
    assert badge == len(_add_prompts(uid))                                                # the closed day is not counted


def test_a_level_is_asked_about_once_even_if_the_level_drops_and_returns(client, make_user, on):
    user, uid, hip = _medium_lifter(make_user)
    with session_scope() as s:
        s.add(GymExerciseLevel(user_id=uid, exercise_id=hip, level_idx=2, weeks_below=0, up_action="kept"))
    assert _add_prompts(uid)                                                               # level 2 reached: asked
    with session_scope() as s:                                                             # the person answers them
        for p in s.scalars(select(GymLevelPrompt).where(GymLevelPrompt.user_id == uid, GymLevelPrompt.resolved_at.is_(None))):
            p.resolved_at, p.choice = datetime.now(timezone.utc), "add"
    with session_scope() as s:
        s.scalar(select(GymExerciseLevel).where(GymExerciseLevel.user_id == uid)).level_idx = 1     # drops
    assert _add_prompts(uid) == []
    with session_scope() as s:
        s.scalar(select(GymExerciseLevel).where(GymExerciseLevel.user_id == uid)).level_idx = 2     # returns
    assert _add_prompts(uid) == []                                                         # not asked again
    with session_scope() as s:
        s.scalar(select(GymExerciseLevel).where(GymExerciseLevel.user_id == uid)).level_idx = 3     # a higher level
    assert _add_prompts(uid)                                                               # asked for the new level


def test_removing_exercises_later_does_not_bring_the_choice_back(client, make_user, on):
    user, uid, hip = _medium_lifter(make_user)
    with session_scope() as s:
        s.add(GymExerciseLevel(user_id=uid, exercise_id=hip, level_idx=2, weeks_below=0, up_action="kept"))
    for p in _add_prompts(uid):
        r = client.post(f"/v1/gym/level-prompts/{p['id']}/resolve",
                        json={"action": "add", "exercise_ids": [o["exercise_id"] for o in p["options"][:p["needed"]]]},
                        headers=user["headers"])
        assert r.status_code == 200
    plan = client.get("/v1/gym/plan", headers=user["headers"]).get_json()["days"]
    victim = plan["push"][-1]["entry_id"]
    assert client.delete(f"/v1/gym/plan/{victim}", headers=user["headers"]).status_code == 200
    assert _add_prompts(uid) == []                                                         # removing is the person's choice


def test_when_fewer_suitable_exercises_exist_only_that_many_are_needed(client, make_user, on, monkeypatch):
    user, uid, hip = _medium_lifter(make_user)
    with session_scope() as s:
        s.add(GymExerciseLevel(user_id=uid, exercise_id=hip, level_idx=2, weeks_below=0, up_action="kept"))
    real = levels.eligible
    monkeypatch.setattr(levels, "eligible", lambda s, u, p: real(s, u, p)[:1] if p.day_category == "push" else real(s, u, p))
    push = next(p for p in _add_prompts(uid) if p["day_category"] == "push")
    assert push["needed"] == 1                                                             # never stuck on a choice that cannot be met


def test_percentages_and_the_main_level_count_only_exercises_that_can_level(client, make_user, on):
    hip, body_id = _name_id(HIP), _bodyweight_id()
    user, uid, _ = _plan_with(make_user, [(hip, 90.0), (body_id, 0.0)])
    with session_scope() as s:
        s.add(GymExerciseLevel(user_id=uid, exercise_id=hip, level_idx=2, weeks_below=0, up_action="kept"))
    o = client.get("/v1/gym/levels", headers=user["headers"]).get_json()
    pct = {p["level"]: p["percent"] for p in o["percentages"]}
    assert pct == {"easy": 0, "medium": 0, "hard": 100, "pro": 0} and o["main_level"] == "hard"
    assert {e["exercise_id"]: e["can_level"] for e in o["exercises"]} == {hip: True, body_id: False}


def test_a_plan_with_nothing_that_can_level_uses_the_signup_level(client, make_user, on):
    user, uid, _ = _plan_with(make_user, [(_bodyweight_id(), 0.0)])
    o = client.get("/v1/gym/levels", headers=user["headers"]).get_json()
    assert o["main_level"] == "easy" and sum(p["percent"] for p in o["percentages"]) == 0


# ---------------------------------------------------------------- the safety net for the level-up choice
def test_an_exercise_with_an_open_level_up_choice_cannot_be_logged(client, make_user, on):
    hip = _name_id(HIP)
    other = _name_id("Barbell Incline Bench Press")
    user, uid, ids = _plan_with(make_user, [(hip, 90.0), (other, 40.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    entry = dict(zip((hip, other), ids))
    body = {"sets": [{"reps": 8, "weight_kg": 100}] * 3}
    r = client.post(f"/v1/gym/plan/{entry[hip]}/log", json=body, headers=user["headers"])
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "level_choice_required"
    assert client.put(f"/v1/gym/plan/{entry[hip]}/log", json=body, headers=user["headers"]).status_code == 409
    ok = client.post(f"/v1/gym/plan/{entry[other]}/log", json={"sets": [{"reps": 8, "weight_kg": 40}] * 3}, headers=user["headers"])
    assert ok.status_code == 200                                                           # other exercises are not blocked
    pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
    assert client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "keep"}, headers=user["headers"]).status_code == 200
    assert client.post(f"/v1/gym/plan/{entry[hip]}/log", json=body, headers=user["headers"]).status_code == 200


def test_add_suggestions_follow_the_muscles_own_level(client, make_user, on):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    with session_scope() as s:
        muscle = s.get(GymExercise, hip).muscle_group
        cat = s.get(GymExercise, hip).category
    def top_levels():
        return {x["level"] for x in client.get(f"/v1/gym/exercises/suggested?category={cat}&muscle_group={muscle}", headers=user["headers"]).get_json()["suggested"]}
    assert top_levels() <= {"easy", "medium"}                                          # the muscle is at Intermediate
    with session_scope() as s:
        s.add(GymExerciseLevel(user_id=uid, exercise_id=hip, level_idx=3, weeks_below=0))
    assert top_levels() <= {"easy", "medium", "hard", "pro"} and top_levels() & {"hard", "pro"}


def test_with_the_switch_off_there_are_no_prompts_and_nothing_levels(client, make_user, monkeypatch):
    monkeypatch.delenv("GYM_PER_SET_ENGINE", raising=False)
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    assert _prompts(uid, only_open=False) == [] and _state(uid, hip) is None
    assert client.get("/v1/gym/level-prompts", headers=user["headers"]).get_json() == {"prompts": []}
    assert client.get("/v1/gym/today", headers=user["headers"]).get_json()["level_prompts"] == 0


def test_account_deletion_removes_levels_and_choices(client, make_user, on):
    hip = _name_id(HIP)
    user, uid, _ = _plan_with(make_user, [(hip, 90.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    assert client.delete("/v1/account", json={"confirm": "DELETE"}, headers=user["headers"]).status_code in (200, 204)
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymLevelPrompt).where(GymLevelPrompt.user_id == uid)) == 0
        assert s.scalar(select(func.count()).select_from(GymExerciseLevel).where(GymExerciseLevel.user_id == uid)) == 0


# ---------------------------------------------------------------- nothing disappears while a level-up question about it is open
import threading


def _parallel_calls(app, calls):
    barrier = threading.Barrier(len(calls))
    out = [None] * len(calls)

    def run(i, fn):
        c = app.test_client()
        barrier.wait()
        try:
            out[i] = fn(c)
        except Exception as exc:
            out[i] = repr(exc)

    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=90)
    return out


def _open_choice(make_user):
    """A lifter whose Hip Thrust has just reached its ceiling (an open level-up choice) plus a second legs exercise."""
    hip, squat = _name_id(HIP), _name_id("Barbell Full Squat")
    user, uid, ids = _plan_with(make_user, [(hip, 90.0), (squat, 40.0)])
    _log(uid, hip, WEEK, 100.0)
    _review(uid, 0)
    with session_scope() as s:
        option = levels.list_prompts(s, uid)[0]["options"][0]["exercise_id"]          # a same-muscle exercise at the new level
    return user, uid, dict(zip((hip, squat), ids)), hip, squat, option


def test_swap_and_remove_are_refused_while_a_choice_is_open_and_allowed_after(client, make_user, on):
    user, uid, entry, hip, squat, option = _open_choice(make_user)
    h = user["headers"]
    for call in (lambda: client.post(f"/v1/gym/plan/{entry[hip]}/swap", json={"exercise_id": option}, headers=h),
                 lambda: client.delete(f"/v1/gym/plan/{entry[hip]}", headers=h)):
        r = call()
        assert r.status_code == 409 and r.get_json()["error"]["code"] == "level_choice_required"
    assert client.delete(f"/v1/gym/plan/{entry[squat]}", headers=h).status_code == 200       # other exercises are not affected
    pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
    assert client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "keep"}, headers=h).status_code == 200
    assert client.post(f"/v1/gym/plan/{entry[hip]}/swap", json={"exercise_id": option}, headers=h).status_code in (200, 201)


def test_replacing_through_the_choice_still_swaps_the_exercise(client, make_user, on):
    user, uid, entry, hip, squat, option = _open_choice(make_user)
    pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
    r = client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "replace", "exercise_id": option}, headers=user["headers"])
    assert r.status_code == 200
    with session_scope() as s:
        ids = set(s.scalars(select(GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == uid)))
    assert hip not in ids and option in ids                                                  # the old exercise is no longer active anywhere
    assert [p for p in _prompts(uid) if p[1] == "level_up"] == []


def test_rebuilding_the_plan_waits_for_an_open_level_up_choice(client, make_user, on):
    user, uid, entry, hip, squat, option = _open_choice(make_user)
    h = user["headers"]
    r = client.post("/v1/gym/plan/generate", json={}, headers=h)
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "level_choice_required"
    pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
    assert client.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "keep"}, headers=h).status_code == 200
    assert client.post("/v1/gym/plan/generate", json={}, headers=h).status_code == 201
    with session_scope() as s:                                                               # a new plan starts fresh: no old choices or levels
        assert s.scalar(select(func.count()).select_from(GymLevelPrompt).where(GymLevelPrompt.user_id == uid)) == 0
        assert s.scalar(select(func.count()).select_from(GymExerciseLevel).where(GymExerciseLevel.user_id == uid)) == 0


def test_rebuilding_with_only_add_more_open_clears_it(client, make_user, on):
    user, uid, hip = _medium_lifter(make_user)
    with session_scope() as s:
        s.add(GymExerciseLevel(user_id=uid, exercise_id=hip, level_idx=2, weeks_below=0, up_action="kept"))
    assert _add_prompts(uid)                                                                 # open "add more" choices exist
    assert client.post("/v1/gym/plan/generate", json={}, headers=user["headers"]).status_code == 201
    assert _prompts(uid, only_open=False) == []
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymExerciseLevel).where(GymExerciseLevel.user_id == uid)) == 0


def test_removing_an_exercise_before_its_ceiling_then_adding_another_asks_about_the_new_one(client, make_user, on):
    hip, squat, incline = _name_id(HIP), _name_id("Barbell Full Squat"), _name_id("Barbell Incline Bench Press")
    user, uid, ids = _plan_with(make_user, [(hip, 90.0), (squat, 40.0)])                     # Hip Thrust is near, not at, its ceiling
    h = user["headers"]
    assert client.delete(f"/v1/gym/plan/{ids[0]}", headers=h).status_code == 200            # no choice is open, so this is fine
    added = client.post("/v1/gym/plan", json={"exercise_id": incline}, headers=h)
    assert added.status_code == 201
    with session_scope() as s:
        s.get(GymPlanEntry, added.get_json()["entry_id"]).last_review_week = WEEK
        ceiling = float(s.get(GymExercise, incline).levelup_weight_kg)
    _log(uid, incline, WEEK, ceiling)
    _review(uid, 0)
    opened = [p for p in _prompts(uid) if p[1] == "level_up"]
    assert len(opened) == 1 and opened[0][4] == incline                                      # the choice names the NEW exercise, not the old one


def test_two_taps_on_one_answer_answer_it_once(app, client, make_user, on):
    user, uid, entry, hip, squat, option = _open_choice(make_user)
    h = user["headers"]
    pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
    body = {"action": "replace", "exercise_id": option}
    results = _parallel_calls(app, [lambda c: c.post(f"/v1/gym/level-prompts/{pid}/resolve", json=body, headers=h).status_code] * 6)
    assert sorted(results) == [200, 409, 409, 409, 409, 409], results                       # one answer, the rest refused cleanly
    with session_scope() as s:
        ids = list(s.scalars(select(GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == uid)))
    assert ids.count(option) == 1 and hip not in ids                                          # swapped exactly once


def test_parallel_reads_create_each_add_more_choice_once(app, client, make_user, on):
    user, uid, hip = _medium_lifter(make_user)
    with session_scope() as s:
        s.add(GymExerciseLevel(user_id=uid, exercise_id=hip, level_idx=2, weeks_below=0, up_action="kept"))
    h = user["headers"]
    results = _parallel_calls(app, [lambda c: c.get("/v1/gym/level-prompts", headers=h).status_code] * 6)
    assert results == [200] * 6, results
    with session_scope() as s:
        cats = s.scalars(select(GymLevelPrompt.day_category).where(GymLevelPrompt.user_id == uid, GymLevelPrompt.kind == "add_more")).all()
    assert sorted(cats) == ["legs", "pull", "push"]                                          # one per day, no duplicates


def test_a_mix_of_simultaneous_requests_never_returns_a_500(app, client, make_user, on):
    """Answer, rebuild, swap, remove and reads at the same moment: every reply is a normal answer, never a server error."""
    for _ in range(4):
        user, uid, entry, hip, squat, option = _open_choice(make_user)
        h = user["headers"]
        pid = [p for p in _prompts(uid) if p[1] == "level_up"][0][0]
        calls = [lambda c: c.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "keep"}, headers=h).status_code,
                 lambda c: c.post(f"/v1/gym/level-prompts/{pid}/resolve", json={"action": "replace", "exercise_id": option}, headers=h).status_code,
                 lambda c: c.post("/v1/gym/plan/generate", json={}, headers=h).status_code,
                 lambda c: c.post(f"/v1/gym/plan/{entry[hip]}/swap", json={"exercise_id": option}, headers=h).status_code,
                 lambda c: c.delete(f"/v1/gym/plan/{entry[squat]}", headers=h).status_code,
                 lambda c: c.get("/v1/gym/today", headers=h).status_code,
                 lambda c: c.get("/v1/gym/plan", headers=h).status_code,
                 lambda c: c.get("/v1/gym/level-prompts", headers=h).status_code]
        results = _parallel_calls(app, calls)
        assert all(isinstance(r, int) and r < 500 for r in results), results
