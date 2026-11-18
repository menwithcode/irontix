from datetime import date, datetime, timedelta, timezone

import pytest

from app.gym import service
from app.gym.models import GymProfile, GymRecoveryLog, GymSetLog
from app.platform.db import session_scope


def _log_day(user_id, day, ex_id, n=3, reps=8, weight=20.0):
    with session_scope() as s:
        for i in range(1, n + 1):
            s.add(GymSetLog(user_id=user_id, exercise_id=ex_id, logged_on=day, set_number=i, reps=reps, weight_kg=weight))


def _plan_ids(client, user):
    plan = client.get("/v1/gym/plan", headers=user["headers"]).get_json()
    return {c: [e["exercise"]["exercise_id"] for e in plan["days"][c]] for c in plan["days"]}


def _set_onboarded(user_id, when):
    with session_scope() as s:
        s.get(GymProfile, user_id).onboarded_at = when


def test_meta_is_public_and_complete(client):
    r = client.get("/v1/gym/meta", headers={"X-Device-Id": "pytest-meta"})
    body = r.get_json()
    assert r.status_code == 200
    assert [l["level"] for l in body["levels"]] == ["easy", "medium", "hard", "pro"]
    assert set(body["plan_codes"]) == {"ppl_3day", "ppl_6day"} and body["rep_range"] == [7, 13]
    assert len(body["muscle_groups"]["legs"]) == 5


def test_onboarding_builds_the_plan_and_marks_the_profile(client, make_user):
    user = make_user(onboard=False)
    h = user["headers"]
    assert client.get("/v1/gym/profile", headers=h).get_json()["onboarded"] is False
    r = client.post("/v1/gym/onboarding", json={"age": 28, "level": "medium",
                                                 "plan_code": "ppl_6day"}, headers=h)
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body["profile"]["onboarded"] is True and body["profile"]["level"] == "medium"
    assert [len(body["plan"]["days"][c]) for c in ("push", "pull", "legs")] == [5, 5, 5]
    assert client.get("/v1/gym/profile", headers=h).get_json()["age"] == 28


@pytest.mark.parametrize("bad", [
    {"age": 0, "level": "easy", "plan_code": "ppl_3day"},
    {"age": "30", "level": "easy", "plan_code": "ppl_3day"},
    {"age": 30, "level": "legend", "plan_code": "ppl_3day"},
    {"age": 30, "level": "easy", "plan_code": "ppl_9day"},
])
def test_onboarding_validation(client, make_user, bad):
    user = make_user(onboard=False)
    assert client.post("/v1/gym/onboarding", json=bad, headers=user["headers"]).status_code == 422


def test_today_rotates_and_slides_to_the_next_muscle_day(client, make_user):
    user = make_user()
    ids = _plan_ids(client, user)
    monday = date(2026, 11, 2)
    with session_scope() as s:
        first = service.today_view(s, user["user_id"], on=monday)
        assert first["next_category"] == "push" and first["status"] == "lift" and first["category"] == "push"
        assert len(first["exercises"]) == 3
    _log_day(user["user_id"], monday, ids["push"][0])
    with session_scope() as s:
        partial = service.today_view(s, user["user_id"], on=monday)
        assert partial["status"] == "lift" and partial["progress"] == {"done": 1, "total": 3}      # two exercises still to do
    for ex_id in ids["push"][1:]:
        _log_day(user["user_id"], monday, ex_id)
    with session_scope() as s:
        assert service.today_view(s, user["user_id"], on=monday)["status"] == "done"
        tuesday = service.today_view(s, user["user_id"], on=monday + timedelta(days=1))
        assert tuesday["status"] == "rest" and tuesday["next_category"] == "pull"
        wednesday = service.today_view(s, user["user_id"], on=monday + timedelta(days=2))
        assert wednesday["status"] == "lift" and wednesday["category"] == "pull"
    # nothing trained on Wednesday: Friday still owes pull, not legs
    with session_scope() as s:
        friday = service.today_view(s, user["user_id"], on=monday + timedelta(days=4))
        assert friday["category"] == "pull"


