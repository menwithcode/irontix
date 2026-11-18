import os

import pytest
from sqlalchemy import func, select

from app.gym import service
from app.gym.loader import load_gym_exercises
from app.gym.models import GymExercise, GymPlanEntry, GymSetLog
from app.platform.db import session_scope

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COUNTS = {"easy": (3, 3, 5), "medium": (5, 5, 5), "hard": (6, 6, 6), "pro": (7, 7, 7)}
LEVELS = ["easy", "medium", "hard", "pro"]


@pytest.fixture(scope="module", autouse=True)
def _seed(app):
    with session_scope() as s:
        load_gym_exercises(s)


def _add_entry(user_id, ex_id, weight="start"):
    from datetime import timedelta
    wk = service._week_start(service.today_ist())
    with session_scope() as s:
        ex = s.get(GymExercise, ex_id)
        e = GymPlanEntry(user_id=user_id, day_category=ex.category, position=1, exercise_id=ex_id,
                         working_weight_kg=ex.start_weight_kg if weight == "start" else weight,
                         added_week=wk - timedelta(days=7), last_review_week=wk)
        s.add(e)
        s.flush()
        return e.id


def _pick(**where):
    with session_scope() as s:
        stmt = select(GymExercise).where(GymExercise.start_weight_kg.is_not(None)).order_by(GymExercise.exercise_id)
        for k, v in where.items():
            stmt = stmt.where(getattr(GymExercise, k) == v)
        return s.scalars(stmt).first().exercise_id


def test_dataset_is_seeded_completely(app):
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymExercise)) == 1275
        assert s.scalar(select(func.count()).select_from(GymExercise).where(GymExercise.is_curated.is_(True))) == 134
        ids = [e for e in s.scalars(select(GymExercise.exercise_id))]
    gif_dir = os.path.join(ROOT, "app", "static", "exercisedb_gifs")
    if not os.path.isdir(gif_dir):
        pytest.skip("the GIF folder is not in this checkout (it is served from the CDN)")
    missing = [i for i in ids if not os.path.exists(os.path.join(gif_dir, f"{i}.gif"))]
    assert not missing, missing[:5]


def test_loader_is_idempotent(app):
    with session_scope() as s:
        assert load_gym_exercises(s) == 1275
        assert s.scalar(select(func.count()).select_from(GymExercise)) == 1275


def test_assisted_movements_have_blank_weights(app):
    with session_scope() as s:
        ex = s.get(GymExercise, "0017")
        assert ex.name.lower().startswith("assisted") and ex.is_assisted
        assert ex.start_weight_kg is None and ex.levelup_weight_kg is None
        assert ex.gif_url == "/static/exercisedb_gifs/0017.gif"


def test_endpoints_require_auth(client):
    assert client.get("/v1/gym/plan", headers={"X-Device-Id": "pytest-gym-anon"}).status_code == 401


@pytest.mark.parametrize("level", LEVELS)
def test_default_plan_uses_curated_staples_and_level_volume(client, make_user, level):
    user = make_user()
    r = client.post("/v1/gym/plan/generate", json={"level": level}, headers=user["headers"])
    assert r.status_code == 201, r.get_json()
    plan = r.get_json()
    visible = LEVELS[:LEVELS.index(level) + 1]
    for cat, n in zip(("push", "pull", "legs"), COUNTS[level]):
        day = plan["days"][cat]
        assert len(day) == n
        muscles = {e["exercise"]["muscle_group"] for e in day}
        expected = {"push": {"chest", "shoulders", "triceps"}, "pull": {"back", "biceps", "forearms"},
                    "legs": {"quads", "hamstrings", "glutes", "calves", "abs"}}[cat]
        if level == "easy" and cat == "pull":
            expected = {"back", "biceps"}
        assert muscles == expected if n >= len(expected) else muscles <= expected
        for e in day:
            ex = e["exercise"]
            assert ex["is_curated"] is True and ex["level"] in visible
            assert ex["gif_url"].endswith(f"/{ex['exercise_id']}.gif")
            assert e["working_weight_kg"] == ex["start_weight_kg"]
            assert e["sets"] == 3 and e["target_reps"] == 7
    ids = [e["exercise"]["exercise_id"] for d in plan["days"].values() for e in d]
    assert len(ids) == len(set(ids))


