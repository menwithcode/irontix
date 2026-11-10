import dataclasses
import uuid

import pytest

from app.auth import google as google_mod
from app.platform.errors import Unauthorized

ONBOARD = {"age": 30, "level": "easy", "plan_code": "ppl_3day"}


def _headers():
    u = uuid.uuid4().hex[:12]
    return {"X-Device-Id": f"pytest-google-{u}",
            "X-Forwarded-For": f"10.{int(u[:2], 16)}.{int(u[2:4], 16)}.{int(u[4:6], 16)}"}


def _auth(token, h):
    return {**h, "Authorization": f"Bearer {token}"}


@pytest.fixture
def google_on(app, monkeypatch):
    cfg = app.config["APP_CONFIG"]
    monkeypatch.setitem(app.config, "APP_CONFIG", dataclasses.replace(cfg, google_client_id="test-client-id"))


@pytest.fixture
def fake_google(monkeypatch, google_on):
    state = {}

    def verify(credential, client_id):
        assert client_id == "test-client-id"
        if credential == "bad":
            raise Unauthorized("Google sign-in failed. Please try again.")
        return dict(state)

    monkeypatch.setattr(google_mod, "verify_google_id_token", verify)

    def setter(sub=None, email=None, verified=True):
        state.update(sub=sub or uuid.uuid4().hex, email=email or f"pytest.g.{uuid.uuid4().hex[:10]}@example.com",
                     email_verified=verified, name="Test User")
        return state

    return setter


def _post(client, credential="ok", h=None):
    h = h or _headers()
    return client.post("/v1/auth/google", json={"credential": credential}, headers=h), h


def test_new_google_user_is_created_and_sent_to_onboarding(client, fake_google):
    ident = fake_google()
    r, h = _post(client)
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert body["is_new_user"] is True and body["email"] == ident["email"].lower()
    p = client.get("/v1/gym/profile", headers=_auth(body["access_token"], h)).get_json()
    assert p["onboarded"] is False


def test_returning_google_user_goes_straight_in(client, fake_google):
    fake_google()
    r1, h = _post(client)
    a1 = r1.get_json()
    ok = client.post("/v1/gym/onboarding", json=ONBOARD, headers=_auth(a1["access_token"], h))
    assert ok.status_code in (200, 201), ok.get_json()
    r2, h2 = _post(client)
    assert r2.status_code == 200
    a2 = r2.get_json()
    assert a2["is_new_user"] is False and a2["user_id"] == a1["user_id"]
    p = client.get("/v1/gym/profile", headers=_auth(a2["access_token"], h2)).get_json()
    assert p["onboarded"] is True


def test_google_login_links_an_existing_password_account(client, fake_google):
    from app.auth.models import User
    from app.auth.passwords import hash_password
    from app.platform.db import session_scope
    email = f"pytest.link.{uuid.uuid4().hex[:10]}@example.com"
    with session_scope() as db:
        legacy = User(email=email, password_hash=hash_password("A-good-long-passphrase-123"))
        db.add(legacy)
        db.flush()
        legacy_id = legacy.id
    fake_google(email=email)
    r, h2 = _post(client)
    assert r.status_code == 200 and r.get_json()["is_new_user"] is False
    assert r.get_json()["user_id"] == legacy_id


def test_unverified_google_email_is_refused(client, fake_google):
    fake_google(verified=False)
    r, _ = _post(client)
    assert r.status_code == 422


def test_bad_google_token_is_rejected(client, fake_google):
    fake_google()
    r, _ = _post(client, credential="bad")
    assert r.status_code == 401


def test_feature_is_off_without_a_client_id(client):
    r, _ = _post(client)
    assert r.status_code == 404


def test_real_verifier_rejects_garbage_without_any_network(client):
    with pytest.raises(Unauthorized):
        google_mod.verify_google_id_token("not-a-real-token", "test-client-id")
    with pytest.raises(Unauthorized):
        google_mod.verify_google_id_token("", "test-client-id")


def test_google_account_deletes_with_typed_confirmation(client, fake_google):
    fake_google()
    r, h = _post(client)
    tok = _auth(r.get_json()["access_token"], h)
    bad = client.delete("/v1/account", json={"confirm": "nope"}, headers=tok)
    assert bad.status_code == 422
    ok = client.delete("/v1/account", json={"confirm": "delete"}, headers=tok)
    assert ok.status_code == 200 and ok.get_json()["status"] == "deletion_scheduled"
    again, _ = _post(client)
    assert again.status_code in (200, 201)


@pytest.mark.parametrize("method,path", [
    ("post", "/v1/auth/signup"), ("post", "/v1/auth/login"), ("post", "/v1/auth/verify-email"),
    ("post", "/v1/auth/password-reset/request"), ("post", "/v1/auth/password-reset/confirm"),
    ("post", "/v1/auth/change-password"),
])
def test_password_routes_are_gone(client, method, path):
    assert getattr(client, method)(path, json={}, headers=_headers()).status_code in (404, 405)