def test_today_endpoint_includes_todays_logged_sets(client, make_user):
    user = make_user()
    h = user["headers"]
    first = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    client.post(f"/v1/gym/plan/{first['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": 20}] * 3}, headers=h)
    today = client.get("/v1/gym/today", headers=h).get_json()
    entry = [e for e in today["exercises"] if e["entry_id"] == first["entry_id"]]
    assert today["status"] == "lift" and today["progress"]["done"] == 1 and len(entry[0]["logged_today"]) == 3
    assert today["recovery_available"] is False                                  # you already trained today
    for e in client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][1:]:
        client.post(f"/v1/gym/plan/{e['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": e["working_weight_kg"]}] * 3}, headers=h)
    assert client.get("/v1/gym/today", headers=h).get_json()["status"] == "done"
    hist = client.get("/v1/gym/history", headers=h).get_json()["days"]
    assert hist[0]["kind"] == "lift" and hist[0]["exercises"][0]["sets"][0]["reps"] == 8


def test_recovery_day_rules(client, make_user):
    user = make_user(plan_code="ppl_6day")
    h = user["headers"]
    items = client.get("/v1/gym/recovery", headers=h).get_json()["items"]
    assert len(items) == 44
    ok = client.post("/v1/gym/recovery", json={"exercise_ids": [items[0]["exercise_id"]]}, headers=h)
    assert ok.status_code == 201, ok.get_json()
    assert client.post("/v1/gym/recovery", json={}, headers=h).status_code == 422      # once per week
    assert client.post("/v1/gym/recovery", json={"exercise_ids": ["R9999"]}, headers=h).status_code == 422
    assert client.get("/v1/gym/today", headers=h).get_json()["status"] in ("recovery_done", "rest", "lift")


def test_cannot_log_recovery_after_lifting_today(client, make_user):
    user = make_user(plan_code="ppl_6day")
    h = user["headers"]
    first = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    client.post(f"/v1/gym/plan/{first['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": 10}], "confirmed": True}, headers=h)
    assert client.post("/v1/gym/recovery", json={}, headers=h).status_code == 422


def test_daily_streak_counts_rest_and_recovery_days(client, make_user):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    ids = _plan_ids(client, user)
    monday = date(2026, 11, 2)                                   # Mon..Sat train, Sun is the planned rest day
    _set_onboarded(uid, datetime(2026, 11, 2, 6, tzinfo=timezone.utc))
    _log_day(uid, monday, ids["push"][0])
    _log_day(uid, monday + timedelta(days=1), ids["pull"][0])
    with session_scope() as s:
        s.add(GymRecoveryLog(user_id=uid, logged_on=monday + timedelta(days=2), exercise_ids=""))
    _log_day(uid, monday + timedelta(days=3), ids["push"][0])
    _log_day(uid, monday + timedelta(days=4), ids["pull"][0])
    _log_day(uid, monday + timedelta(days=5), ids["legs"][0])
    with session_scope() as s:
        sunday = monday + timedelta(days=6)
        assert service.streak(s, uid, on=sunday) == {"type": "daily", "unit": "days", "current": 7, "best": 7}
        assert service.streak(s, uid, on=sunday + timedelta(days=2))["current"] == 0     # a missed Tuesday ends it


def test_weekly_streak_for_the_three_day_plan(client, make_user):
    user = make_user()
    uid = user["user_id"]
    ids = _plan_ids(client, user)
    _set_onboarded(uid, datetime(2026, 10, 26, 6, tzinfo=timezone.utc))
    for week_start in (date(2026, 10, 26), date(2026, 11, 2)):
        for offset, cat in ((0, "push"), (2, "pull"), (4, "legs")):
            _log_day(uid, week_start + timedelta(days=offset), ids[cat][0])
    with session_scope() as s:
        assert service.streak(s, uid, on=date(2026, 11, 8)) == {"type": "weekly", "unit": "weeks", "current": 2, "best": 2}
        assert service.streak(s, uid, on=date(2026, 11, 9))["current"] == 2             # new week still in progress
        assert service.streak(s, uid, on=date(2026, 11, 16))["current"] == 0            # a whole week skipped


