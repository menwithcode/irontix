from __future__ import annotations

import functools
from typing import Callable

from flask import current_app, g, request

from app.auth import tokens as tk
from app.platform import redis_clients as rc
from app.platform.errors import Forbidden, RateLimited, Unauthorized


def _client_ip() -> str:
    fwd = request.headers.get("X-Forwarded-For", "")
    if fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.remote_addr or "unknown"


def _device_id() -> str:
    header = request.headers.get("X-Device-Id", "").strip()
    if header:
        return header
    return f"no-device:{_client_ip()}"


def _incr_window(key: str, limit: int, window_seconds: int) -> None:
    r = rc.durable()
    pipe = r.pipeline()
    pipe.incr(key)
    pipe.ttl(key)
    count, ttl = pipe.execute()
    if ttl is None or ttl < 0:
        r.expire(key, window_seconds)
        ttl = window_seconds
    if count > limit:
        raise RateLimited(
            "Too many requests. Please slow down.",
            retry_after=max(int(ttl), 1),
        )


def enforce_preauth_rate_limits() -> None:
    cfg = current_app.config["APP_CONFIG"]
    _incr_window(rc.key_rl_device(_device_id()), cfg.rl_device_per_hour, 3600)
    _incr_window(rc.key_rl_ip(_client_ip()), cfg.rl_ip_per_hour, 3600)


def enforce_public_read_rate_limits() -> None:
    cfg = current_app.config["APP_CONFIG"]
    _incr_window(f"rl:device:ref:{_device_id()}", cfg.rl_device_per_hour, 3600)
    _incr_window(f"rl:ip:ref:{_client_ip()}", cfg.rl_ip_per_hour, 3600)


def enforce_user_rate_limit(user_id: str) -> None:
    cfg = current_app.config["APP_CONFIG"]
    _incr_window(rc.key_rl_user(user_id), cfg.rl_user_per_minute, 60)


def require_auth(fn: Callable) -> Callable:
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise Unauthorized("Missing bearer token")
        raw = header[7:].strip()

        cfg = current_app.config["APP_CONFIG"]
        claims = tk.decode_access_token(cfg, raw)
        tk.assert_not_revoked(claims)

        g.user_id = claims["sub"]
        g.access_claims = claims
        g.device_id = _device_id()

        enforce_user_rate_limit(g.user_id)
        return fn(*args, **kwargs)

    return wrapper


def require_staff(fn: Callable) -> Callable:
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        from app.auth.models import User
        from app.platform.db import session_scope

        with session_scope() as session:
            user = session.get(User, g.user_id)
            if user is None or not user.is_staff:
                raise Forbidden("Staff access required.")
        return fn(*args, **kwargs)

    return wrapper