def test_plan_schedule_follows_plan_code(client, make_user):
    user = make_user()
    r = client.post("/v1/gym/plan/generate", json={"level": "easy", "plan_code": "ppl_6day"}, headers=user["headers"])
    sched = r.get_json()["schedule"]
    assert [d["category"] for d in sched] == ["push", "pull", "legs", "push", "pull", "legs", "rest"]
    assert client.get("/v1/gym/plan", headers=user["headers"]).get_json()["plan_code"] == "ppl_6day"


def test_invalid_level_is_rejected(client, make_user):
    user = make_user()
    assert client.post("/v1/gym/plan/generate", json={"level": "god"}, headers=user["headers"]).status_code == 422
    assert client.put("/v1/gym/profile", json={"plan_code": "ppl_9day"}, headers=user["headers"]).status_code == 422


def test_search_covers_the_full_library(client, make_user):
    user = make_user()
    h = user["headers"]
    everything = client.get("/v1/gym/exercises?limit=100", headers=h).get_json()
    assert everything["total"] == 1275 and len(everything["items"]) == 100
    assert everything["items"][0]["is_curated"] is True
    non_curated = client.get("/v1/gym/exercises?curated=false&limit=1", headers=h).get_json()
    assert non_curated["total"] == 1141
    chest = client.get("/v1/gym/exercises?muscle_group=chest&q=press", headers=h).get_json()
    assert chest["total"] > 0 and all(i["muscle_group"] == "chest" for i in chest["items"])
    assert client.get("/v1/gym/exercises?q=%25", headers=h).get_json()["total"] == 0
    assert client.get("/v1/gym/exercises?level=nope", headers=h).status_code == 422
    assert client.get("/v1/gym/exercises?curated=maybe", headers=h).status_code == 422


def test_swap_to_same_muscle_group_from_full_library(client, make_user):
    user = make_user()
    h = user["headers"]
    plan = client.post("/v1/gym/plan/generate", json={"level": "easy"}, headers=h).get_json()
    entry = plan["days"]["push"][0]
    muscle = entry["exercise"]["muscle_group"]
    alts = client.get(f"/v1/gym/plan/{entry['entry_id']}/alternatives?curated=false&limit=5", headers=h).get_json()
    assert alts["items"] and all(i["muscle_group"] == muscle and not i["is_curated"] for i in alts["items"])
    new = alts["items"][0]
    r = client.post(f"/v1/gym/plan/{entry['entry_id']}/swap", json={"exercise_id": new["exercise_id"]}, headers=h)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["exercise"]["exercise_id"] == new["exercise_id"]
    assert r.get_json()["working_weight_kg"] == new["start_weight_kg"] and r.get_json()["target_reps"] == 7
    ids = [e["exercise"]["exercise_id"] for e in client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"]]
    assert new["exercise_id"] in ids and entry["exercise"]["exercise_id"] not in ids


def test_swap_rules(client, make_user):
    user, other = make_user(), make_user()
    h = user["headers"]
    plan = client.post("/v1/gym/plan/generate", json={"level": "easy"}, headers=h).get_json()
    push, pull = plan["days"]["push"], plan["days"]["pull"]
    wrong = client.post(f"/v1/gym/plan/{push[0]['entry_id']}/swap",
                        json={"exercise_id": pull[0]["exercise"]["exercise_id"]}, headers=h)
    assert wrong.status_code == 422
    same_group = [e for e in push if e["exercise"]["muscle_group"] == push[0]["exercise"]["muscle_group"]]
    if len(same_group) > 1:
        dup = client.post(f"/v1/gym/plan/{same_group[0]['entry_id']}/swap",
                          json={"exercise_id": same_group[1]["exercise"]["exercise_id"]}, headers=h)
        assert dup.status_code == 409
    assert client.post(f"/v1/gym/plan/{push[0]['entry_id']}/swap", json={"exercise_id": "9999"}, headers=h).status_code == 404
    assert client.post(f"/v1/gym/plan/{push[0]['entry_id']}/swap", json={}, headers=h).status_code == 422
    assert client.post(f"/v1/gym/plan/{push[0]['entry_id']}/swap",
                       json={"exercise_id": "0576"}, headers=other["headers"]).status_code == 404








def test_lifting_at_the_ceiling_triggers_the_milestone_directly(client, make_user):
    user = make_user(onboard=False)
    ex_id = _pick(load_type="dumbbell_each", level="easy", is_curated=True)
    with session_scope() as s:
        ceiling = s.get(GymExercise, ex_id).levelup_weight_kg
    if ceiling is None:
        pytest.skip("no ceiling for the chosen exercise")
    entry = _add_entry(user["user_id"], ex_id, weight=float(ceiling) - 2.5)          # near your usual weight, at the ceiling
    r = client.post(f"/v1/gym/plan/{entry}/log",
                    json={"sets": [{"reps": 8, "weight_kg": float(ceiling)}] * 3}, headers=user["headers"]).get_json()
    assert r["milestone"] and r["milestone"]["type"] == "ceiling"




def test_set_validation(client, make_user):
    user = make_user(onboard=False)
    h = user["headers"]
    entry = _add_entry(user["user_id"], _pick(load_type="stack", is_curated=True))
    for bad in ([], "x", [{"reps": 0, "weight_kg": 5}], [{"reps": True}], [{"reps": 8, "weight_kg": -1}],
                [{"reps": 8, "weight_kg": 5000}], [{"reps": 8}] * 21):
        assert client.post(f"/v1/gym/plan/{entry}/log", json={"sets": bad}, headers=h).status_code == 422


def test_deleting_the_account_removes_gym_data(client, make_user):
    from app.auth import service as auth_service
    from app.platform.config import load_config
    user = make_user()
    client.post("/v1/gym/plan/generate", json={"level": "easy"}, headers=user["headers"])
    with session_scope() as s:
        auth_service.delete_account(s, load_config(), user["user_id"], confirm="DELETE")
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GymPlanEntry).where(GymPlanEntry.user_id == user["user_id"])) == 0






