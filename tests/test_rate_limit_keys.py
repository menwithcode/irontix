"""Pre-login rate limits must not be dodged by headers the caller controls."""
import dataclasses
import uuid

from app.platform import redis_clients as rc


def _cfg(app, **over):
    cfg = app.config["APP_CONFIG"]
    app.config["APP_CONFIG"] = dataclasses.replace(cfg, **over)
    return cfg


def test_the_forwarded_address_is_only_believed_for_the_proxies_we_run(app, client):
    from app.gateway import middleware
    original = _cfg(app, trusted_proxy_count=1)
    try:
        with app.test_request_context("/x", headers={"X-Forwarded-For": "6.6.6.6, 1.2.3.4"}, environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            assert middleware._client_ip() == "1.2.3.4"          # the proxy appended the real address; the caller's own entry is ignored
        _cfg(app, trusted_proxy_count=0)
        with app.test_request_context("/x", headers={"X-Forwarded-For": "6.6.6.6"}, environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            assert middleware._client_ip() == "9.9.9.9"          # reached directly: the header is not trusted at all
        _cfg(app, trusted_proxy_count=2)
        with app.test_request_context("/x", headers={"X-Forwarded-For": "6.6.6.6, 5.5.5.5, 1.2.3.4"}, environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            assert middleware._client_ip() == "5.5.5.5"
        with app.test_request_context("/x", headers={"X-Forwarded-For": "1.2.3.4"}, environ_base={"REMOTE_ADDR": "9.9.9.9"}):
            assert middleware._client_ip() == "9.9.9.9"          # fewer entries than proxies: do not trust it
    finally:
        app.config["APP_CONFIG"] = original


def test_rotating_the_device_id_and_forwarded_address_cannot_get_past_the_global_cap(app, client):
    original = _cfg(app, rl_preauth_global_per_minute=5)
    rc.durable().delete("rl:preauth:global")
    try:
        codes = []
        for i in range(12):
            r = client.post("/v1/auth/refresh", json={"refresh_token": "x" * 40},
                            headers={"X-Device-Id": uuid.uuid4().hex, "X-Forwarded-For": f"10.{i}.{i}.{i}"})
            codes.append(r.status_code)
        assert 429 in codes and codes.index(429) <= 5, codes
    finally:
        app.config["APP_CONFIG"] = original
        rc.durable().delete("rl:preauth:global")
