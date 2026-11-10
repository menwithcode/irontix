import dataclasses
import uuid

import pytest
from sqlalchemy import func, select, text

from app.admin.models import AdminAudit
from datetime import date, timedelta

from app.admin.service import mask_email, summarise_growth
from app.auth.models import User
from app.platform.db import session_scope

ROUTES = ("/me", "/overview", "/timeseries", "/progress", "/levels", "/weekly-engine", "/invites", "/users", "/errors", "/health")


@pytest.fixture
def admin(app, client, make_user):
    user = make_user()
    with session_scope() as s:
        row = s.get(User, user["user_id"])
        email = row.email
        row.email_verified_at = row.email_verified_at or func.now()
    cfg = app.config["APP_CONFIG"]
    app.config["APP_CONFIG"] = dataclasses.replace(cfg, admin_emails=[email.lower()])
    yield user | {"email": email}
    app.config["APP_CONFIG"] = cfg


def test_mask_email():
    assert mask_email("ayush@gmail.com") == "a***@gmail.com"
    assert mask_email("nope") == "***"


@pytest.mark.parametrize("path", ROUTES)
def test_no_token_is_401(client, path):
    assert client.get("/v1/admin" + path).status_code == 401


@pytest.mark.parametrize("path", ROUTES)
def test_a_normal_user_is_403(client, make_user, path):
    user = make_user()
    r = client.get("/v1/admin" + path, headers=user["headers"])
    assert r.status_code == 403
    assert r.get_json()["error"]["message"] == "Not available."


def test_an_admin_email_that_is_not_verified_is_403(app, client, make_user):
    user = make_user()
    with session_scope() as s:
        row = s.get(User, user["user_id"])
        row.email_verified_at = None
        email = row.email
    cfg = app.config["APP_CONFIG"]
    app.config["APP_CONFIG"] = dataclasses.replace(cfg, admin_emails=[email.lower()])
    try:
        assert client.get("/v1/admin/me", headers=user["headers"]).status_code == 403
    finally:
        app.config["APP_CONFIG"] = cfg


@pytest.mark.parametrize("path", ROUTES)
def test_an_admin_gets_200(client, admin, path):
    r = client.get("/v1/admin" + path, headers=admin["headers"])
    assert r.status_code == 200, r.get_json()


@pytest.mark.parametrize("path", ROUTES)
def test_admin_routes_are_read_only(client, admin, path):
    for method in (client.post, client.put, client.delete, client.patch):
        assert method("/v1/admin" + path, headers=admin["headers"], json={}).status_code == 405


def test_overview_shape(client, admin):
    d = client.get("/v1/admin/overview?days=30", headers=admin["headers"]).get_json()
    keys = [c["key"] for c in d["cards"]]
    assert keys == ["total_users", "invited_users", "dau", "wau", "mau", "stickiness", "signups_today", "deletions_today", "avg_session", "avg_growth"]
    assert len(d["charts"]["dau"]) == 30 and len(d["charts"]["signups"]) == 30
    assert d["cards"][0]["value"] >= 1
    assert next(c for c in d["cards"] if c["key"] == "avg_session")["value"] is None


def test_todays_signup_and_a_logged_set_show_up(client, admin, make_user):
    before = client.get("/v1/admin/overview", headers=admin["headers"]).get_json()
    other = make_user()
    plan = client.get("/v1/gym/plan", headers=other["headers"]).get_json()
    entry = plan["days"]["push"][0]
    client.post(f"/v1/gym/plan/{entry['entry_id']}/log", json={"sets": [{"reps": 8, "weight_kg": entry["working_weight_kg"]}] * 3}, headers=other["headers"])
    after = client.get("/v1/admin/overview", headers=admin["headers"]).get_json()
    get = lambda d, k: next(c for c in d["cards"] if c["key"] == k)["value"]
    assert get(after, "total_users") == get(before, "total_users") + 1
    assert get(after, "signups_today") == get(before, "signups_today") + 1
    assert get(after, "dau") == get(before, "dau") + 1


