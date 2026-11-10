from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psutil
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.admin.models import ServerMetric
from app.platform import metrics
from app.platform import redis_clients as rc

LEVEL_NAME = {0: "green", 1: "amber", 2: "red"}

CHECKS = (
    ("mem_pct", "Memory", 80, 90, "%", "Move to a server with more memory (for example 2 GB or 4 GB)."),
    ("swap_pct", "Swap in use", 25, 60, "%", "The server is running out of memory and using the disk instead. Move to a server with more memory."),
    ("cpu_pct", "CPU", 70, 85, "%", "Move to a server with more CPU cores or a faster CPU."),
    ("load_per_cpu", "Load per core", 0.8, 1.5, "", "Work is queueing for the CPU. Move to a server with more CPU cores."),
    ("disk_pct", "Disk", 80, 90, "%", "Make the disk bigger, or delete old backups and logs."),
    ("db_pct", "Database connections", 70, 90, "%", "The database is close to its connection limit. Check for slow requests before adding connections."),
    ("p95_ms", "Slowest 5% of requests", 500, 1500, " ms", "Pages are getting slow. Check Reliability for the slow endpoint, then consider a bigger server."),
    ("err_pct", "Server errors", 1, 5, "%", "Some requests are failing. Open Reliability to see which."),
)


def host_snapshot(cpu_interval: float = 0.3) -> dict:
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    disk = psutil.disk_usage(Path(os.getcwd()).anchor or "/")
    cpus = psutil.cpu_count() or 1
    load = psutil.getloadavg()
    return {
        "cpus": cpus,
        "cpu_pct": round(psutil.cpu_percent(interval=cpu_interval), 1),
        "mem_pct": round(vm.percent, 1), "mem_used_mb": round(vm.used / 1e6), "mem_total_mb": round(vm.total / 1e6),
        "swap_pct": round(swap.percent, 1), "swap_total_mb": round(swap.total / 1e6),
        "disk_pct": round(disk.percent, 1), "disk_used_gb": round(disk.used / 1e9, 1), "disk_total_gb": round(disk.total / 1e9, 1),
        "load1": round(load[0], 2), "load5": round(load[1], 2), "load15": round(load[2], 2),
        "load_per_cpu": round(load[1] / cpus, 2),
        "uptime_hours": round((datetime.now().timestamp() - psutil.boot_time()) / 3600, 1),
    }


def top_processes(limit: int = 6) -> list[dict]:
    totals: dict[str, int] = defaultdict(int)
    counts: dict[str, int] = defaultdict(int)
    for proc in psutil.process_iter(["name", "memory_info"]):
        try:
            info = proc.info
            totals[info["name"] or "?"] += info["memory_info"].rss
            counts[info["name"] or "?"] += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied, AttributeError):
            continue
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])[:limit]
    return [{"name": n, "memory_mb": round(b / 1e6), "processes": counts[n]} for n, b in ranked]


def db_stats(session: Session) -> dict:
    try:
        used = int(session.scalar(text("select count(*) from pg_stat_activity where datname = current_database()")) or 0)
        limit = int(session.scalar(text("show max_connections")) or 0)
    except Exception:
        return {"db_conns": None, "db_max": None}
    return {"db_conns": used, "db_max": limit}


def redis_stats() -> dict:
    out = {}
    for label, getter in (("durable", rc.durable), ("cache", rc.cache)):
        try:
            out[label] = round(getter().info("memory")["used_memory"] / 1e6, 1)
        except Exception:
            out[label] = None
    return out


def _previous_minute() -> dict:
    return metrics.read(rc.cache(), metrics.minute_key(datetime.now(timezone.utc) - timedelta(minutes=1)))


def collect_sample(session: Session, cpu_interval: float = 1.0) -> ServerMetric:
    snap, db, red, req = host_snapshot(cpu_interval), db_stats(session), redis_stats(), _previous_minute()
    row = ServerMetric(
        cpus=snap["cpus"], cpu_pct=snap["cpu_pct"], mem_pct=snap["mem_pct"], mem_used_mb=snap["mem_used_mb"], swap_pct=snap["swap_pct"],
        disk_pct=snap["disk_pct"], load1=snap["load1"], load5=snap["load5"], db_conns=db["db_conns"], db_max=db["db_max"],
        redis_mb=(red["durable"] or 0) + (red["cache"] or 0), req_count=req["count"], req_4xx=req["errors_4xx"], req_5xx=req["errors_5xx"],
        avg_ms=req["avg_ms"], p95_ms=req["p95_ms"])
    session.add(row)
    session.flush()
    return row


def ensure_recent_sample(session: Session, max_age_seconds: int = 90) -> None:
    last = session.scalar(select(func.max(ServerMetric.ts)))
    if last is None or (datetime.now(timezone.utc) - last).total_seconds() > max_age_seconds:
        collect_sample(session, cpu_interval=0.3)


def prune(session: Session, days: int = 14) -> int:
    return session.execute(delete(ServerMetric).where(ServerMetric.ts < datetime.now(timezone.utc) - timedelta(days=days))).rowcount


def findings(values: dict) -> list[dict]:
    out = []
    for key, label, amber, red, unit, advice in CHECKS:
        v = values.get(key)
        if v is None:
            continue
        level = 2 if v >= red else 1 if v >= amber else 0
        out.append({"key": key, "label": label, "value": v, "unit": unit, "level": level, "status": LEVEL_NAME[level],
                    "amber_at": amber, "red_at": red, "advice": advice if level else ""})
    return out


