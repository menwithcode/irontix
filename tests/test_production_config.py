"""Production must refuse the public placeholder keys from the example file and CORS_ORIGINS=*."""
import secrets

import pytest

from app.platform.config import ConfigError, load_config


def _prod(monkeypatch, **over):
    env = {"FLASK_ENV": "production", "GOOGLE_CLIENT_ID": "x.apps.googleusercontent.com",
           "SECRET_KEY": secrets.token_urlsafe(48), "JWT_CURRENT_KID": "prod-1", "JWT_KEY_CURRENT": secrets.token_urlsafe(48),
           "DATABASE_URL": "postgresql+psycopg://u:p@db:5432/gym", "REDIS_DURABLE_URL": "redis://r:6379/0",
           "REDIS_CACHE_URL": "redis://r:6379/1", "CORS_ORIGINS": "https://irontix.com"}
    env.update(over)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("JWT_PREVIOUS_KID", raising=False)
    monkeypatch.delenv("JWT_KEY_PREVIOUS", raising=False)


def test_real_random_keys_and_a_real_origin_are_accepted(monkeypatch):
    _prod(monkeypatch)
    cfg = load_config()
    assert cfg.is_production and cfg.cors_origins == ["https://irontix.com"]


@pytest.mark.parametrize("name,value", [
    ("SECRET_KEY", "change-me-to-at-least-32-characters-long"),
    ("JWT_KEY_CURRENT", "dev-jwt-signing-key-not-for-production"),
    ("SECRET_KEY", "dev-only-secret-do-not-use-in-production")])
def test_placeholder_keys_from_the_example_file_are_refused_in_production(monkeypatch, name, value):
    _prod(monkeypatch, **{name: value})
    with pytest.raises(ConfigError, match="placeholder"):
        load_config()


def test_a_wildcard_cors_origin_is_refused_in_production(monkeypatch):
    _prod(monkeypatch, CORS_ORIGINS="*")
    with pytest.raises(ConfigError, match="CORS_ORIGINS"):
        load_config()
    _prod(monkeypatch, CORS_ORIGINS="https://irontix.com,*")
    with pytest.raises(ConfigError):
        load_config()