def test_levels_count_the_chosen_level(client, admin, make_user):
    make_user(level="pro", plan_code="ppl_6day")
    d = client.get("/v1/admin/levels", headers=admin["headers"]).get_json()
    elite = next(x for x in d["levels"] if x["level"] == "pro")
    assert elite["label"] == "Elite" and elite["users"] >= 1
    assert sum(x["users"] for x in d["levels"]) == d["total"]
    assert sum(x["users"] for x in d["plans"]) == d["total"]


def test_users_are_masked_and_reveal_is_audited(client, admin):
    d = client.get("/v1/admin/users?per_page=5", headers=admin["headers"]).get_json()
    assert d["items"] and all("***@" in u["email"] for u in d["items"])
    assert admin["email"] not in str(d)
    uid = d["items"][0]["user_id"]
    with session_scope() as s:
        before = s.scalar(select(func.count()).select_from(AdminAudit).where(AdminAudit.action == "reveal_email"))
    r = client.get(f"/v1/admin/users/{uid}/reveal", headers=admin["headers"])
    assert r.status_code == 200 and "@" in r.get_json()["email"] and "***" not in r.get_json()["email"]
    with session_scope() as s:
        after = s.scalar(select(func.count()).select_from(AdminAudit).where(AdminAudit.action == "reveal_email"))
    assert after == before + 1


def test_reveal_of_a_missing_user_is_404(client, admin):
    assert client.get(f"/v1/admin/users/{uuid.uuid4()}/reveal", headers=admin["headers"]).status_code == 404


def test_user_search_filters(client, admin):
    d = client.get("/v1/admin/users?q=zzz-no-such-person-zzz", headers=admin["headers"]).get_json()
    assert d["total"] == 0 and d["items"] == []


def test_every_admin_call_is_audited(client, admin):
    client.get("/v1/admin/levels?x=1", headers=admin["headers"])
    with session_scope() as s:
        row = s.scalars(select(AdminAudit).where(AdminAudit.admin_user_id == admin["user_id"], AdminAudit.action == "levels")).first()
    assert row is not None and row.params == {"x": "1"}


def test_invites_endpoint_masks_creators(client, admin):
    client.post("/v1/relationships", json={"relation_type": "friend", "name": "Sam"}, headers=admin["headers"])
    d = client.get("/v1/admin/invites", headers=admin["headers"]).get_json()
    assert d["total"] >= 1 and len(d["per_day"]) == 30
    assert all("***@" in c["email"] for c in d["creators"])


def test_weekly_engine_has_a_status(client, admin):
    d = client.get("/v1/admin/weekly-engine", headers=admin["headers"]).get_json()
    assert d["status"] in ("idle", "green", "amber", "red")
    assert d["self_test"] is None and d["overdue_weeks"] is None


def _w(n):
    return date(2026, 1, 5) + timedelta(days=7 * n)


def test_growth_is_one_average_over_people():
    rows = [("a", "x", _w(0), 100.0), ("a", "x", _w(4), 120.0),
            ("b", "x", _w(0), 100.0), ("b", "x", _w(4), 100.0),
            ("c", "x", _w(0), 100.0), ("c", "x", _w(3), 130.0), ("c", "y", _w(0), 50.0), ("c", "y", _w(3), 60.0)]
    d = summarise_growth(rows, {"a": "easy", "b": "easy", "c": "pro"})
    assert d["eligible_users"] == 3
    assert d["mean_growth_pct"] == round((20 + 0 + (30 + 20) / 2) / 3, 1)
    assert d["median_growth_pct"] == 20.0
    assert d["improved_pct"] == 67 and d["same_pct"] == 33 and d["declined_pct"] == 0
    assert sum(h["people"] for h in d["histogram"]) == 3
    assert {x["level"]: x["people"] for x in d["by_level"]} == {"easy": 2, "medium": 0, "hard": 0, "pro": 1}