def test_managed_person_flow(client, make_user):
    manager = make_user()
    r = client.post("/v1/relationships", json={"relation_type": "friend", "name": "Riya"}, headers=manager["headers"])
    rel = r.get_json()
    assert client.put(f"/v1/relationships/{rel['id']}/pending-profile",
                      json={"age": 22, "level": "hard", "plan_code": "ppl_6day"}, headers=manager["headers"]).status_code == 200
    opened = client.post("/v1/relationships/open", json={"invite_token": rel["invite_token"]},
                         headers={"X-Device-Id": "managed-phone"})
    assert opened.status_code == 200, opened.get_json()
    person = {"X-Device-Id": "managed-phone", "Authorization": f"Bearer {opened.get_json()['access_token']}"}
    plan = client.get("/v1/gym/plan", headers=person).get_json()
    assert plan["level"] == "hard" and [len(plan["days"][c]) for c in ("push", "pull", "legs")] == [6, 6, 6]
    view = client.get(f"/v1/relationships/{rel['id']}/activity", headers=manager["headers"]).get_json()
    assert view["name"] == "Riya" and view["profile"]["plan_code"] == "ppl_6day" and view["streak"]["type"] == "daily"
    assert client.delete("/v1/account", json={"confirm": "DELETE"}, headers=person).status_code == 403


def test_chat_placeholder(client, make_user):
    user = make_user()
    r = client.post("/v1/chat", json={"message": "what should I train today?"}, headers=user["headers"])
    assert r.status_code == 200 and r.get_json()["reply"] and r.get_json()["actions"] == []
    assert client.post("/v1/chat", json={"message": ""}, headers=user["headers"]).status_code == 422
    assert client.post("/v1/chat", json={"message": "x" * 1001}, headers=user["headers"]).status_code == 422


def test_water_tracking(client, make_user):
    h = make_user()["headers"]
    first = client.get("/v1/gym/water", headers=h).get_json()
    assert first["glasses"] == 0 and first["target"] == 8 and len(first["week"]) == 7
    assert client.put("/v1/gym/water", json={"glasses": 5}, headers=h).get_json()["glasses"] == 5
    assert client.put("/v1/gym/water", json={"glasses": 3}, headers=h).get_json()["glasses"] == 3
    assert client.get("/v1/gym/water", headers=h).get_json()["week"][-1]["glasses"] == 3
    for bad in (-1, 31, "3", None, True):
        assert client.put("/v1/gym/water", json={"glasses": bad}, headers=h).status_code == 422


def test_personal_records_and_new_record_message(client, make_user, advance_day):
    user = make_user()
    h = user["headers"]
    first = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    url = f"/v1/gym/plan/{first['entry_id']}/log"
    one = client.post(url, json={"sets": [{"reps": 8, "weight_kg": 20}], "confirmed": True}, headers=h).get_json()
    assert one["new_record"] is None
    advance_day()
    two = client.post(url, json={"sets": [{"reps": 8, "weight_kg": 30}], "confirmed": True}, headers=h).get_json()
    assert two["new_record"] and two["new_record"]["weight_kg"] == 30
    advance_day()
    lighter = client.post(url, json={"sets": [{"reps": 8, "weight_kg": 10}], "confirmed": True}, headers=h).get_json()
    assert lighter["new_record"] is None
    dash = client.get("/v1/gym/dashboard", headers=h).get_json()
    pr = [p for p in dash["personal_records"] if p["exercise_id"] == first["exercise"]["exercise_id"]][0]
    assert pr["weight_kg"] == 30 and pr["reps"] == 8


def test_dashboard_has_streak_heatmap_records_water_and_days(client, make_user):
    user = make_user()
    h = user["headers"]
    first = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    client.post(f"/v1/gym/plan/{first['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": 20}] * 3}, headers=h)
    d = client.get("/v1/gym/dashboard", headers=h).get_json()
    assert set(d) == {"streak", "days_using_app", "heatmap", "personal_records", "water"}
    assert d["days_using_app"] == 1 and set(d["streak"]) >= {"current", "best", "type", "unit"}
    assert len(d["heatmap"]) == 140 and d["heatmap"][0]["sets"] == 3 and d["heatmap"][0]["date"] == service.today_ist().isoformat()
    assert all(c["future"] for c in d["heatmap"][1:]) and not d["heatmap"][0]["future"]
    assert d["personal_records"] and d["water"]["target"] == 8