def test_extra_sets_are_accepted_and_lighter_weight_is_followed(client, make_user):
    user = make_user(onboard=False)
    h = user["headers"]
    ex_id = _pick(load_type="stack", level="easy", is_curated=True)
    with session_scope() as s:
        start = float(s.get(GymExercise, ex_id).start_weight_kg)
    entry = _add_entry(user["user_id"], ex_id)
    five = client.post(f"/v1/gym/plan/{entry}/log", json={"sets": [{"reps": 13, "weight_kg": start}] * 5}, headers=h)
    assert five.status_code == 200 and five.get_json()["logged_sets"] == 5
    assert five.get_json()["progression"]["type"] == "logged"            # progression waits for the weekly check
    lighter = client.post(f"/v1/gym/plan/{entry}/log",
                          json={"sets": [{"reps": 10, "weight_kg": start - 2.5}] * 3}, headers=h).get_json()
    assert lighter["progression"]["type"] == "adapt" and lighter["progression"]["next_weight_kg"] == start - 2.5


def test_hard_ceiling_milestone_pauses_until_swap_or_continue(client, make_user, advance_day):
    user = make_user(onboard=False)
    h = user["headers"]
    ex_id = _pick(load_type="barbell_total", level="medium", is_curated=True)
    with session_scope() as s:
        ex = s.get(GymExercise, ex_id)
        assert ex.levelup_weight_kg is not None, "test needs an exercise with a ceiling"
        ceiling = float(ex.levelup_weight_kg)
    entry = _add_entry(user["user_id"], ex_id, weight=ceiling)
    top = client.post(f"/v1/gym/plan/{entry}/log",
                      json={"sets": [{"reps": 8, "weight_kg": ceiling}] * 3}, headers=h).get_json()
    m = top["milestone"]
    assert m and m["type"] == "ceiling" and "mastered" in m["message"]
    assert m["options"] == ["swap", "level_up", "continue"] and m["next_level"] == "medium"
    assert m["suggestions"] and all(s["level"] != "easy" for s in m["suggestions"])
    advance_day()                                                                              # a later day: a save the same day is an edit
    paused = client.post(f"/v1/gym/plan/{entry}/log",
                         json={"sets": [{"reps": 13, "weight_kg": ceiling}] * 3}, headers=h).get_json()
    assert paused["progression"]["type"] == "paused" and paused["milestone"]
    assert client.post(f"/v1/gym/plan/{entry}/continue", headers=h).status_code == 200
    advance_day()
    again = client.post(f"/v1/gym/plan/{entry}/log",
                        json={"sets": [{"reps": 7, "weight_kg": ceiling}] * 3}, headers=h).get_json()
    assert again["progression"]["type"] != "paused" and again["milestone"] is None


