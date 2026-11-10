import pytest

from app.platform.db import session_scope
from app.relationships import service as rel_service


@pytest.mark.parametrize("bad", ["<img src=x onerror=alert(1)>", "\"><script>alert(1)</script>", "a<b", "a>b"])
def test_invite_name_with_angle_brackets_is_rejected(client, make_user, bad):
    user = make_user()
    r = client.post("/v1/relationships", json={"relation_type": "friend", "name": bad}, headers=user["headers"])
    assert r.status_code == 422
    assert "<" in r.get_json()["error"]["message"] and ">" in r.get_json()["error"]["message"]
    assert client.get("/v1/relationships", headers=user["headers"]).get_json()["relationships"] == []


@pytest.mark.parametrize("ok", ["Priya", "Dr. O'Neil", "Anaïs & Sam", "田中 太郎", "Kid #2"])
def test_normal_invite_names_still_work(client, make_user, ok):
    user = make_user()
    r = client.post("/v1/relationships", json={"relation_type": "parent", "name": ok}, headers=user["headers"])
    assert r.status_code == 201, r.get_json()
    assert r.get_json()["name"] == ok


def test_empty_and_overlong_names_still_rejected_as_before(make_user):
    user = make_user()
    with session_scope() as s:
        from app.platform.errors import ValidationError
        with pytest.raises(ValidationError):
            rel_service.create_invite(s, user["user_id"], "friend", "   ")
        with pytest.raises(ValidationError):
            rel_service.create_invite(s, user["user_id"], "friend", "x" * 101)


def test_every_response_has_nosniff(client, make_user):
    user = make_user()
    for path, headers in (("/healthz", {}), ("/v1/gym/meta", {}), ("/v1/gym/profile", user["headers"]),
                          ("/v1/does-not-exist", {})):
        r = client.get(path, headers=headers)
        assert r.headers.get("X-Content-Type-Options") == "nosniff", path


def test_private_responses_are_no_store(client, make_user):
    user = make_user()
    assert client.get("/v1/gym/profile", headers=user["headers"]).headers.get("Cache-Control") == "no-store"
    assert client.get("/v1/program", headers=user["headers"]).headers.get("Cache-Control") == "no-store"
    assert client.get("/v1/relationships/00000000-0000-0000-0000-000000000000/activity",
                      headers=user["headers"]).headers.get("Cache-Control") == "no-store"


def test_public_reference_data_is_not_forced_to_no_store(client):
    r = client.get("/v1/gym/meta", headers={"X-Device-Id": "pytest-public-hdr"})
    assert r.status_code == 200
    assert r.headers.get("Cache-Control") != "no-store"
    assert client.get("/healthz").headers.get("Cache-Control") != "no-store"


def test_cors_preflight_still_works(client):
    r = client.options("/v1/gym/profile", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,x-device-id"})
    assert r.status_code in (200, 204)