def test_days_using_the_app_counts_from_onboarding(client, make_user):
    user = make_user()
    _set_onboarded(user["user_id"], datetime.now(timezone.utc) - timedelta(days=9))
    assert client.get("/v1/gym/dashboard", headers=user["headers"]).get_json()["days_using_app"] == 10


def test_analysis_marks_growth_decline_normal_and_new(client, make_user):
    user = make_user(level="medium")
    uid, h = user["user_id"], user["headers"]
    today = service.today_ist()
    day = lambda n: today - timedelta(days=n)
    push = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"]
    ids = [e["exercise"]["exercise_id"] for e in push]
    for n, w in ((30, 20), (20, 20), (10, 30), (3, 30)):
        _log_day(uid, day(n), ids[0], n=3, reps=8, weight=w)
    for n, w in ((30, 30), (20, 30), (10, 20), (3, 20)):
        _log_day(uid, day(n), ids[1], n=3, reps=8, weight=w)
    for n in (30, 20, 10, 3):
        _log_day(uid, day(n), ids[2], n=3, reps=8, weight=25)
    _log_day(uid, day(2), ids[3], n=3, reps=8, weight=25)
    a = client.get("/v1/gym/analysis", headers=h).get_json()
    by = {i["exercise_id"]: i for i in a["exercises"]}
    assert by[ids[0]]["status"] == "growth" and by[ids[0]]["change_pct"] > 3
    assert by[ids[1]]["status"] == "decline" and by[ids[1]]["change_pct"] < -3
    assert by[ids[2]]["status"] == "normal"
    assert by[ids[3]]["status"] == "new" and by[ids[3]]["last"]["weight_kg"] == 25
    assert len(a["exercises"]) == 15 and a["has_data"] is True
    assert a["overall"]["counts"]["growth"] == 1 and a["overall"]["counts"]["decline"] == 1
    assert a["most_improved"] == by[ids[0]]["name"] and a["needs_attention"] == by[ids[1]]["name"]
    assert a["consistency"]["status"] in ("growth", "decline", "normal", "new")
    assert a["volume"]["recent"] > 0


def test_analysis_with_no_data_is_all_new(client, make_user):
    a = client.get("/v1/gym/analysis", headers=make_user()["headers"]).get_json()
    assert a["has_data"] is False and a["overall"]["status"] == "new" and a["consistency"]["status"] == "new"
    assert all(i["status"] == "new" for i in a["exercises"])


def test_period_comparison_thresholds():
    assert service._period(10, 10)["status"] == "normal"
    assert service._period(12, 10)["status"] == "growth"
    assert service._period(8, 10)["status"] == "decline"
    assert service._period(5, 0)["status"] == "growth" and service._period(0, 0)["status"] == "new"


def test_profile_age_can_be_edited(client, make_user):
    h = make_user(age=30)["headers"]
    assert client.put("/v1/gym/profile", json={"age": 41}, headers=h).get_json()["age"] == 41
    for bad in (0, 121, "40", True):
        assert client.put("/v1/gym/profile", json={"age": bad}, headers=h).status_code == 422
    assert client.get("/v1/gym/profile", headers=h).get_json()["age"] == 41


def test_records_endpoint_lists_every_exercise_best(client, make_user):
    user = make_user(level="medium")
    h = user["headers"]
    push = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"]
    for e, w in zip(push[:4], (20, 25, 30, 35)):
        client.post(f"/v1/gym/plan/{e['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": w}], "confirmed": True}, headers=h)
    r = client.get("/v1/gym/records", headers=h).get_json()["records"]
    assert len(r) == 4 and {x["weight_kg"] for x in r} == {20, 25, 30, 35}
    assert client.get("/v1/gym/records", headers=make_user()["headers"]).get_json()["records"] == []