def test_assisted_exercise_gets_less_assistance_each_good_week_until_bodyweight(client, make_user):
    from datetime import timedelta
    user = make_user(onboard=False)
    uid, h = user["user_id"], user["headers"]
    wk = service._week_start(service.today_ist()) - timedelta(days=14)
    with session_scope() as s:
        e = GymPlanEntry(user_id=uid, day_category="pull", position=1, exercise_id="0017", working_weight_kg=5.0,
                         target_reps=13, added_week=wk - timedelta(days=7), last_review_week=wk)
        s.add(e)
        s.flush()
        eid = e.id
    for i in range(2):
        week = wk + timedelta(days=7 * i)
        with session_scope() as s:
            cur = float(s.get(GymPlanEntry, eid).working_weight_kg)
            for n in range(1, 4):
                s.add(GymSetLog(user_id=uid, exercise_id="0017", logged_on=week, set_number=n, reps=13, weight_kg=cur))
        with session_scope() as s:
            service.run_weekly_review(s, uid, on=week + timedelta(days=7))
        with session_scope() as s:
            row = s.get(GymPlanEntry, eid)
            if i == 0:
                assert float(row.working_weight_kg) == 2.5 and row.target_reps == 7   # 5 kg of help, at most a 20% step: 2.5
                row.target_reps = 13
            else:
                assert float(row.working_weight_kg) == 0.0 and row.ceiling_reached_at is not None   # bodyweight milestone
    ms = client.get(f"/v1/gym/plan/{eid}/milestone", headers=h).get_json()
    assert ms["type"] == "bodyweight"


def test_keep_going_stops_the_milestone_from_repeating(client, make_user, advance_day):
    user = make_user(onboard=False)
    h = user["headers"]
    ex_id = _pick(load_type="barbell_total", level="medium", is_curated=True)
    with session_scope() as s:
        ceiling = float(s.get(GymExercise, ex_id).levelup_weight_kg)
    entry = _add_entry(user["user_id"], ex_id, weight=ceiling)
    log = lambda reps: client.post(f"/v1/gym/plan/{entry}/log", json={"sets": [{"reps": reps, "weight_kg": ceiling}] * 3}, headers=h).get_json()
    assert log(8)["milestone"] is not None
    assert client.post(f"/v1/gym/plan/{entry}/continue", headers=h).status_code == 200
    for reps in (7, 7, 7, 8, 9, 10, 11, 12, 13):
        advance_day()                                                                          # each save is its own day
        again = log(reps)
        assert again["milestone"] is None and again["progression"]["type"] != "paused"


def _in_plan(client, h):
    days = client.get("/v1/gym/plan", headers=h).get_json()["days"]
    return days, {e["exercise"]["exercise_id"] for d in days.values() for e in d}


