from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import timedelta


class ConfigError(RuntimeError):
    pass


_VALID_ENVS = {"development", "test", "production"}


def _require(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise ConfigError(
            f"{name} is required and not set. "
            "Production must not start with incomplete configuration (STRATEGY §11)."
        )
    return val


def _optional(name: str, default: str) -> str:
    return os.environ.get(name, default).strip() or default


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc


@dataclass(frozen=True)
class Config:
    env: str
    debug: bool

    secret_key: str
    database_url: str

    redis_durable_url: str
    redis_cache_url: str

    openrouter_api_key: str


    jwt_current_kid: str
    jwt_keys: dict[str, str]
    access_token_ttl: timedelta
    refresh_token_ttl: timedelta
    refresh_absolute_cap: timedelta
    refresh_grace: timedelta

    password_min_length: int
    breach_check_enabled: bool
    login_lockout_threshold: int
    login_lockout_base_seconds: int

    rl_user_per_minute: int
    rl_device_per_hour: int
    rl_ip_per_hour: int
    rl_preauth_global_per_minute: int
    trusted_proxy_count: int

    timezone: str = "Asia/Kolkata"

    service_role: str = "all"

    cors_origins: list[str] = field(default_factory=list)
    admin_emails: list[str] = field(default_factory=list)


    frontend_url: str = "http://localhost:5173"
    google_client_id: str = ""
    mail_from: str = "noreply@example.com"
    mail_sender_name: str = "Gym App"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False

    slack_webhook_url: str = ""
    slack_alerts_enabled: bool = False
    alert_cause_analysis_enabled: bool = True
    alert_cause_model: str = "openai/gpt-4.1-mini"
    alert_dedup_seconds: int = 900
    alert_max_per_hour: int = 20
    app_version: str = ""
    gps_enabled: bool = False

    @property
    def is_production(self) -> bool:
        return self.env == "production"


def load_config() -> Config:
    env = _require("FLASK_ENV")
    if env not in _VALID_ENVS:
        raise ConfigError(
            f"FLASK_ENV={env!r} is not a recognized environment (expected one "
            f"of {sorted(_VALID_ENVS)}). Refusing to boot with an ambiguous "
            "environment, since it silently controls the entire production "
            "security posture (secrets, JWT signing key, debug exposure)."
        )
    is_prod = env == "production"
    if is_prod and not os.environ.get("GOOGLE_CLIENT_ID", "").strip():
        raise ConfigError("GOOGLE_CLIENT_ID is required in production: Google is the only sign-in method.")

    if is_prod:
        secret_key = _require("SECRET_KEY")
        if len(secret_key) < 32:
            raise ConfigError("SECRET_KEY must be at least 32 characters in production")
        _refuse_placeholder("SECRET_KEY", secret_key)
        database_url = _require("DATABASE_URL")
        if database_url.startswith("sqlite"):
            raise ConfigError("SQLite is not permitted in production")
        redis_durable = _require("REDIS_DURABLE_URL")
        redis_cache = _require("REDIS_CACHE_URL")
        jwt_current = _require("JWT_CURRENT_KID")
        jwt_secret = _require("JWT_KEY_CURRENT")
        if len(jwt_secret) < 32:
            raise ConfigError("JWT_KEY_CURRENT must be at least 32 characters in production")
        _refuse_placeholder("JWT_KEY_CURRENT", jwt_secret)
        openrouter_api_key = _optional("OPENROUTER_API_KEY", "")
    else:
        secret_key = _optional("SECRET_KEY", "dev-only-secret-do-not-use-in-production")
        database_url = _optional(
            "DATABASE_URL", "postgresql+psycopg://postgres:postgres@localhost:5432/gym_app"
        )
        redis_durable = _optional("REDIS_DURABLE_URL", "redis://localhost:6379/0")
        redis_cache = _optional("REDIS_CACHE_URL", "redis://localhost:6379/1")
        jwt_current = _optional("JWT_CURRENT_KID", "dev-1")
        jwt_secret = _optional("JWT_KEY_CURRENT", "dev-jwt-signing-key-not-for-production")
        openrouter_api_key = _optional("OPENROUTER_API_KEY", "")

    if redis_durable == redis_cache:
        raise ConfigError(
            "REDIS_DURABLE_URL and REDIS_CACHE_URL must not be the same value. "
            "The durable store (revocation denylist, rate limits) must never "
            "share an instance with the evictable cache (STRATEGY §6)."
        )

    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)

    keys = {jwt_current: jwt_secret}
    prev_kid = os.environ.get("JWT_PREVIOUS_KID", "").strip()
    prev_key = os.environ.get("JWT_KEY_PREVIOUS", "").strip()
    if bool(prev_kid) != bool(prev_key):
        raise ConfigError(
            "JWT_PREVIOUS_KID and JWT_KEY_PREVIOUS must be set together "
            "(key rotation needs both halves, or neither)."
        )
    if prev_kid and prev_key:
        if is_prod and len(prev_key) < 32:
            raise ConfigError("JWT_KEY_PREVIOUS must be at least 32 characters in production")
        if prev_kid == jwt_current:
            raise ConfigError("JWT_PREVIOUS_KID must differ from JWT_CURRENT_KID")
        keys[prev_kid] = prev_key

    service_role = _optional("SERVICE_ROLE", "all").strip().lower()
    if service_role not in {"all", "web", "chat"}:
        raise ConfigError(
            f"SERVICE_ROLE={service_role!r} is not recognized "
            "(expected one of: all, web, chat)."
        )

    return Config(
        env=env,
        debug=not is_prod,
        secret_key=secret_key,
        database_url=database_url,
        redis_durable_url=redis_durable,
        redis_cache_url=redis_cache,
        openrouter_api_key=openrouter_api_key,
        jwt_current_kid=jwt_current,
        jwt_keys=keys,
        access_token_ttl=timedelta(minutes=_int("ACCESS_TOKEN_TTL_MINUTES", 30)),
        refresh_token_ttl=timedelta(days=_int("REFRESH_TOKEN_TTL_DAYS", 3650)),
        refresh_absolute_cap=timedelta(days=_int("REFRESH_ABSOLUTE_CAP_DAYS", 3650)),
        refresh_grace=timedelta(seconds=_int("REFRESH_GRACE_SECONDS", 30)),
        password_min_length=_int("PASSWORD_MIN_LENGTH", 10),
        breach_check_enabled=_optional("BREACH_CHECK_ENABLED", "true").lower() == "true",
        login_lockout_threshold=_int("LOGIN_LOCKOUT_THRESHOLD", 5),
        login_lockout_base_seconds=_int("LOGIN_LOCKOUT_BASE_SECONDS", 30),
        rl_user_per_minute=_int("RL_USER_PER_MINUTE", 120),
        rl_device_per_hour=_int("RL_DEVICE_PER_HOUR", 60),
        rl_ip_per_hour=_int("RL_IP_PER_HOUR", 200),
        rl_preauth_global_per_minute=_int("RL_PREAUTH_GLOBAL_PER_MINUTE", 1200),
        # How many reverse proxies sit in front of the API and append to X-Forwarded-For (the address they saw is the
        # Nth entry from the right). 0 = ignore the header: the API is reached directly. Production assumes one proxy.
        trusted_proxy_count=_int("TRUSTED_PROXY_COUNT", 1 if is_prod else 0),
        cors_origins=_cors_origins(is_prod),
        admin_emails=[e.strip().lower() for e in _optional("ADMIN_EMAILS", "").split(",") if e.strip()],
        service_role=service_role,
        frontend_url=_optional("FRONTEND_URL", _optional("APP_BASE_URL", "http://localhost:5173")).rstrip("/"),
        google_client_id=_optional("GOOGLE_CLIENT_ID", "").strip(),
        mail_from=_optional("MAIL_FROM", _optional("SMTP_FROM", "noreply@example.com")),
        mail_sender_name=_optional("MAIL_SENDER_NAME", "Gym App"),
        smtp_host=_optional("SMTP_HOST", ""),
        smtp_port=_int("SMTP_PORT", 587),
        smtp_user=_optional("SMTP_USER", ""),
        smtp_password=_optional("SMTP_PASSWORD", ""),
        smtp_use_tls=_optional("SMTP_USE_TLS", "true").lower() == "true",
        smtp_use_ssl=_optional("SMTP_USE_SSL", "false").lower() == "true",
        slack_webhook_url=_optional("SLACK_WEBHOOK_URL", ""),
        slack_alerts_enabled=_optional("SLACK_ALERTS_ENABLED", "false").lower() == "true",
        alert_cause_analysis_enabled=_optional("ALERT_CAUSE_ANALYSIS_ENABLED", "true").lower() == "true",
        alert_cause_model=_optional("ALERT_CAUSE_MODEL", "openai/gpt-4.1-mini"),
        alert_dedup_seconds=_int("ALERT_DEDUP_SECONDS", 900),
        alert_max_per_hour=_int("ALERT_MAX_PER_HOUR", 20),
        app_version=_optional("RENDER_GIT_COMMIT", "")[:7],
        gps_enabled=_optional("GPS_ENABLED", "false").lower() == "true",
    )


PLACEHOLDER_MARKERS = ("change-me", "not-for-production", "dev-only", "dev-jwt", "do-not-use", "paste_", "your_", "example")


def _refuse_placeholder(name: str, value: str) -> None:
    """The example env file and the development defaults are public. A server that boots with one of them would sign
    logins with a key anyone can read, so production refuses them."""
    low = value.lower()
    if any(m in low for m in PLACEHOLDER_MARKERS):
        raise ConfigError(f"{name} looks like a placeholder from the example file. Generate a real random value for production.")


def _cors_origins(is_prod: bool) -> list[str]:
    default = "" if is_prod else "http://localhost:5173,http://127.0.0.1:5173"
    raw = os.environ.get("CORS_ORIGINS", default)
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    if is_prod and "*" in origins:
        raise ConfigError("CORS_ORIGINS=* is not allowed in production. List the web app's address, for example https://irontix.com")
    return origins
