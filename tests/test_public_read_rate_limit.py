import dataclasses
import uuid

from app.platform.db import session_scope


def test_meta_endpoint_is_rate_limited(app, client, monkeypatch):
    cfg = app.config["APP_CONFIG"]
    monkeypatch.setitem(
        app.config, "APP_CONFIG",
        dataclasses.replace(cfg, rl_device_per_hour=2, rl_ip_per_hour=200),
    )
    headers = {"X-Device-Id": f"pytest-ratelimit-{uuid.uuid4().hex[:8]}"}
    assert client.get("/v1/gym/meta", headers=headers).status_code == 200
    assert client.get("/v1/gym/meta", headers=headers).status_code == 200
    r3 = client.get("/v1/gym/meta", headers=headers)
    assert r3.status_code == 429, r3.get_json()




def test_public_read_rate_limit_does_not_share_bucket_with_preauth(app, client, monkeypatch):
    cfg = app.config["APP_CONFIG"]
    monkeypatch.setitem(
        app.config, "APP_CONFIG",
        dataclasses.replace(cfg, rl_device_per_hour=2, rl_ip_per_hour=200),
    )
    device = f"pytest-ratelimit-{uuid.uuid4().hex[:8]}"
    headers = {"X-Device-Id": device}
    client.get("/v1/gym/meta", headers=headers)
    client.get("/v1/gym/meta", headers=headers)
    exhausted = client.get("/v1/gym/meta", headers=headers)
    assert exhausted.status_code == 429

    r = client.post("/v1/auth/refresh", json={"refresh_token": "not-a-real-token"}, headers=headers)
    assert r.status_code != 429, r.get_json()
