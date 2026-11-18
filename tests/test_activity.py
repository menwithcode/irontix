import dataclasses
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.activity.models import GpsActivity
from app.gym import service
from app.gym.models import GymProfile
from app.platform.db import session_scope

IST = timezone(timedelta(hours=5, minutes=30))


def _payload(kind="run", seconds=1800, meters=5000, cid=None, ago_minutes=35, route=None):
    # 35 minutes ago is the smallest value that still ends in the past for a 30-minute activity. With the old 90 the activity
    # started on the previous (IST) day whenever the suite ran between 00:00 and 01:30 IST, and "today" checks failed.
    started = datetime.now(timezone.utc) - timedelta(minutes=ago_minutes)
    ended = started + timedelta(seconds=seconds + 20)
    return {
        "client_id": cid or uuid.uuid4().hex, "kind": kind,
        "started_at": started.isoformat(), "ended_at": ended.isoformat(),
        "duration_s": seconds, "moving_s": seconds - 30, "gap_s": 0, "distance_m": meters,
        "route": route if route is not None else [[12.9 + i * 0.0001, 77.6, i * 10] for i in range(50)],
    }


def _save(client, h, **kw):
    return client.post("/v1/activity", json=_payload(**kw), headers=h)


def _add_row(uid, day, meters=3000, seconds=1800):
    t = datetime(day.year, day.month, day.day, 6, 0, tzinfo=IST)
    with session_scope() as s:
        s.add(GpsActivity(user_id=uid, client_id=uuid.uuid4().hex, kind="walk", started_at=t,
                          ended_at=t + timedelta(seconds=seconds), logged_on=day, duration_s=seconds,
                          moving_s=seconds, gap_s=0, distance_m=meters, route=[]))


def test_save_list_detail_delete(client, make_user):
    h = make_user()["headers"]
    r = _save(client, h, kind="cycle", meters=12000)
    assert r.status_code == 201, r.get_json()
    a = r.get_json()
    assert a["kind"] == "cycle" and a["distance_m"] == 12000 and "route" not in a and a["avg_speed_mps"] > 6
    lst = client.get("/v1/activity?days=30", headers=h).get_json()
    assert lst["totals"]["count"] == 1 and lst["totals"]["distance_m"] == 12000 and len(lst["weeks"]) == 1
    assert "route" not in lst["activities"][0]
    d = client.get(f"/v1/activity/{a['id']}", headers=h).get_json()
    assert len(d["route"]) == 50 and d["route"][0][:2] == [12.9, 77.6]
    assert client.delete(f"/v1/activity/{a['id']}", headers=h).status_code == 200
    assert client.get(f"/v1/activity/{a['id']}", headers=h).status_code == 404


def test_saving_twice_with_the_same_client_id_is_safe(client, make_user):
    h = make_user()["headers"]
    first = _save(client, h, cid="abcdef123456")
    again = _save(client, h, cid="abcdef123456")
    assert first.status_code == 201 and again.status_code == 200 and again.get_json()["id"] == first.get_json()["id"]
    assert client.get("/v1/activity", headers=h).get_json()["totals"]["count"] == 1


def test_bad_activities_are_refused(client, make_user):
    h = make_user()["headers"]
    assert _save(client, h, kind="swim").status_code == 422
    assert _save(client, h, seconds=20, meters=10).status_code == 422                     # too short
    assert _save(client, h, seconds=600, meters=10).status_code == 422                    # no distance: must be entered by hand
    assert _save(client, h, seconds=40, meters=500).status_code == 422                    # under a minute
    assert _save(client, h, kind="walk", seconds=600, meters=9000).status_code == 422      # 15 m/s walking
    assert _save(client, h, kind="run", seconds=600, meters=9000).status_code == 422       # 15 m/s running
    assert _save(client, h, route=[[95, 10, 0]]).status_code == 422                        # latitude out of range
    assert _save(client, h, route=[[10, 10]]).status_code == 422                           # not three numbers
    assert _save(client, h, route=[[10, 10, i] for i in range(1501)]).status_code == 422   # too many points
    assert _save(client, h, ago_minutes=60 * 24 * 30).status_code == 422                   # a month old
    bad = _payload(); bad["moving_s"] = bad["duration_s"] + 10
    assert client.post("/v1/activity", json=bad, headers=h).status_code == 422             # times do not add up
    bad = _payload(); bad["client_id"] = "x"
    assert client.post("/v1/activity", json=bad, headers=h).status_code == 422
    assert client.post("/v1/activity", json=[1], headers=h).status_code == 422
    assert client.post("/v1/activity", json=_payload(), headers={}).status_code == 401


