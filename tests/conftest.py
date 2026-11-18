import os
import uuid

import pytest
from dotenv import dotenv_values

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session", autouse=True)
def _load_env():
    env = dotenv_values(os.path.join(ROOT, ".env.dev"))
    os.environ.setdefault("FLASK_ENV", "development")
    os.environ.setdefault("DATABASE_URL", env.get("DATABASE_URL") or "postgresql+psycopg://postgres:postgres@localhost:5432/gym_app")
    os.environ.setdefault("BREACH_CHECK_ENABLED", "false")
    os.environ.setdefault("GPS_ENABLED", "true")
    os.environ.setdefault("TRUSTED_PROXY_COUNT", "1")        # the tests pretend one proxy in front, so each test user has its own forwarded address
    os.environ["OPENROUTER_API_KEY"] = env.get("OPENROUTER_API_KEY", "")


@pytest.fixture(scope="session")
def app():
    from app import create_app
    from app.gym.loader import load_gym_exercises
    from app.platform.db import session_scope
    application = create_app()
    with session_scope() as s:
        load_gym_exercises(s)
    return application


@pytest.fixture
def client(app):
    return app.test_client()


def _google_signup(email: str, device_id: str) -> dict:
    from app.auth import service
    from app.platform.config import load_config
    from app.platform.db import session_scope
    info = {"sub": uuid.uuid4().hex, "email": email, "email_verified": True, "name": "Test User"}
    with session_scope() as session:
        user, pair, _ = service.google_login(session, load_config(), info, device_id)
        return {"access_token": pair.access_token, "refresh_token": pair.refresh_token, "user_id": user.id}


@pytest.fixture
def google_signup():
    return _google_signup


@pytest.fixture
def make_user(client):
    def _make(level="easy", plan_code="ppl_3day", age=30, onboard=True):
        unique = uuid.uuid4().hex[:12]
        device_headers = {
            "X-Device-Id": f"pytest-device-{unique}",
            "X-Forwarded-For": f"10.{int(unique[:2], 16)}.{int(unique[2:4], 16)}.{int(unique[4:6], 16)}",
        }
        body = _google_signup(f"pytest.{unique}@example.com", device_headers["X-Device-Id"])
        auth_headers = {**device_headers, "Authorization": f"Bearer {body['access_token']}"}
        if onboard:
            r = client.post("/v1/gym/onboarding", json={"age": age, "level": level,
                                                         "plan_code": plan_code}, headers=auth_headers)
            assert r.status_code == 201, r.get_json()
        return {"headers": auth_headers, "user_id": body["user_id"]}

    return _make


@pytest.fixture
def advance_day(monkeypatch):
    """Call it to move "today" one day forward. A second save of the same exercise on the same day is an edit of the
    first, so tests that need several separate sessions save each one on its own day."""
    from datetime import timedelta
    from app.gym import service
    real, state = service.today_ist, {"n": 0}

    def step():
        state["n"] += 1
        monkeypatch.setattr(service, "today_ist", lambda: real() + timedelta(days=state["n"]))
    return step


@pytest.fixture
def admin(app, client, make_user):
    import dataclasses

    from sqlalchemy import func

    from app.auth.models import User
    from app.platform.db import session_scope

    user = make_user()
    with session_scope() as s:
        row = s.get(User, user["user_id"])
        email = row.email
        row.email_verified_at = row.email_verified_at or func.now()
    cfg = app.config["APP_CONFIG"]
    app.config["APP_CONFIG"] = dataclasses.replace(cfg, admin_emails=[email.lower()])
    yield user | {"email": email}
    app.config["APP_CONFIG"] = cfg
