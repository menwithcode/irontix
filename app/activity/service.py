"""GPS activities (run, walk, cycle). They count for the streak and appear in history, but they never change
plans, weights or the weekly check."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.activity.models import KINDS, GpsActivity
from app.platform.errors import NotFound, ValidationError

IST = timezone(timedelta(hours=5, minutes=30))
MAX_SPEED_MPS = {"walk": 4.0, "run": 10.0, "cycle": 25.0}      # average speed above this is not believable
MAX_POINTS_IN = 1500
KEEP_POINTS = 600
MIN_SECONDS = 60
MIN_METERS = 50
MAX_SECONDS = 24 * 3600
MAX_DISTANCE_M = 500_000
SOURCES = ("gps", "manual")
LATE_SAVE_DAYS = 14                                            # an activity can be saved up to two weeks late


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _num(d: dict, key: str, lo: float, hi: float) -> float:
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValidationError(f"{key} must be a number.")
    if not lo <= v <= hi:
        raise ValidationError(f"{key} is out of range.")
    return float(v)


def _time(d: dict, key: str) -> datetime:
    v = d.get(key)
    if not isinstance(v, str):
        raise ValidationError(f"{key} must be a date and time.")
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError(f"{key} must be a date and time.") from exc
    if t.tzinfo is None:
        raise ValidationError(f"{key} must include a time zone.")
    try:
        return t.astimezone(timezone.utc)
    except (OverflowError, ValueError) as exc:      # an extreme year plus an offset cannot be converted
        raise ValidationError("The start or end time looks wrong. Check your phone's date and time.") from exc


def _route(raw) -> list[list]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_POINTS_IN:
        raise ValidationError(f"route must be a list of at most {MAX_POINTS_IN} points.")
    out = []
    for p in raw:
        if (not isinstance(p, (list, tuple)) or len(p) != 3
                or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in p)):
            raise ValidationError("Every route point must be [latitude, longitude, seconds].")
        lat, lon, t = p
        if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= t <= MAX_SECONDS * 2):
            raise ValidationError("A route point is out of range.")
        out.append([round(float(lat), 6), round(float(lon), 6), int(t)])
    return out


def _thin(points: list[list], keep: int = KEEP_POINTS) -> list[list]:
    if len(points) <= keep:
        return points
    step = (len(points) - 1) / (keep - 1)
    return [points[round(i * step)] for i in range(keep)]


def activity_out(row: GpsActivity, with_route: bool = False) -> dict:
    speed = row.distance_m / row.moving_s if row.moving_s else 0.0
    out = {
        "id": row.id, "client_id": row.client_id, "kind": row.kind, "source": row.source,
        "started_at": row.started_at.isoformat(), "ended_at": row.ended_at.isoformat(),
        "logged_on": row.logged_on.isoformat(), "duration_s": row.duration_s, "moving_s": row.moving_s,
        "gap_s": row.gap_s, "distance_m": row.distance_m, "avg_speed_mps": round(speed, 3),
    }
    if with_route:
        out["route"] = row.route
    return out


def save_activity(session: Session, user_id: str, data: dict) -> tuple[dict, bool]:
    """Returns (activity, created). Sending the same client_id again returns the saved one (a safe retry)."""
    client_id = data.get("client_id")
    if not isinstance(client_id, str) or not 8 <= len(client_id) <= 64:
        raise ValidationError("client_id must be 8 to 64 characters.")
    existing = session.scalar(select(GpsActivity).where(
        GpsActivity.user_id == user_id, GpsActivity.client_id == client_id))
    if existing is not None:
        return activity_out(existing), False
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValidationError(f"kind must be one of {', '.join(KINDS)}.")
    source = data.get("source", "gps")
    if source not in SOURCES:
        raise ValidationError(f"source must be one of {', '.join(SOURCES)}.")
    started, ended = _time(data, "started_at"), _time(data, "ended_at")
    now = _now()
    if ended <= started:
        raise ValidationError("ended_at must be after started_at.")
    if ended > now + timedelta(minutes=5) or started < now - timedelta(days=LATE_SAVE_DAYS):
        raise ValidationError("That activity time is not valid.")
    elapsed = (ended - started).total_seconds()
    duration = int(_num(data, "duration_s", 0, MAX_SECONDS))
    moving = int(_num(data, "moving_s", 0, MAX_SECONDS))
    gap = int(_num(data, "gap_s", 0, MAX_SECONDS)) if "gap_s" in data else 0
    distance = int(round(_num(data, "distance_m", 0, MAX_DISTANCE_M)))
    if duration > elapsed + 5 or moving > duration or gap > duration:
        raise ValidationError("The times do not add up.")
    if distance < MIN_METERS:
        raise ValidationError("No distance was recorded. Enter the distance by hand to save it.")
    if duration < MIN_SECONDS:
        raise ValidationError("That activity is too short to save.")
    if source == "manual" and data.get("route"):
        raise ValidationError("An activity entered by hand cannot have a route.")
    if moving and distance / moving > MAX_SPEED_MPS[kind]:
        raise ValidationError(f"That looks too fast for a {kind}.")
    if not moving and distance > MIN_METERS:
        raise ValidationError("The times do not add up.")
    row = GpsActivity(
        user_id=user_id, client_id=client_id, kind=kind, source=source, started_at=started, ended_at=ended,
        logged_on=started.astimezone(IST).date(), duration_s=duration, moving_s=moving, gap_s=gap,
        distance_m=distance, route=_thin(_route(data.get("route"))))
    session.add(row)
    session.flush()
    return activity_out(row), True


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def list_activities(session: Session, user_id: str, days: int = 30) -> dict:
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
        raise ValidationError("days must be between 1 and 365.")
    since = datetime.now(IST).date() - timedelta(days=days)
    rows = session.scalars(select(GpsActivity).where(
        GpsActivity.user_id == user_id, GpsActivity.logged_on >= since)
        .order_by(GpsActivity.started_at.desc())).all()
    weeks: dict[date, dict] = {}
    for r in rows:
        w = weeks.setdefault(_week_start(r.logged_on), {"count": 0, "distance_m": 0, "duration_s": 0})
        w["count"] += 1
        w["distance_m"] += r.distance_m
        w["duration_s"] += r.duration_s
    return {
        "activities": [activity_out(r) for r in rows],
        "totals": {"count": len(rows), "distance_m": sum(r.distance_m for r in rows),
                   "duration_s": sum(r.duration_s for r in rows)},
        "weeks": [{"week_start": k.isoformat(), **v} for k, v in sorted(weeks.items(), reverse=True)],
    }


def _own(session: Session, user_id: str, activity_id: int) -> GpsActivity:
    row = session.get(GpsActivity, activity_id)
    if row is None or row.user_id != user_id:
        raise NotFound("Activity not found.")
    return row


def get_activity(session: Session, user_id: str, activity_id: int) -> dict:
    return activity_out(_own(session, user_id, activity_id), with_route=True)


def delete_activity(session: Session, user_id: str, activity_id: int) -> dict:
    session.delete(_own(session, user_id, activity_id))
    session.flush()
    return {"deleted": True}


def activity_days(session: Session, user_id: str, since: date) -> set[date]:
    return set(session.scalars(select(GpsActivity.logged_on).where(
        GpsActivity.user_id == user_id, GpsActivity.logged_on >= since)))


def activity_summaries(session: Session, user_id: str, since: date) -> list[dict]:
    """Totals only (no route): safe to show in history and to a coach or parent."""
    rows = session.execute(
        select(GpsActivity.id, GpsActivity.kind, GpsActivity.logged_on, GpsActivity.duration_s,
               GpsActivity.distance_m)
        .where(GpsActivity.user_id == user_id, GpsActivity.logged_on >= since)
        .order_by(GpsActivity.started_at)).all()
    return [{"id": i, "kind": k, "date": d.isoformat(), "duration_s": s, "distance_m": m} for i, k, d, s, m in rows]


def purge_user_activities(session: Session, user_id: str) -> None:
    session.execute(delete(GpsActivity).where(GpsActivity.user_id == user_id))


def usage(session: Session, days: int = 30) -> dict:
    """Counts only, for the admin portal. No routes and no places."""
    since = datetime.now(IST).date() - timedelta(days=days - 1)
    per_day = dict(session.execute(
        select(GpsActivity.logged_on, func.count()).where(GpsActivity.logged_on >= since)
        .group_by(GpsActivity.logged_on)).all())
    people = dict(session.execute(
        select(GpsActivity.logged_on, func.count(func.distinct(GpsActivity.user_id)))
        .where(GpsActivity.logged_on >= since).group_by(GpsActivity.logged_on)).all())
    by_kind = {k: {"count": 0, "avg_distance_m": 0} for k in KINDS}
    for kind, n, avg in session.execute(
            select(GpsActivity.kind, func.count(), func.coalesce(func.avg(GpsActivity.distance_m), 0))
            .where(GpsActivity.logged_on >= since).group_by(GpsActivity.kind)).all():
        by_kind[kind] = {"count": n, "avg_distance_m": int(avg)}
    total, users = session.execute(
        select(func.count(), func.count(func.distinct(GpsActivity.user_id)))
        .where(GpsActivity.logged_on >= since)).one()
    series = [{"date": (since + timedelta(days=i)).isoformat(),
               "activities": per_day.get(since + timedelta(days=i), 0),
               "people": people.get(since + timedelta(days=i), 0)} for i in range(days)]
    return {"days": days, "activities": total, "people": users, "by_kind": by_kind, "series": series}
