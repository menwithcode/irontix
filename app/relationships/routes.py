from __future__ import annotations

import logging

from flask import Blueprint, current_app, g, jsonify, request

from app.auth import tokens as tk
from app.gateway.middleware import enforce_preauth_rate_limits, require_auth
from app.platform.db import session_scope
from app.platform.errors import ValidationError
from app.relationships import service

log = logging.getLogger(__name__)

bp = Blueprint("relationships", __name__, url_prefix="/v1/relationships")


def _device_id() -> str:
    device = request.headers.get("X-Device-Id", "").strip()
    if not device:
        raise ValidationError("X-Device-Id header is required.")
    if len(device) > 128:
        raise ValidationError("X-Device-Id header is too long.")
    return device


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Expected a JSON object body.")
    return data


@bp.post("")
@require_auth
def create_invite():
    d = _body()
    relation_type = d.get("relation_type")
    if not isinstance(relation_type, str):
        raise ValidationError("relation_type is required.")
    name = d.get("name")
    if not isinstance(name, str):
        raise ValidationError("name is required.")
    profile = None
    if any(k in d for k in ("age", "level", "plan_code")):          # the person and the plan choices are saved together (all or nothing)
        profile = {"age": d.get("age"), "level": d.get("level"), "plan_code": d.get("plan_code")}
    with session_scope() as s:
        return jsonify(service.create_invite(s, g.user_id, relation_type, name, profile)), 201


@bp.get("")
@require_auth
def list_relationships():
    with session_scope() as s:
        return jsonify({"relationships": service.list_my_relationships(s, g.user_id)})


@bp.delete("")
@require_auth
def clear_revoked():
    with session_scope() as s:
        count = service.clear_revoked_relationships(s, g.user_id)
    return jsonify({"status": "cleared", "count": count})


@bp.post("/open")
def open_invite():
    enforce_preauth_rate_limits()
    d = _body()
    token = d.get("invite_token")
    if not isinstance(token, str) or not token.strip():
        raise ValidationError("invite_token is required.")
    cfg = current_app.config["APP_CONFIG"]
    with session_scope() as s:
        pair, user, row = service.open_invite(s, cfg, token.strip(), _device_id())
        return jsonify({
            "access_token": pair.access_token, "refresh_token": pair.refresh_token,
            "access_expires_at": pair.access_expires_at.isoformat(),
            "refresh_expires_at": pair.refresh_expires_at.isoformat(),
            "user_id": user.id, "relation_type": row.relation_type,
        })


@bp.delete("/<uid:relationship_id>")
@require_auth
def revoke(relationship_id: str):
    hard_delete = request.args.get("delete", "").lower() in ("true", "1")
    sign_out = request.args.get("sign_out", "").lower() in ("true", "1")
    with session_scope() as s:
        to_sign_out = service.revoke_relationship(
            s, g.user_id, relationship_id, hard_delete=hard_delete, sign_out=sign_out)
    signed_out = False
    if to_sign_out is not None:
        try:
            tk.set_tokens_valid_after(to_sign_out, current_app.config["APP_CONFIG"])
            signed_out = True
        except Exception:
            log.exception("could not end live access tokens for managed account %s", to_sign_out)
    return jsonify({"status": "revoked", "signed_out": signed_out})


@bp.post("/<uid:relationship_id>/pause")
@require_auth
def pause_service(relationship_id: str):
    with session_scope() as s:
        return jsonify(service.pause_service(s, g.user_id, relationship_id))


@bp.post("/<uid:relationship_id>/start")
@require_auth
def start_service(relationship_id: str):
    with session_scope() as s:
        return jsonify(service.start_service(s, g.user_id, relationship_id))


@bp.get("/<uid:relationship_id>/activity")
@require_auth
def activity(relationship_id: str):
    with session_scope() as s:
        return jsonify(service.get_managed_activity(s, g.user_id, relationship_id))


@bp.put("/<uid:relationship_id>/pending-profile")
@require_auth
def pending_profile(relationship_id: str):
    d = _body()
    with session_scope() as s:
        return jsonify(service.set_pending_profile(
            s, g.user_id, relationship_id, age=d.get("age"), level=d.get("level"), plan_code=d.get("plan_code")))