def test_editing_with_no_log_today_just_logs(client, make_user):
    h = make_user()["headers"]
    e = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    r = client.put(f"/v1/gym/plan/{e['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": 20}]}, headers=h)
    assert r.status_code == 200 and r.get_json()["logged_sets"] == 1
    assert client.put(f"/v1/gym/plan/{e['entry_id']}/log", json={"sets": []}, headers=h).status_code == 422


def test_editing_todays_logged_sets_replaces_them(client, make_user):
    user = make_user()
    h = user["headers"]
    e = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    start = e["working_weight_kg"]
    url = f"/v1/gym/plan/{e['entry_id']}/log"
    first = client.post(url, json={"sets": [{"reps": 7, "weight_kg": start}] * 3}, headers=h).get_json()
    assert first["progression"]["type"] == "logged"
    edited = client.put(url, json={"sets": [{"reps": 8, "weight_kg": start + 5},
                                            {"reps": 8, "weight_kg": start},
                                            {"reps": 8, "weight_kg": start - 5}]}, headers=h)
    assert edited.status_code == 200, edited.get_json()
    day = client.get("/v1/gym/history?days=1", headers=h).get_json()["days"][0]
    assert [(x["reps"], x["weight_kg"]) for x in day["exercises"][0]["sets"]] == [(8, start + 5), (8, start), (8, start - 5)]
    entry = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]
    assert entry["target_reps"] == 7 and entry["working_weight_kg"] == start
    again = client.put(url, json={"sets": [{"reps": 7, "weight_kg": start}] * 3}, headers=h).get_json()
    assert again["progression"]["type"] == "logged"
    assert len(client.get("/v1/gym/history?days=1", headers=h).get_json()["days"][0]["exercises"][0]["sets"]) == 3
    lighter = client.put(url, json={"sets": [{"reps": 8, "weight_kg": start - 5}] * 3}, headers=h).get_json()
    assert lighter["progression"]["type"] == "adapt"
    back = client.put(url, json={"sets": [{"reps": 7, "weight_kg": start}] * 3}, headers=h).get_json()
    assert client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]["working_weight_kg"] == start


def test_recovery_moves_can_be_filtered_by_the_day_s_muscles(client, make_user):
    h = make_user()["headers"]
    push = client.get("/v1/gym/recovery?category=push", headers=h).get_json()["items"]
    legs = client.get("/v1/gym/recovery?category=legs", headers=h).get_json()["items"]
    assert push and legs and {i["target_muscle_group"] for i in push} <= {"chest", "shoulders", "triceps", "full_body"}
    assert {i["target_muscle_group"] for i in legs} <= {"quads", "hamstrings", "glutes", "calves", "abs", "full_body"}
    assert client.get("/v1/gym/recovery?category=arms", headers=h).status_code == 422


def test_a_weekly_recovery_day_can_cover_yesterday_and_saves_the_streak(make_user, monkeypatch):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    ids = _plan_ids_by_service(uid)
    monkeypatch.setattr(service, "today_ist", lambda: date(2026, 11, 11))                 # a Wednesday
    _set_onboarded(uid, datetime(2026, 11, 2, 6, tzinfo=timezone.utc))
    for d, cat in ((2, "push"), (3, "pull"), (4, "legs"), (5, "push"), (6, "pull"), (7, "legs"), (9, "push")):
        _log_day(uid, date(2026, 11, d), ids[cat])                                         # Tuesday 10 Nov was missed
    with session_scope() as s:
        today = service.today_view(s, uid, on=date(2026, 11, 11))
        assert today["recovery_cover"] == {"date": "2026-11-10", "category": "pull"}
        assert service.streak(s, uid, on=date(2026, 11, 11))["current"] == 0
        out = service.log_recovery(s, uid, [service.list_recovery(category="pull")[0]["exercise_id"]], cover="yesterday")
        assert out["date"] == "2026-11-10" and out["covered"] == "yesterday"
    with session_scope() as s:
        assert service.streak(s, uid, on=date(2026, 11, 11))["current"] == 9
        assert service.today_view(s, uid, on=date(2026, 11, 11))["recovery_cover"] is None
        with pytest.raises(Exception, match="one recovery day"):
            service.log_recovery(s, uid, [], cover="yesterday")


