"""Pause service / Start service, and the all-or-nothing creation of an invited person."""
from sqlalchemy import func, select

from app.platform.db import session_scope
from app.relationships.models import ManagedRelationship


def _invite(client, manager, name="Ravi", **extra):
    return client.post("/v1/relationships", json={"relation_type": "coach", "name": name, **extra}, headers=manager["headers"])


def _open(client, rel, device="ravi-phone"):
    r = client.post("/v1/relationships/open", json={"invite_token": rel["invite_token"]}, headers={"X-Device-Id": device})
    return r


def _person(client, manager, name="Ravi"):
    rel = _invite(client, manager, name).get_json()
    opened = _open(client, rel)
    assert opened.status_code == 200, opened.get_json()
    p = opened.get_json()
    p["headers"] = {"X-Device-Id": "ravi-phone", "Authorization": f"Bearer {p['access_token']}"}
    return rel, p


def _count(manager_id):
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(ManagedRelationship).where(ManagedRelationship.manager_user_id == manager_id))


# ---------------------------------------------------------------- all or nothing
def test_a_bad_age_creates_nobody(client, make_user):
    m = make_user()
    for body in ({"age": 0, "level": "easy", "plan_code": "ppl_3day"}, {"age": 25.5, "level": "easy", "plan_code": "ppl_3day"},
                 {"age": 30, "level": "godlike", "plan_code": "ppl_3day"}, {"age": 30, "level": "easy", "plan_code": "nope"},
                 {"age": None, "level": "easy", "plan_code": "ppl_3day"}):
        r = _invite(client, m, **body)
        assert r.status_code == 422, (body, r.get_json())
    assert _count(m["user_id"]) == 0


def test_a_good_form_saves_the_person_and_the_plan_choices_together(client, make_user):
    m = make_user()
    r = _invite(client, m, age=27, level="medium", plan_code="ppl_6day")
    assert r.status_code == 201
    rel = r.get_json()
    assert (rel["pending_age"], rel["pending_level"], rel["pending_plan_code"]) == (27, "medium", "ppl_6day")
    assert _count(m["user_id"]) == 1
    tok = _open(client, rel, "d").get_json()["access_token"]
    prof = client.get("/v1/gym/profile", headers={"X-Device-Id": "d", "Authorization": "Bearer " + tok}).get_json()
    assert prof["age"] == 27 and prof["level"] == "medium" and prof["plan_code"] == "ppl_6day"


def test_the_old_two_step_way_still_works(client, make_user):
    m = make_user()
    rel = _invite(client, m).get_json()
    r = client.put(f"/v1/relationships/{rel['id']}/pending-profile", json={"age": 40, "level": "easy", "plan_code": "ppl_3day"}, headers=m["headers"])
    assert r.status_code == 200
    assert client.put(f"/v1/relationships/{rel['id']}/pending-profile", json={"age": 0, "level": "easy", "plan_code": "ppl_3day"}, headers=m["headers"]).status_code == 422


# ---------------------------------------------------------------- pause and start
def test_pause_blocks_the_person_and_start_brings_the_same_session_back(client, make_user):
    m = make_user()
    rel, p = _person(client, m)
    assert client.get("/v1/gym/profile", headers=p["headers"]).status_code == 200

    r = client.post(f"/v1/relationships/{rel['id']}/pause", headers=m["headers"])
    assert r.status_code == 200 and r.get_json()["status"] == "paused"

    blocked = client.get("/v1/gym/today", headers=p["headers"])
    assert blocked.status_code == 403
    err = blocked.get_json()["error"]
    assert err["code"] == "service_paused" and err["message"] == "Access paused. Ask your link manager."
    assert client.post("/v1/gym/water/add", json={"delta": 1}, headers=p["headers"]).status_code == 403

    # the link says the same, and the manager can still see the person in the list as paused
    link = _open(client, rel, "other-phone")
    assert link.status_code == 403 and link.get_json()["error"]["code"] == "service_paused"
    listed = client.get("/v1/relationships", headers=m["headers"]).get_json()["relationships"]
    assert [x["status"] for x in listed if x["id"] == rel["id"]] == ["paused"]

    r = client.post(f"/v1/relationships/{rel['id']}/start", headers=m["headers"])
    assert r.status_code == 200 and r.get_json()["status"] == "active"
    assert client.get("/v1/gym/today", headers=p["headers"]).status_code == 200      # same token, nothing lost
    assert _open(client, rel, "other-phone").status_code == 200


def test_a_paused_person_can_still_sign_out_and_refresh(client, make_user):
    m = make_user()
    rel, p = _person(client, m)
    client.post(f"/v1/relationships/{rel['id']}/pause", headers=m["headers"])
    r = client.post("/v1/auth/refresh", json={"refresh_token": p["refresh_token"]}, headers={"X-Device-Id": "ravi-phone"})
    assert r.status_code == 200
    out = client.post("/v1/auth/logout", json={"refresh_token": r.get_json()["refresh_token"]},
                      headers={"X-Device-Id": "ravi-phone", "Authorization": "Bearer " + r.get_json()["access_token"]})
    assert out.status_code in (200, 204)


def test_pause_twice_and_start_twice_are_harmless_and_wrong_states_are_refused(client, make_user):
    m = make_user()
    pending = _invite(client, m, "NotYet").get_json()
    assert client.post(f"/v1/relationships/{pending['id']}/pause", headers=m["headers"]).status_code == 409     # nobody to pause yet
    rel, p = _person(client, m)
    assert client.post(f"/v1/relationships/{rel['id']}/start", headers=m["headers"]).get_json()["status"] == "active"   # already running
    for _ in range(2):
        assert client.post(f"/v1/relationships/{rel['id']}/pause", headers=m["headers"]).get_json()["status"] == "paused"
    for _ in range(2):
        assert client.post(f"/v1/relationships/{rel['id']}/start", headers=m["headers"]).get_json()["status"] == "active"


def test_only_the_manager_can_pause_or_start(client, make_user):
    m, stranger = make_user(), make_user()
    rel, p = _person(client, m)
    assert client.post(f"/v1/relationships/{rel['id']}/pause", headers=stranger["headers"]).status_code == 404
    assert client.post(f"/v1/relationships/{rel['id']}/pause", headers=p["headers"]).status_code == 404
    assert client.post(f"/v1/relationships/{rel['id']}/start", headers=stranger["headers"]).status_code == 404
    assert client.get("/v1/gym/profile", headers=p["headers"]).status_code == 200


def test_delete_service_after_pause_ends_the_link_for_good(client, make_user):
    m = make_user()
    rel, p = _person(client, m)
    client.post(f"/v1/relationships/{rel['id']}/pause", headers=m["headers"])
    assert client.delete(f"/v1/relationships/{rel['id']}", headers=m["headers"]).status_code == 200
    assert _open(client, rel, "other-phone").status_code == 403
    assert client.post(f"/v1/relationships/{rel['id']}/start", headers=m["headers"]).status_code == 409   # cannot be turned back on


def test_a_paused_person_still_counts_as_managed(client, make_user):
    m = make_user()
    rel, p = _person(client, m)
    from app.relationships.service import is_managed_account
    client.post(f"/v1/relationships/{rel['id']}/pause", headers=m["headers"])
    with session_scope() as s:
        assert is_managed_account(s, p["user_id"]) is True          # paused, not freed: still a managed account
    client.post(f"/v1/relationships/{rel['id']}/start", headers=m["headers"])
    assert client.get("/v1/gym/profile", headers=p["headers"]).get_json()["is_managed"] is True
