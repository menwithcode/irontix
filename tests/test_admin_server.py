from datetime import datetime, timezone

import fakeredis

from app.admin import server
from app.platform import metrics
from app.platform import redis_clients as rc
from app.platform.db import session_scope


def test_p95_comes_from_the_bucket_counts():
    assert metrics.p95_from_buckets([0, 0, 0, 0, 0, 0, 0]) is None
    assert metrics.p95_from_buckets([100, 0, 0, 0, 0, 0, 0]) == 50
    assert metrics.p95_from_buckets([90, 0, 0, 10, 0, 0, 0]) == 500
    assert metrics.p95_from_buckets([0, 0, 0, 0, 0, 0, 10]) == 5000


def test_request_counters_are_recorded_and_read_back():
    client = fakeredis.FakeRedis(decode_responses=True)
    key = metrics.minute_key(datetime(2026, 11, 10, 12, 30, tzinfo=timezone.utc))
    assert key == "reqm:202611101230"
    for status, ms in ((200, 20), (200, 80), (404, 10), (500, 700)):
        metrics.record(client, key, status, ms)
    got = metrics.read(client, key)
    assert got["count"] == 4 and got["errors_4xx"] == 1 and got["errors_5xx"] == 1
    assert got["avg_ms"] == 202.5 and got["p95_ms"] == 1000
    assert metrics.read(client, "reqm:none")["count"] == 0


def test_every_real_request_is_counted_but_static_and_health_are_not(client):
    first = metrics.minute_key()
    base = metrics.read(rc.cache(), first)["count"]
    client.get("/healthz")
    client.get("/healthz")
    client.get("/v1/gym/meta", headers={"X-Device-Id": "metrics-test"})
    if metrics.minute_key() == first:
        assert metrics.read(rc.cache(), first)["count"] == base + 1


def test_thresholds_give_green_amber_red():
    levels = {f["key"]: f["level"] for f in server.findings({"mem_pct": 50, "swap_pct": 30, "cpu_pct": 95, "disk_pct": 79.9})}
    assert levels == {"mem_pct": 0, "swap_pct": 1, "cpu_pct": 2, "disk_pct": 0}
    red = [f for f in server.findings({"mem_pct": 92}) if f["level"] == 2][0]
    assert "more memory" in red["advice"]
    assert server.findings({"mem_pct": None}) == []


def test_verdict_says_upgrade_only_for_sustained_strain():
    calm = server.findings({"mem_pct": 40, "cpu_pct": 10})
    assert server.verdict(calm, [0] * 100)["state"] == "healthy"
    assert server.verdict(server.findings({"mem_pct": 85}), [0] * 100)["state"] == "busy"
    assert server.verdict(calm, [1] * 30 + [0] * 70)["state"] == "upgrade"
    assert server.verdict(calm, [2] * 10 + [0] * 90)["state"] == "upgrade"
    assert server.verdict(server.findings({"mem_pct": 95}), [])["state"] == "upgrade"
    d = server.verdict(server.findings({"mem_pct": 95}), [2] * 12 + [0] * 88)
    assert d["red_minutes"] == 12 and any("memory" in a.lower() for a in d["advice"])


def test_collecting_a_sample_stores_one_row_and_the_view_reports_it(client, admin):
    with session_scope() as s:
        row = server.collect_sample(s, cpu_interval=0.1)
        assert row.cpus >= 1 and 0 <= row.mem_pct <= 100
    d = client.get("/v1/admin/server?hours=1", headers=admin["headers"]).get_json()
    assert d["hours"] == 1
    assert d["now"]["cpus"] >= 1 and d["now"]["mem_total_mb"] > 0
    assert d["collector"]["recording"] is True and d["collector"]["samples_24h"] >= 1
    assert d["verdict"]["state"] in ("healthy", "busy", "upgrade")
    assert isinstance(d["findings"], list) and isinstance(d["series"], list) and d["series"]
    assert {"cpu_pct", "mem_pct", "swap_pct", "load5", "req_per_min", "p95_ms"} <= set(d["series"][0])
    assert d["now"]["top_processes"] and "name" in d["now"]["top_processes"][0]


def test_an_unknown_range_falls_back_to_six_hours(client, admin):
    assert client.get("/v1/admin/server?hours=7", headers=admin["headers"]).get_json()["hours"] == 6