def test_a_long_route_is_thinned_and_other_people_get_404(client, make_user):
    a, b = make_user(), make_user()
    r = _save(client, a["headers"], route=[[12.9 + i * 0.00001, 77.6, i] for i in range(1500)], seconds=1700)
    aid = r.get_json()["id"]
    assert len(client.get(f"/v1/activity/{aid}", headers=a["headers"]).get_json()["route"]) == 600
    assert client.get(f"/v1/activity/{aid}", headers=b["headers"]).status_code == 404
    assert client.delete(f"/v1/activity/{aid}", headers=b["headers"]).status_code == 404


def test_the_switch_turns_the_feature_off(app, client, make_user):
    h = make_user()["headers"]
    cfg = app.config["APP_CONFIG"]
    assert client.get("/v1/app/config").get_json()["gps_enabled"] is True
    app.config["APP_CONFIG"] = dataclasses.replace(cfg, gps_enabled=False)
    try:
        assert client.get("/v1/app/config").get_json()["gps_enabled"] is False
        assert _save(client, h).status_code == 404
        assert client.get("/v1/activity", headers=h).status_code == 404
    finally:
        app.config["APP_CONFIG"] = cfg


def test_an_activity_day_keeps_the_daily_streak(client, make_user):
    uid = make_user(plan_code="ppl_6day")["user_id"]
    monday = date(2026, 11, 2)
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 11, 2, 6, tzinfo=timezone.utc)
    for i in range(6):                                          # Mon..Sat: only walks, no lifting; Sun is the planned rest day
        _add_row(uid, monday + timedelta(days=i))
    with session_scope() as s:
        assert service.streak(s, uid, on=monday + timedelta(days=6)) == {"type": "daily", "unit": "days", "current": 7, "best": 7}
        assert service.streak(s, uid, on=monday + timedelta(days=8))["current"] == 0           # a missed Tuesday still ends it


def test_activity_days_count_toward_the_weekly_streak(client, make_user):
    uid = make_user()["user_id"]                                # 3-day plan
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 10, 26, 6, tzinfo=timezone.utc)
    for day in (date(2026, 10, 26), date(2026, 10, 28), date(2026, 10, 30)):
        _add_row(uid, day)
    with session_scope() as s:
        assert service.streak(s, uid, on=date(2026, 11, 1))["current"] == 1


def test_an_activity_yesterday_removes_the_cover_yesterday_prompt(client, make_user):
    uid = make_user(plan_code="ppl_6day")["user_id"]
    on = date(2026, 11, 11)                                     # a Wednesday; Tuesday was a training day
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 11, 2, 6, tzinfo=timezone.utc)
        assert service.today_view(s, uid, on=on)["recovery_cover"] is not None
    _add_row(uid, date(2026, 11, 10))
    with session_scope() as s:
        assert service.today_view(s, uid, on=on)["recovery_cover"] is None


def test_heatmap_and_history_show_activity_without_routes(client, make_user):
    user = make_user()
    h = user["headers"]
    _save(client, h)
    dash = client.get("/v1/gym/dashboard", headers=h).get_json()
    today = next(c for c in dash["heatmap"] if c["date"] == service.today_ist().isoformat())
    assert today["activity"] is True and today["sets"] == 0
    hist = client.get("/v1/gym/history?days=7", headers=h).get_json()["days"]
    assert hist[0]["kind"] == "activity" and hist[0]["activities"][0]["distance_m"] == 5000 and "route" not in hist[0]["activities"][0]


def test_an_activity_never_changes_the_plan_or_the_next_workout(client, make_user):
    h = make_user()["headers"]
    before = client.get("/v1/gym/today", headers=h).get_json()
    _save(client, h)
    after = client.get("/v1/gym/today", headers=h).get_json()
    assert after["status"] == before["status"] and after["next_category"] == before["next_category"]
    assert [e["working_weight_kg"] for e in after["exercises"]] == [e["working_weight_kg"] for e in before["exercises"]]


