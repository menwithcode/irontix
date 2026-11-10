def test_logout_with_non_string_refresh_token_returns_422_not_500(make_user, client):
    user = make_user()
    r = client.post(
        "/v1/auth/logout", json={"refresh_token": 12345}, headers=user["headers"],
    )
    assert r.status_code == 422


def test_logout_with_null_refresh_token_signs_out_cleanly(make_user, client):
    user = make_user()
    r = client.post(
        "/v1/auth/logout", json={"refresh_token": None}, headers=user["headers"],
    )
    assert r.status_code == 200


def test_delete_account_with_null_confirm_returns_422_not_500(make_user, client):
    user = make_user()
    r = client.delete("/v1/account", json={"confirm": None}, headers=user["headers"])
    assert r.status_code == 422


def test_delete_account_with_wrong_confirm_returns_422_and_does_not_delete(make_user, client):
    user = make_user()
    r = client.delete("/v1/account", json={"confirm": "nope"}, headers=user["headers"])
    assert r.status_code == 422
    profile = client.get("/v1/gym/profile", headers=user["headers"])
    assert profile.status_code == 200


def test_delete_account_with_typed_delete_succeeds(make_user, client):
    user = make_user()
    r = client.delete("/v1/account", json={"confirm": "DELETE"}, headers=user["headers"])
    assert r.status_code == 200


def test_oversized_request_body_returns_413(client):
    import json
    huge_body = json.dumps({"email": "x@example.com", "password": "a" * (2 * 1024 * 1024)})
    r = client.post(
        "/v1/auth/google", data=huge_body, content_type="application/json",
        headers={"X-Device-Id": "d-oversize-body"},
    )
    assert r.status_code == 413
