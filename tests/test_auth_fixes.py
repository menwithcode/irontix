"""Logout without a refresh token, sign out everywhere, admin id check, damaged request bodies."""
import time
import uuid


def _login(google_signup, device="dev-a", email=None):
    b = google_signup(email or f"auth.{uuid.uuid4().hex[:10]}@example.com", device)
    return b, {"Authorization": "Bearer " + b["access_token"], "X-Device-Id": device}


def _refresh(client, token, device):
    return client.post("/v1/auth/refresh", json={"refresh_token": token}, headers={"X-Device-Id": device}).status_code


def test_logout_without_a_refresh_token_ends_that_devices_tokens_and_leaves_other_devices(client, google_signup):
    email = f"auth.{uuid.uuid4().hex[:10]}@example.com"
    a, ha = _login(google_signup, "dev-a", email)
    b, _ = _login(google_signup, "dev-b", email)                         # the same person on a second device
    assert client.post("/v1/auth/logout", json={}, headers=ha).status_code == 200
    assert _refresh(client, b["refresh_token"], "dev-b") == 200          # the other device is untouched
    assert _refresh(client, a["refresh_token"], "dev-a") == 401          # this device can no longer refresh (checked last: reusing a revoked token trips the theft guard)


def test_logout_with_a_refresh_token_still_works(client, google_signup):
    b, h = _login(google_signup)
    assert client.post("/v1/auth/logout", json={"refresh_token": b["refresh_token"]}, headers=h).status_code == 200
    assert _refresh(client, b["refresh_token"], "dev-a") == 401


def test_sign_out_everywhere_ends_all_tokens_and_signing_in_again_works(client, google_signup):
    email = f"auth.{uuid.uuid4().hex[:10]}@example.com"
    a, ha = _login(google_signup, "dev-a", email)
    b, _ = _login(google_signup, "dev-b", email)
    other, ho = _login(google_signup)                                    # somebody else: must be unaffected
    assert client.get("/v1/gym/profile", headers=ha).status_code == 200
    r = client.post("/v1/auth/logout-all", headers=ha)
    assert r.status_code == 200 and r.get_json()["status"] == "signed_out_everywhere"
    assert client.get("/v1/gym/profile", headers=ha).status_code in (401, 403)       # the old access token
    assert _refresh(client, a["refresh_token"], "dev-a") == 401 and _refresh(client, b["refresh_token"], "dev-b") == 401
    assert client.get("/v1/gym/profile", headers=ho).status_code == 200              # another person is not affected
    time.sleep(1.2)                                                                  # a person needs a moment to sign in again
    again, hn = _login(google_signup, "dev-a", email)
    assert client.get("/v1/gym/profile", headers=hn).status_code == 200


def test_the_admin_reveal_route_answers_404_for_a_bad_id(client, admin):
    h = admin["headers"] if isinstance(admin, dict) and "headers" in admin else admin
    assert client.get("/v1/admin/users/abc/reveal", headers=h).status_code == 404
    assert client.get("/v1/admin/users/11111111-1111-1111-1111-111111111111/reveal", headers=h).status_code == 404


def test_a_damaged_body_is_refused_and_changes_nothing(client, make_user):
    h = make_user()["headers"]
    before = client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]["entry_id"]
    for path in ("/v1/gym/plan/generate", "/v1/gym/pause", "/v1/gym/recovery"):
        for body in (b'{"level": "ea', b'[1,2]', b'"text"'):
            r = client.post(path, data=body, headers={**h, "Content-Type": "application/json"})
            assert r.status_code == 422 and r.get_json()["error"]["code"] == "bad_request_body", (path, body, r.status_code)
    assert client.get("/v1/gym/plan", headers=h).get_json()["days"]["push"][0]["entry_id"] == before    # the plan was not rebuilt
    assert client.post("/v1/gym/plan/generate", json={}, headers=h).status_code == 201                  # a normal body still works
    assert client.post("/v1/gym/plan/generate", headers=h).status_code == 201                           # and so does no body
