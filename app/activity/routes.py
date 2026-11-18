from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.activity import service
from app.gateway.middleware import require_auth
from app.platform.db import session_scope
from app.platform.errors import NotFound, ValidationError

bp = Blueprint("activity", __name__, url_prefix="/v1/activity")


@bp.before_request
def _switch():
    """GPS is released with a switch (GPS_ENABLED). While it is off the feature does not exist."""
    if not current_app.config["APP_CONFIG"].gps_enabled:
        raise NotFound("Not available.")


@bp.post("")
@require_auth
def save():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Expected a JSON object body.")
    with session_scope() as s:
        out, created = service.save_activity(s, g.user_id, data)
        if created:
            from datetime import date
            from app.gym import rest_credits
            credit = rest_credits.on_activity_saved(s, g.user_id, out["kind"], date.fromisoformat(out["logged_on"]), out["moving_s"], out["distance_m"])
            if credit:
                out["rest_credit"] = credit
    return jsonify(out), 201 if created else 200


@bp.get("")
@require_auth
def listing():
    days = request.args.get("days", "30")
    try:
        days = int(days)
    except ValueError as exc:
        raise ValidationError("days must be a number.") from exc
    with session_scope() as s:
        return jsonify(service.list_activities(s, g.user_id, days))


@bp.get("/<int:activity_id>")
@require_auth
def detail(activity_id: int):
    with session_scope() as s:
        return jsonify(service.get_activity(s, g.user_id, activity_id))


@bp.delete("/<int:activity_id>")
@require_auth
def remove(activity_id: int):
    with session_scope() as s:
        row = service._own(s, g.user_id, activity_id)
        day, kind = row.logged_on, row.kind
        from sqlalchemy import func, select
        from app.activity.models import GpsActivity
        first_walk_at = s.scalar(select(func.min(GpsActivity.created_at)).where(
            GpsActivity.user_id == g.user_id, GpsActivity.logged_on == day, GpsActivity.kind == "walk"))
        out = service.delete_activity(s, g.user_id, activity_id)
        from app.gym import rest_credits
        rest_credits.on_activity_deleted(s, g.user_id, day, kind, first_walk_at)
        return jsonify(out)