def test_growth_ignores_people_without_two_weeks_apart():
    rows = [("a", "x", _w(0), 100.0), ("a", "x", _w(1), 200.0), ("b", "x", _w(0), 100.0)]
    d = summarise_growth(rows, {})
    assert d["eligible_users"] == 0 and d["mean_growth_pct"] is None and d["users_with_sets"] == 2


def test_growth_clips_a_wild_outlier():
    rows = [("a", "x", _w(0), 10.0), ("a", "x", _w(4), 1000.0)]
    assert summarise_growth(rows, {})["mean_growth_pct"] == 200.0


def test_a_decline_is_counted_as_a_decline():
    rows = [("a", "x", _w(0), 100.0), ("a", "x", _w(4), 80.0)]
    d = summarise_growth(rows, {})
    assert d["mean_growth_pct"] == -20.0 and d["declined_pct"] == 100


def _invite_someone(client, headers):
    created = client.post("/v1/relationships", json={"relation_type": "friend", "name": "Sam"}, headers=headers).get_json()
    token = created.get("invite_token") or created["relationship"]["invite_token"]
    opened = client.post("/v1/relationships/open", json={"invite_token": token}, headers={"X-Device-Id": "invitee-" + token[:8]})
    assert opened.status_code == 200, opened.get_json()
    return opened.get_json()


def test_an_invited_person_counts_as_a_new_user(client, admin):
    card = lambda d, k: next(c for c in d["cards"] if c["key"] == k)["value"]
    before = client.get("/v1/admin/overview", headers=admin["headers"]).get_json()
    inv_before = client.get("/v1/admin/invites", headers=admin["headers"]).get_json()["invitees"]["accounts"]
    _invite_someone(client, admin["headers"])
    after = client.get("/v1/admin/overview", headers=admin["headers"]).get_json()
    assert card(after, "total_users") == card(before, "total_users") + 1
    assert card(after, "invited_users") == card(before, "invited_users") + 1
    assert card(after, "signups_today") == card(before, "signups_today") + 1
    d = client.get("/v1/admin/invites", headers=admin["headers"]).get_json()
    assert d["invitees"]["accounts"] == inv_before + 1
    ts = client.get("/v1/admin/timeseries", headers=admin["headers"]).get_json()
    assert ts["totals"]["invited_total"] >= 1 and ts["rows"][0]["invited"] >= 1


def test_invited_people_are_in_levels_and_the_people_list(client, admin):
    _invite_someone(client, admin["headers"])
    lv = client.get("/v1/admin/levels", headers=admin["headers"]).get_json()
    assert sum(x["invited"] for x in lv["by_source"]) >= 1
    assert sum(x["self"] + x["invited"] for x in lv["by_source"]) == lv["total"]
    users = client.get("/v1/admin/users?source=invited", headers=admin["headers"]).get_json()
    assert users["items"] and all(u["source"] == "Invited" and u["email"] == "Invited by link" for u in users["items"])
    own = client.get("/v1/admin/users?source=self", headers=admin["headers"]).get_json()
    assert own["items"] and all(u["source"] == "Self" for u in own["items"])


def test_growth_is_split_by_how_people_joined():
    rows = [("a", "x", _w(0), 100.0), ("a", "x", _w(4), 120.0), ("b", "x", _w(0), 100.0), ("b", "x", _w(4), 140.0)]
    d = summarise_growth(rows, {}, {"a": "self", "b": "invited"})
    src = {x["key"]: x for x in d["by_source"]}
    assert src["self"]["people"] == 1 and src["self"]["mean_growth_pct"] == 20.0
    assert src["invited"]["people"] == 1 and src["invited"]["mean_growth_pct"] == 40.0
    assert d["mean_growth_pct"] == 30.0