def test_add_exercise_to_plan_and_remove_it(client, make_user):
    h = make_user()["headers"]
    client.post("/v1/gym/plan/generate", json={"level": "easy"}, headers=h)
    days, ids = _in_plan(client, h)
    new = client.get("/v1/gym/exercises?category=push&not_in_plan=true&limit=5", headers=h).get_json()["items"][0]
    assert new["exercise_id"] not in ids
    r = client.post("/v1/gym/plan", json={"exercise_id": new["exercise_id"]}, headers=h)
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body["day_category"] == "push" and body["position"] == len(days["push"]) + 1
    assert body["sets"] == 3 and body["target_reps"] == 7 and body["working_weight_kg"] == new["start_weight_kg"]
    days2, ids2 = _in_plan(client, h)
    assert new["exercise_id"] in ids2 and len(days2["push"]) == len(days["push"]) + 1
    assert client.post("/v1/gym/plan", json={"exercise_id": new["exercise_id"]}, headers=h).status_code == 409
    assert client.post("/v1/gym/plan", json={"exercise_id": "9999"}, headers=h).status_code == 404
    assert client.post("/v1/gym/plan", json={}, headers=h).status_code == 422
    assert client.post("/v1/gym/plan", json={"exercise_id": new["exercise_id"]}, headers={}).status_code == 401
    # a new entry is judged when the person's current 7-day window closes, from the sets logged since it was added
    with session_scope() as s:
        row = s.get(GymPlanEntry, body["entry_id"])
        wk = service.cycle_start(service.get_profile(s, row.user_id), service.today_ist())
        assert row.last_review_week == wk and row.added_week == wk
    d = client.delete(f"/v1/gym/plan/{body['entry_id']}", headers=h)
    assert d.status_code == 200 and d.get_json()["removed"] is True
    days3, ids3 = _in_plan(client, h)
    assert new["exercise_id"] not in ids3
    assert [e["position"] for e in days3["push"]] == list(range(1, len(days3["push"]) + 1))


def test_add_and_remove_rules(client, make_user):
    user, other = make_user(), make_user()
    h = user["headers"]
    client.post("/v1/gym/plan/generate", json={"level": "easy"}, headers=h)
    days, ids = _in_plan(client, h)
    push = days["push"]
    assert client.delete(f"/v1/gym/plan/{push[0]['entry_id']}", headers=other["headers"]).status_code == 404
    # fill the day up to the cap, then one more is refused
    pool = client.get("/v1/gym/exercises?category=push&not_in_plan=true&limit=100", headers=h).get_json()["items"]
    room = service.MAX_EXERCISES_PER_DAY - len(push)
    for ex in pool[:room]:
        assert client.post("/v1/gym/plan", json={"exercise_id": ex["exercise_id"]}, headers=h).status_code == 201
    assert client.post("/v1/gym/plan", json={"exercise_id": pool[room]["exercise_id"]}, headers=h).status_code == 422
    # the last exercise of a day cannot be removed
    legs = client.get("/v1/gym/plan", headers=h).get_json()["days"]["legs"]
    for e in legs[:-1]:
        assert client.delete(f"/v1/gym/plan/{e['entry_id']}", headers=h).status_code == 200
    assert client.delete(f"/v1/gym/plan/{legs[-1]['entry_id']}", headers=h).status_code == 422


def test_suggested_exercises(client, make_user):
    h = make_user()["headers"]
    client.post("/v1/gym/plan/generate", json={"level": "easy"}, headers=h)
    days, ids = _in_plan(client, h)
    r = client.get("/v1/gym/exercises/suggested?category=push", headers=h)
    assert r.status_code == 200
    got = r.get_json()["suggested"]
    assert 1 <= len(got) <= 5
    assert all(g["exercise_id"] not in ids and g["level"] == "easy" and g["category"] == "push" and g["reason"] for g in got)
    # suggestions never go above the lifter's own level: only higher levels chosen means nothing is suggested
    assert client.get("/v1/gym/exercises/suggested?category=push&levels=pro", headers=h).get_json()["suggested"] == []
    mixed = client.get("/v1/gym/exercises/suggested?category=push&levels=easy,pro", headers=h).get_json()["suggested"]
    assert mixed and all(g["level"] == "easy" for g in mixed)
    assert client.get("/v1/gym/exercises/suggested?category=arms", headers=h).status_code == 422
    # an Elite lifter can be suggested exercises from every level
    h2 = make_user()["headers"]
    client.post("/v1/gym/plan/generate", json={"level": "pro"}, headers=h2)
    pro = client.get("/v1/gym/exercises/suggested?category=pull&levels=pro,easy", headers=h2).get_json()["suggested"]
    assert pro and all(g["level"] in LEVELS for g in pro)
    # a lower cap limits the suggestions to that level and below
    capped = client.get("/v1/gym/exercises/suggested?category=pull&levels=easy,medium", headers=h2).get_json()["suggested"]
    assert capped and all(g["level"] in ("easy", "medium") for g in capped)