def test_cover_yesterday_is_refused_for_rest_days_and_lifted_days(make_user, monkeypatch):
    user = make_user(plan_code="ppl_6day")
    uid = user["user_id"]
    ids = _plan_ids_by_service(uid)
    _set_onboarded(uid, datetime(2026, 11, 2, 6, tzinfo=timezone.utc))
    monkeypatch.setattr(service, "today_ist", lambda: date(2026, 11, 9))                  # yesterday was Sunday, a rest day
    with session_scope() as s:
        assert service.today_view(s, uid, on=date(2026, 11, 9))["recovery_cover"] is None
        with pytest.raises(Exception, match="rest day"):
            service.log_recovery(s, uid, [], cover="yesterday")
    _log_day(uid, date(2026, 11, 9), ids["push"])
    monkeypatch.setattr(service, "today_ist", lambda: date(2026, 11, 10))                 # yesterday was trained
    with session_scope() as s:
        with pytest.raises(Exception, match="already trained"):
            service.log_recovery(s, uid, [], cover="yesterday")
        with pytest.raises(Exception, match="cover must be"):
            service.log_recovery(s, uid, [], cover="last week")


def test_milestone_wording_for_added_weight_exercises(client, make_user):
    user = make_user(onboard=False)
    ex = _pick_added_weight()
    with session_scope() as s:
        row = s.get(service.GymExercise, ex)
        original, row.levelup_weight_kg = row.levelup_weight_kg, 5
    try:
        _milestone_wording_check(client, user, ex)
    finally:
        with session_scope() as s:
            s.get(service.GymExercise, ex).levelup_weight_kg = original


def _milestone_wording_check(client, user, ex):
    with session_scope() as s:
        e = service.GymPlanEntry(user_id=user["user_id"], day_category="push", position=1, exercise_id=ex, working_weight_kg=0)
        s.add(e)
        s.flush()
        eid = e.id
        e.ceiling_reached_at = datetime.now(timezone.utc)
    m = client.get(f"/v1/gym/plan/{eid}/milestone", headers=user["headers"]).get_json()
    assert "add" in m["message"] and "Milestone" not in m["message"] and "mastered" not in m["message"]


def _plan_ids_by_service(uid):
    with session_scope() as s:
        plan = service.get_plan(s, uid)
        return {c: plan["days"][c][0]["exercise"]["exercise_id"] for c in plan["days"]}


def _pick_added_weight():
    from sqlalchemy import select
    from app.gym.models import GymExercise
    with session_scope() as s:
        return s.scalars(select(GymExercise).where(GymExercise.load_type == "bodyweight_added", GymExercise.category == "push", ~GymExercise.name.like("Assisted%")).order_by(GymExercise.exercise_id)).first().exercise_id


def test_heatmap_starts_on_the_sign_up_day_and_slides_after_140_days(client, make_user):
    user = make_user()
    uid = user["user_id"]
    ids = _plan_ids(client, user)
    today = date(2026, 11, 15)
    _set_onboarded(uid, datetime(2026, 11, 10, 6, tzinfo=timezone.utc))               # signed up five days ago
    _log_day(uid, date(2026, 11, 12), ids["push"][0])                                  # first training on the third day
    with session_scope() as s:
        h = service.heatmap(s, uid, on=today)
    assert len(h) == 140 and h[0]["date"] == "2026-11-10" and h[0]["sets"] == 0         # block 1 is the sign-up day
    assert h[2]["date"] == "2026-11-12" and h[2]["sets"] > 0                            # block 3 is the day it was logged
    assert [c["future"] for c in h[:7]] == [False] * 6 + [True]                         # 10th..15th are past, the 16th is still to come
    _set_onboarded(uid, datetime(2025, 1, 1, 6, tzinfo=timezone.utc))                  # an old account: a sliding window ending today
    with session_scope() as s:
        old = service.heatmap(s, uid, on=today)
    assert old[0]["date"] == "2026-06-29" and old[-1]["date"] == "2026-11-15" and not any(c["future"] for c in old)
