from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from flask import Flask, g, request

from app.platform import redis_clients as rc

log = logging.getLogger(__name__)

BUCKETS_MS = (50, 100, 250, 500, 1000, 2500)
KEY_TTL_SECONDS = 7200
SKIP_PREFIXES = ("/static/", "/healthz")


def minute_key(moment: datetime | None = None) -> str:
    moment = moment or datetime.now(timezone.utc)
    return "reqm:" + moment.strftime("%Y%m%d%H%M")


def record(client, key: str, status: int, ms: float) -> None:
    pipe = client.pipeline()
    pipe.hincrby(key, "n", 1)
    if status >= 500:
        pipe.hincrby(key, "e5", 1)
    elif status >= 400:
        pipe.hincrby(key, "e4", 1)
    pipe.hincrby(key, "ms", int(ms))
    index = next((i for i, edge in enumerate(BUCKETS_MS) if ms <= edge), len(BUCKETS_MS))
    pipe.hincrby(key, f"b{index}", 1)
    pipe.expire(key, KEY_TTL_SECONDS)
    pipe.execute()


def read(client, key: str) -> dict:
    raw = client.hgetall(key) or {}
    get = lambda name: int(raw.get(name, 0) or 0)
    counts = [get(f"b{i}") for i in range(len(BUCKETS_MS) + 1)]
    n = get("n")
    return {"count": n, "errors_4xx": get("e4"), "errors_5xx": get("e5"),
            "avg_ms": round(get("ms") / n, 1) if n else None, "p95_ms": p95_from_buckets(counts)}


def p95_from_buckets(counts: list[int]) -> int | None:
    total = sum(counts)
    if not total:
        return None
    target = total * 0.95
    running = 0
    for i, c in enumerate(counts):
        running += c
        if running >= target:
            return BUCKETS_MS[i] if i < len(BUCKETS_MS) else BUCKETS_MS[-1] * 2
    return BUCKETS_MS[-1] * 2


def init_app(app: Flask) -> None:
    @app.before_request
    def _start_timer():
        g._metrics_t0 = time.perf_counter()

    @app.after_request
    def _count_request(response):
        try:
            if request.path.startswith(SKIP_PREFIXES):
                return response
            started = getattr(g, "_metrics_t0", None)
            if started is not None:
                record(rc.cache(), minute_key(), response.status_code, (time.perf_counter() - started) * 1000)
        except Exception:
            log.debug("request metrics skipped", exc_info=True)
        return response