def test_swap_suggestions_same_muscle_and_level(client, make_user):
    user, other = make_user(), make_user()
    h = user["headers"]
    plan = client.post("/v1/gym/plan/generate", json={"level": "medium"}, headers=h).get_json()
    entry = plan["days"]["push"][0]
    ex = entry["exercise"]
    r = client.get(f"/v1/gym/plan/{entry['entry_id']}/swap-suggestions", headers=h)
    assert r.status_code == 200
    body = r.get_json()
    _, ids = _in_plan(client, h)
    assert body["keep_current"] is False and 1 <= len(body["suggested"]) <= 5
    assert all(s["muscle_group"] == ex["muscle_group"] and s["level"] == ex["level"] and s["reason"]
               and s["exercise_id"] not in ids for s in body["suggested"])
    assert client.get(f"/v1/gym/plan/{entry['entry_id']}/swap-suggestions", headers=other["headers"]).status_code == 404
    # when every other exercise of that muscle and level is already in the plan, the exercise itself is best
    with session_scope() as s:
        rest = s.scalars(select(GymExercise.exercise_id).where(
            GymExercise.muscle_group == ex["muscle_group"], GymExercise.level == ex["level"],
            GymExercise.exercise_id != ex["exercise_id"])).all()
        have = set(s.scalars(select(GymPlanEntry.exercise_id).where(GymPlanEntry.user_id == user["user_id"])).all())
        for i, ex_id in enumerate(rest):
            if ex_id not in have:
                e = s.get(GymExercise, ex_id)
                s.add(GymPlanEntry(user_id=user["user_id"], day_category=e.category, position=100 + i, exercise_id=ex_id,
                                   working_weight_kg=e.start_weight_kg))
    body2 = client.get(f"/v1/gym/plan/{entry['entry_id']}/swap-suggestions", headers=h).get_json()
    assert body2["keep_current"] is True and body2["suggested"] == []
    assert body2["current"]["exercise_id"] == ex["exercise_id"] and "best for you" in body2["current"]["reason"]


def test_recommended_exercises_come_first_in_suggestions(client, make_user):
    h = make_user()["headers"]
    plan = client.post("/v1/gym/plan/generate", json={"level": "hard"}, headers=h).get_json()
    entry = plan["days"]["push"][0]
    sw = client.get(f"/v1/gym/plan/{entry['entry_id']}/swap-suggestions", headers=h).get_json()["suggested"]
    flags = [x["is_curated"] for x in sw]
    assert flags == sorted(flags, reverse=True), flags              # every recommended one before any other
    assert all(x["reason"].startswith("Recommended") for x in sw if x["is_curated"])
    ad = client.get("/v1/gym/exercises/suggested?category=pull", headers=h).get_json()["suggested"]
    flags = [x["is_curated"] for x in ad]
    assert flags == sorted(flags, reverse=True), flags
    assert all(x["reason"].startswith("Recommended") for x in ad if x["is_curated"])


def test_levels_filter_merges_the_chosen_levels(client, make_user):
    h = make_user()["headers"]
    client.post("/v1/gym/plan/generate", json={"level": "pro"}, headers=h)

    def got(qs):
        r = client.get(f"/v1/gym/exercises?{qs}&limit=100", headers=h).get_json()
        return r["total"], {i["level"] for i in r["items"]}

    n_easy, only_easy = got("levels=easy")
    assert only_easy == {"easy"}
    n_med, only_med = got("levels=medium")
    assert only_med == {"medium"}
    n_both, both = got("levels=easy,medium")
    assert n_both == n_easy + n_med and both == {"easy", "medium"}          # several levels merge
    n_gap, gap = got("levels=easy,pro")
    assert gap == {"easy", "pro"} and "medium" not in gap                    # not a range: exactly the chosen ones
    n_all, _ = got("")
    assert n_all > n_gap
    assert client.get("/v1/gym/exercises?levels=expert", headers=h).status_code == 422
    entry = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    alts = client.get(f"/v1/gym/plan/{entry['entry_id']}/alternatives?levels=easy,medium&limit=100", headers=h).get_json()
    assert {i["level"] for i in alts["items"]} <= {"easy", "medium"}
    sug = client.get("/v1/gym/exercises/suggested?category=push&levels=easy,hard", headers=h).get_json()["suggested"]
    assert sug and {x["level"] for x in sug} <= {"easy", "hard"}
