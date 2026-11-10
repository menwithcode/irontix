from __future__ import annotations

from flask import Blueprint, jsonify, request

from app.gateway.middleware import require_auth
from app.platform.errors import ValidationError

bp = Blueprint("chat", __name__, url_prefix="/v1/chat")

MAX_MESSAGE_LENGTH = 1000
PLACEHOLDER_REPLY = "The gym coach chat is coming soon. For now, use your plan to log sets, swap exercises and track your streak."


@bp.post("")
@require_auth
def chat():
    data = request.get_json(silent=True)
    message = data.get("message") if isinstance(data, dict) else None
    if not isinstance(message, str) or not message.strip():
        raise ValidationError("message is required.")
    if len(message) > MAX_MESSAGE_LENGTH:
        raise ValidationError(f"message must be {MAX_MESSAGE_LENGTH} characters or fewer.")
    return jsonify({"reply": PLACEHOLDER_REPLY, "actions": []})
