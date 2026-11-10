import pytest

from app.platform.errors import ValidationError


def test_overlong_email_raises_clean_validation_error(client):
    from app.auth import service
    from app.platform.config import load_config
    from app.platform.db import session_scope
    info = {"sub": "overlong-email-sub", "email": "a" * 310 + "@example.com", "email_verified": True}
    with session_scope() as s:
        with pytest.raises(ValidationError, match="too long"):
            service.google_login(s, load_config(), info, "pytest-device-overlong-email")


def test_overlong_device_id_raises_clean_validation_error(client):
    r = client.post(
        "/v1/auth/refresh",
        json={"refresh_token": "x"},
        headers={"X-Device-Id": "d" * 200},
    )
    assert r.status_code == 422, r.get_json()
    assert "too long" in r.get_json()["error"]["message"].lower()
