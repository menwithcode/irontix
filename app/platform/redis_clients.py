from __future__ import annotations

import redis

_durable: redis.Redis | None = None
_cache: redis.Redis | None = None


def init_redis(durable_url: str, cache_url: str, *, allow_fallback: bool = False) -> None:
    global _durable, _cache

    def _connect(url: str, label: str) -> redis.Redis:
        client = redis.Redis.from_url(url, decode_responses=True)
        try:
            client.ping()
            return client
        except redis.RedisError:
            if not allow_fallback:
                raise
            import logging
            import fakeredis
            logging.getLogger(__name__).warning(
                "Redis unavailable at %s — using an IN-MEMORY fake for %s. "
                "Development only; data is lost on restart and not shared "
                "between processes.", url, label,
            )
            return fakeredis.FakeRedis(decode_responses=True)

    _durable = _connect(durable_url, "durable")
    _cache = _connect(cache_url, "cache")


def durable() -> redis.Redis:
    if _durable is None:
        raise RuntimeError("init_redis() must be called before durable()")
    return _durable


def cache() -> redis.Redis:
    if _cache is None:
        raise RuntimeError("init_redis() must be called before cache()")
    return _cache


def key_revoked_jwt(jti: str) -> str:
    return f"revoked:jwt:{jti}"


def key_tokens_valid_after(user_id: str) -> str:
    return f"user:{user_id}:tokens_valid_after"


def key_rl_user(user_id: str) -> str:
    return f"rl:user:{user_id}"


def key_rl_device(device_id: str) -> str:
    return f"rl:device:{device_id}"


def key_rl_ip(ip: str) -> str:
    return f"rl:ip:{ip}"


def key_login_failures(user_id: str) -> str:
    return f"login:fail:{user_id}"


def key_login_failures_by_email(email: str) -> str:
    return f"login:fail:email:{email}"


