from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from app.gateway.middleware import enforce_public_read_rate_limits, require_auth
from app.gym import service
from app.platform.db import session_scope
from app.platform.errors import ValidationError

bp = Blueprint("gym", __name__, url_prefix="/v1/gym")


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValidationError("Expected a JSON object body.")
    return data


def _opt_str(d: dict, key: str) -> str | None:
    v = d.get(key)
    if v is None:
        return None
    if not isinstance(v, str):
        raise ValidationError(f"{key} must be text.")
    return v.strip() or None


def _curated_arg() -> bool | None:
    v = request.args.get("curated")
    if v is None or v == "":
        return None
    if v.lower() in ("true", "1"):
        return True
    if v.lower() in ("false", "0"):
        return False
    raise ValidationError("curated must be true or false.")


@bp.get("/meta")
def meta():
    enforce_public_read_rate_limits()
    return jsonify(service.meta())


@bp.post("/onboarding")
@require_auth
def onboarding():
    d = _body()
    with session_scope() as s:
        return jsonify(service.onboard(
            s, g.user_id, age=d.get("age"), level=_opt_str(d, "level"),
            plan_code=_opt_str(d, "plan_code"))), 201


@bp.get("/profile")
@require_auth
def get_profile():
    from app.relationships.service import is_managed_account
    with session_scope() as s:
        out = service.profile_out(service.get_profile(s, g.user_id))
        out["is_managed"] = is_managed_account(s, g.user_id)
        return jsonify(out)


@bp.put("/profile")
@require_auth
def put_profile():
    data = _body()
    with session_scope() as s:
        prof = service.set_profile(s, g.user_id, level=_opt_str(data, "level"), plan_code=_opt_str(data, "plan_code"),
                                   age=data.get("age"))
        return jsonify(service.profile_out(prof))


@bp.get("/today")
@require_auth
def today():
    with session_scope() as s:
        return jsonify(service.today_view(s, g.user_id))


@bp.get("/dashboard")
@require_auth
def dashboard():
    with session_scope() as s:
        return jsonify(service.dashboard(s, g.user_id))


@bp.get("/weekly")
@require_auth
def weekly():
    with session_scope() as s:
        return jsonify(service.weekly_reviews(s, g.user_id))


@bp.post("/pause")
@require_auth
def pause():
    d = request.get_json(silent=True) or {}
    with session_scope() as s:
        return jsonify(service.start_pause(s, g.user_id, d.get("reason") if isinstance(d, dict) else None)), 201


@bp.post("/recovery-week")
@require_auth
def recovery_week_start():
    with session_scope() as s:
        return jsonify(service.start_recovery_week(s, g.user_id)), 201


@bp.delete("/recovery-week")
@require_auth
def recovery_week_end():
    with session_scope() as s:
        return jsonify(service.end_recovery_week(s, g.user_id))


@bp.post("/resume")
@require_auth
def resume():
    with session_scope() as s:
        return jsonify(service.end_pause(s, g.user_id))


@bp.put("/plan/<int:entry_id>/lock")
@require_auth
def lock(entry_id: int):
    data = _body()
    with session_scope() as s:
        return jsonify(service.set_locked(s, g.user_id, entry_id, data.get("locked")))


@bp.post("/plan/<int:entry_id>/ack")
@require_auth
def ack(entry_id: int):
    with session_scope() as s:
        return jsonify(service.ack_note(s, g.user_id, entry_id))


@bp.get("/plan/<int:entry_id>/milestone")
@require_auth
def milestone(entry_id: int):
    with session_scope() as s:
        return jsonify(service.get_milestone(s, g.user_id, entry_id))


@bp.get("/records")
@require_auth
def records():
    with session_scope() as s:
        return jsonify({"records": service.personal_records(s, g.user_id, limit=500)})


@bp.get("/analysis")
@require_auth
def analysis():
    with session_scope() as s:
        return jsonify(service.analysis(s, g.user_id))


@bp.get("/water")
@require_auth
def water():
    with session_scope() as s:
        return jsonify(service.get_water(s, g.user_id))


@bp.put("/water")
@require_auth
def set_water():
    d = _body()
    with session_scope() as s:
        return jsonify(service.set_water(s, g.user_id, d.get("glasses")))


@bp.get("/streak")
@require_auth
def streak():
    with session_scope() as s:
        return jsonify(service.streak(s, g.user_id))


@bp.get("/history")
@require_auth
def history():
    with session_scope() as s:
        return jsonify(service.history(s, g.user_id, days=request.args.get("days")))


@bp.get("/recovery")
@require_auth
def recovery_list():
    return jsonify({"items": service.list_recovery(request.args.get("muscle_group") or None,
                                                   request.args.get("category") or None)})


@bp.post("/recovery")
@require_auth
def recovery_log():
    d = request.get_json(silent=True) or {}
    if not isinstance(d, dict):
        raise ValidationError("Expected a JSON object body.")
    with session_scope() as s:
        return jsonify(service.log_recovery(s, g.user_id, d.get("exercise_ids"), d.get("cover"))), 201


@bp.get("/exercises")
@require_auth
def search():
    a = request.args
    with session_scope() as s:
        return jsonify(service.search_exercises(
            s, q=a.get("q", ""), category=a.get("category") or None, muscle_group=a.get("muscle_group") or None,
            level=a.get("level") or None, equipment=a.get("equipment") or None, curated=_curated_arg(),
            limit=a.get("limit"), offset=a.get("offset")))


@bp.get("/exercises/<exercise_id>")
@require_auth
def exercise_detail(exercise_id: str):
    with session_scope() as s:
        return jsonify(service.get_exercise(s, exercise_id))


@bp.post("/plan/generate")
@require_auth
def generate():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        raise ValidationError("Expected a JSON object body.")
    with session_scope() as s:
        return jsonify(service.generate_plan(s, g.user_id, level=_opt_str(data, "level"),
                                             plan_code=_opt_str(data, "plan_code"))), 201


@bp.get("/plan")
@require_auth
def plan():
    with session_scope() as s:
        return jsonify(service.get_plan(s, g.user_id))


@bp.get("/plan/<int:entry_id>/alternatives")
@require_auth
def alternatives(entry_id: int):
    a = request.args
    with session_scope() as s:
        return jsonify(service.alternatives(
            s, g.user_id, entry_id, q=a.get("q", ""), level=a.get("level") or None,
            equipment=a.get("equipment") or None, curated=_curated_arg(),
            limit=a.get("limit"), offset=a.get("offset")))


@bp.post("/plan/<int:entry_id>/swap")
@require_auth
def swap(entry_id: int):
    new_id = _opt_str(_body(), "exercise_id")
    if not new_id:
        raise ValidationError("exercise_id is required.")
    with session_scope() as s:
        return jsonify(service.swap_exercise(s, g.user_id, entry_id, new_id))


@bp.post("/plan/<int:entry_id>/log")
@require_auth
def log(entry_id: int):
    data = _body()
    with session_scope() as s:
        return jsonify(service.log_sets(s, g.user_id, entry_id, data.get("sets"), confirmed=data.get("confirmed") is True))


@bp.put("/plan/<int:entry_id>/log")
@require_auth
def edit_log(entry_id: int):
    data = _body()
    with session_scope() as s:
        return jsonify(service.replace_today_sets(s, g.user_id, entry_id, data.get("sets"), confirmed=data.get("confirmed") is True))


@bp.post("/plan/<int:entry_id>/continue")
@require_auth
def keep_going(entry_id: int):
    with session_scope() as s:
        return jsonify(service.continue_past_ceiling(s, g.user_id, entry_id))
