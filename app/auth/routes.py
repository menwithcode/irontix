from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.auth import google as google_auth
from app.auth import service
from app.gateway.middleware import enforce_preauth_rate_limits, require_auth
from app.platform.db import session_scope
from app.platform.errors import NotFound, ValidationError

bp = Blueprint("auth", __name__, url_prefix="/v1/auth")


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Expected a JSON object body.")
    return data


def _str_field(d: dict, key: str, default: str = "") -> str:
    value = d.get(key, default)
    return value if isinstance(value, str) else default


def _device_id() -> str:
    device = request.headers.get("X-Device-Id", "").strip()
    if not device:
        raise ValidationError("X-Device-Id header is required.")
    if len(device) > 128:
        raise ValidationError("X-Device-Id header is too long.")
    return device


def _pair_response(pair, *, status: int = 200, **extra):
    body = {
        "access_token": pair.access_token,
        "refresh_token": pair.refresh_token,
        "access_expires_at": pair.access_expires_at.isoformat(),
        "refresh_expires_at": pair.refresh_expires_at.isoformat(),
    }
    body.update(extra)
    return jsonify(body), status


@bp.post("/google")
def google_sign_in():
    enforce_preauth_rate_limits()
    data = _body()
    cfg = current_app.config["APP_CONFIG"]
    if not cfg.google_client_id:
        raise NotFound("Google sign-in is not enabled.")
    info = google_auth.verify_google_id_token(_str_field(data, "credential"), cfg.google_client_id)
    with session_scope() as session:
        user, pair, is_new = service.google_login(session, cfg, info, _device_id())
        return _pair_response(pair, status=201 if is_new else 200,
                              user_id=user.id, email=user.email, is_new_user=is_new)


@bp.post("/refresh")
def refresh():
    enforce_preauth_rate_limits()
    data = _body()
    raw = data.get("refresh_token")
    if not isinstance(raw, str) or not raw.strip():
        raise ValidationError("refresh_token is required.")
    raw = raw.strip()
    cfg = current_app.config["APP_CONFIG"]
    with session_scope() as session:
        _, pair = service.refresh(session, cfg, raw, _device_id())
        return _pair_response(pair)


@bp.post("/logout")
@require_auth
def logout():
    data = request.get_json(silent=True) or {}
    raw_refresh = data.get("refresh_token")
    if raw_refresh is not None and not isinstance(raw_refresh, str):
        raise ValidationError("refresh_token must be a string.")
    with session_scope() as session:
        service.logout(session, g.access_claims, raw_refresh, _device_id())
    return jsonify({"status": "signed_out"})


@bp.post("/logout-all")
@require_auth
def logout_all():
    cfg = current_app.config["APP_CONFIG"]
    with session_scope() as session:
        n = service.logout_all(session, cfg, g.access_claims)
    return jsonify({"status": "signed_out_everywhere", "sessions_ended": n})


account_bp = Blueprint("account", __name__, url_prefix="/v1")


@account_bp.delete("/account")
@require_auth
def delete_account():
    data = _body()
    cfg = current_app.config["APP_CONFIG"]
    with session_scope() as session:
        service.delete_account(session, cfg, g.user_id, confirm=_str_field(data, "confirm"))
    return jsonify({"status": "deletion_scheduled"})