def values_of(row: ServerMetric) -> dict:
    cpus = row.cpus or 1
    err = (row.req_5xx / row.req_count * 100) if row.req_count and row.req_count >= 20 else None
    return {"cpu_pct": row.cpu_pct, "mem_pct": row.mem_pct, "swap_pct": row.swap_pct, "disk_pct": row.disk_pct,
            "load_per_cpu": round((row.load5 or 0) / cpus, 2), "p95_ms": row.p95_ms, "err_pct": round(err, 2) if err is not None else None,
            "db_pct": round(row.db_conns / row.db_max * 100, 1) if row.db_conns and row.db_max else None}


def verdict(live_findings: list[dict], history_levels: list[int]) -> dict:
    live_level = max([f["level"] for f in live_findings] or [0])
    n = len(history_levels)
    busy_share = sum(1 for lv in history_levels if lv >= 1) / n if n else 0.0
    red_minutes = sum(1 for lv in history_levels if lv == 2)
    if red_minutes >= 10 or busy_share >= 0.25 or (live_level == 2 and n == 0):
        state = "upgrade"
    elif live_level >= 1 or busy_share >= 0.05:
        state = "busy"
    else:
        state = "healthy"
    reasons = [f"{f['label']} is {f['value']}{f['unit']} (warning at {f['amber_at']}{f['unit']}, danger at {f['red_at']}{f['unit']})." for f in live_findings if f["level"]]
    if n >= 30:
        reasons.append(f"In the last 24 hours the server was under strain {round(busy_share * 100)}% of the time, and in danger for {red_minutes} minutes.")
    advice = []
    for f in live_findings:
        if f["level"] and f["advice"] not in advice:
            advice.append(f["advice"])
    return {"state": state, "live_level": live_level, "busy_share_pct": round(busy_share * 100, 1), "red_minutes": red_minutes,
            "reasons": reasons, "advice": advice, "history_samples": n}


def downsample(rows: list[ServerMetric], max_points: int = 240) -> list[dict]:
    if not rows:
        return []
    step = max(1, -(-len(rows) // max_points))
    out = []
    for i in range(0, len(rows), step):
        chunk = rows[i:i + step]
        avg = lambda f: round(sum(getattr(r, f) or 0 for r in chunk) / len(chunk), 1)
        p95s = [r.p95_ms for r in chunk if r.p95_ms]
        out.append({"ts": chunk[-1].ts.isoformat(), "cpu_pct": avg("cpu_pct"), "mem_pct": avg("mem_pct"), "swap_pct": avg("swap_pct"),
                    "load5": avg("load5"), "db_conns": avg("db_conns"), "req_per_min": avg("req_count"),
                    "errors_5xx": sum(r.req_5xx or 0 for r in chunk), "p95_ms": max(p95s) if p95s else None})
    return out


def quick_state(session: Session) -> str | None:
    ensure_recent_sample(session)
    rows = session.scalars(select(ServerMetric).where(ServerMetric.ts >= datetime.now(timezone.utc) - timedelta(hours=24)).order_by(ServerMetric.ts)).all()
    if not rows:
        return None
    history = [max([f["level"] for f in findings(values_of(r))] or [0]) for r in rows]
    return verdict(findings(values_of(rows[-1])), history)["state"]


def server_view(session: Session, hours: int = 6) -> dict:
    hours = hours if hours in (1, 6, 24) else 6
    ensure_recent_sample(session)
    now = datetime.now(timezone.utc)
    rows = session.scalars(select(ServerMetric).where(ServerMetric.ts >= now - timedelta(hours=24)).order_by(ServerMetric.ts)).all()
    window = [r for r in rows if r.ts >= now - timedelta(hours=hours)]
    snap = host_snapshot(0.3)
    db = db_stats(session)
    recent = [r for r in rows if r.ts >= now - timedelta(minutes=15)]
    req_recent = sum(r.req_count or 0 for r in recent)
    err_recent = sum(r.req_5xx or 0 for r in recent)
    last5 = [r for r in rows if r.ts >= now - timedelta(minutes=5)]
    live_values = {
        **{k: snap[k] for k in ("cpu_pct", "mem_pct", "swap_pct", "disk_pct", "load_per_cpu")},
        "db_pct": round(db["db_conns"] / db["db_max"] * 100, 1) if db["db_conns"] is not None and db["db_max"] else None,
        "p95_ms": max((r.p95_ms for r in last5 if r.p95_ms), default=None),
        "err_pct": round(err_recent / req_recent * 100, 2) if req_recent >= 20 else None,
    }
    live_findings = findings(live_values)
    history_levels = [max([f["level"] for f in findings(values_of(r))] or [0]) for r in rows]
    last = rows[-1].ts if rows else None
    peaks = {"cpu_pct": max([r.cpu_pct or 0 for r in rows] or [0]), "mem_pct": max([r.mem_pct or 0 for r in rows] or [0]),
             "p95_ms": max([r.p95_ms or 0 for r in rows] or [0]), "req_per_min": max([r.req_count or 0 for r in rows] or [0])}
    return {
        "hours": hours,
        "now": {**snap, **db, "redis_mb": redis_stats(), "top_processes": top_processes()},
        "findings": live_findings,
        "verdict": verdict(live_findings, history_levels),
        "series": downsample(window),
        "peaks_24h": peaks,
        "collector": {"last_sample": last.isoformat() if last else None,
                      "recording": bool(last and (now - last).total_seconds() < 180), "samples_24h": len(rows)},
    }
