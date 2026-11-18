from __future__ import annotations

import functools

from flask import Blueprint, current_app, g, jsonify, request

from app.activity import service as activity_service
from app.admin import server as server_service
from app.admin import service
from app.auth.models import User
from app.gateway.middleware import require_auth
from app.platform.db import session_scope
from app.platform.errors import Forbidden, NotFound

bp = Blueprint("admin", __name__, url_prefix="/v1/admin")


def require_admin(fn):
    @functools.wraps(fn)
    @require_auth
    def wrapper(*args, **kwargs):
        cfg = current_app.config["APP_CONFIG"]
        with session_scope() as session:
            user = session.get(User, g.user_id)
            allowed = (user is not None and user.is_active and bool(user.email_verified_at)
                       and user.email.strip().lower() in cfg.admin_emails)
            if not allowed:
                raise Forbidden("Not available.")
            service.audit(session, g.user_id, request.endpoint.rsplit(".", 1)[-1],
                          {k: v for k, v in request.args.items()}, request.remote_addr)
        return fn(*args, **kwargs)

    return wrapper


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(request.args.get(name, default))))
    except (TypeError, ValueError):
        return default


@bp.get("/me")
@require_admin
def me():
    return jsonify({"admin": True})


@bp.get("/overview")
@require_admin
def overview():
    with session_scope() as s:
        return jsonify(service.overview(s, _int("days", 30, 7, 365)))


@bp.get("/timeseries")
@require_admin
def timeseries():
    with session_scope() as s:
        return jsonify(service.timeseries(s, _int("days", 30, 7, 365)))


@bp.get("/progress")
@require_admin
def progress():
    with session_scope() as s:
        return jsonify(service.progress(s))


@bp.get("/levels")
@require_admin
def levels():
    with session_scope() as s:
        return jsonify(service.levels(s))


@bp.get("/weekly-engine")
@require_admin
def weekly_engine():
    with session_scope() as s:
        return jsonify(service.weekly_engine(s))


@bp.get("/invites")
@require_admin
def invites():
    with session_scope() as s:
        return jsonify(service.invites(s))


@bp.get("/users")
@require_admin
def users():
    with session_scope() as s:
        return jsonify(service.users(s, q=request.args.get("q", ""), level=request.args.get("level", ""),
                                     plan=request.args.get("plan", ""), source=request.args.get("source", ""),
                                     page=_int("page", 1, 1, 10000)))


@bp.get("/users/<uid:user_id>/reveal")
@require_admin
def reveal(user_id: str):
    with session_scope() as s:
        email = service.reveal_email(s, user_id)
        if email is None:
            raise NotFound("No such user.")
        service.audit(s, g.user_id, "reveal_email", {"user_id": user_id}, request.remote_addr)
        return jsonify({"email": email})


@bp.get("/errors")
@require_admin
def errors():
    with session_scope() as s:
        return jsonify(service.errors(s, _int("days", 14, 1, 90)))


@bp.get("/server")
@require_admin
def server():
    with session_scope() as s:
        return jsonify(server_service.server_view(s, _int("hours", 6, 1, 24)))


@bp.get("/gps")
@require_admin
def gps():
    """GPS usage as counts only. Routes and places are never shown here."""
    with session_scope() as s:
        return jsonify(activity_service.usage(s, _int("days", 30, 7, 90)))


@bp.get("/health")
@require_admin
def health():
    with session_scope() as s:
        return jsonify(service.health(s))