def test_a_coach_sees_totals_but_never_the_route(client, make_user):
    manager = make_user()
    rel = client.post("/v1/relationships", json={"relation_type": "friend", "name": "Riya"}, headers=manager["headers"]).get_json()
    opened = client.post("/v1/relationships/open", json={"invite_token": rel["invite_token"]}, headers={"X-Device-Id": "managed-gps"})
    person = {"X-Device-Id": "managed-gps", "Authorization": f"Bearer {opened.get_json()['access_token']}"}
    assert _save(client, person).status_code == 201
    view = client.get(f"/v1/relationships/{rel['id']}/activity", headers=manager["headers"]).get_json()
    acts = [a for d in view["recent_activity"]["days"] for a in d["activities"]]
    assert acts and acts[0]["distance_m"] == 5000 and all("route" not in a for a in acts)


def test_deleting_the_account_deletes_the_activities(client, make_user):
    user = make_user()
    _save(client, user["headers"])
    assert client.delete("/v1/account", json={"confirm": "DELETE"}, headers=user["headers"]).status_code in (200, 204)
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(GpsActivity).where(GpsActivity.user_id == user["user_id"])) == 0


def test_admin_sees_counts_only_and_activity_counts_as_active(client, admin, make_user):
    other = make_user()
    before = client.get("/v1/admin/overview", headers=admin["headers"]).get_json()
    get = lambda d, k: next(c for c in d["cards"] if c["key"] == k)["value"]
    _save(client, other["headers"], kind="run")
    r = client.get("/v1/admin/gps?days=7", headers=admin["headers"])
    assert r.status_code == 200
    body = r.get_json()
    assert body["activities"] >= 1 and body["by_kind"]["run"]["count"] >= 1 and len(body["series"]) == 7
    assert "route" not in str(body)
    after = client.get("/v1/admin/overview", headers=admin["headers"]).get_json()
    assert get(after, "dau") == get(before, "dau") + 1


def _manual(client, h, kind="run", seconds=1200, meters=3000, **kw):
    body = _payload(kind=kind, seconds=seconds, meters=meters, route=[], **kw)
    body["source"] = "manual"
    return client.post("/v1/activity", json=body, headers=h)


def test_an_activity_entered_by_hand(client, make_user):
    h = make_user()["headers"]
    r = _manual(client, h, kind="walk", seconds=1800, meters=2500)
    assert r.status_code == 201, r.get_json()
    a = r.get_json()
    assert a["source"] == "manual" and a["distance_m"] == 2500
    lst = client.get("/v1/activity", headers=h).get_json()["activities"]
    assert lst[0]["source"] == "manual"
    assert client.get(f"/v1/activity/{a['id']}", headers=h).get_json()["route"] == []
    assert _save(client, h).get_json()["source"] == "gps"                                         # gps stays the default


def test_hand_entered_activities_are_checked_like_the_others(client, make_user):
    h = make_user()["headers"]
    assert _manual(client, h, kind="run", seconds=1200, meters=200000).status_code == 422          # 200 km in 20 minutes
    assert _manual(client, h, kind="walk", seconds=1200, meters=0).status_code == 422             # still needs a distance
    body = _payload(route=[[12.9, 77.6, 0], [12.91, 77.6, 60]]); body["source"] = "manual"
    assert client.post("/v1/activity", json=body, headers=h).status_code == 422                   # no route when typed by hand
    body = _payload(); body["source"] = "teleport"
    assert client.post("/v1/activity", json=body, headers=h).status_code == 422


def test_a_hand_entered_day_counts_for_the_streak(client, make_user):
    uid = make_user(plan_code="ppl_6day")["user_id"]
    with session_scope() as s:
        s.get(GymProfile, uid).onboarded_at = datetime(2026, 11, 2, 6, tzinfo=timezone.utc)
        t = datetime(2026, 11, 2, 6, 0, tzinfo=IST)
        s.add(GpsActivity(user_id=uid, client_id=uuid.uuid4().hex, kind="run", source="manual", started_at=t,
                          ended_at=t + timedelta(minutes=30), logged_on=date(2026, 11, 2), duration_s=1800,
                          moving_s=1800, gap_s=0, distance_m=4000, route=[]))
    with session_scope() as s:
        assert service.streak(s, uid, on=date(2026, 11, 2))["current"] == 1
