from __future__ import annotations

import logging
import os
import uuid

from flask import Flask, g, jsonify, request
from flask_cors import CORS

from app.platform import redis_clients as rc
from app.platform.config import load_config
from app.platform.db import init_engine
from app.platform.converters import DbIntConverter, UuidStrConverter
from app.platform.errors import register_error_handlers


def create_app() -> Flask:
    cfg = load_config()

    app = Flask(__name__)
    app.url_map.converters["uid"] = UuidStrConverter
    app.url_map.converters["int"] = DbIntConverter
    app.config["APP_CONFIG"] = cfg
    app.config["SECRET_KEY"] = cfg.secret_key
    app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

    if cfg.cors_origins:
        CORS(app, origins=cfg.cors_origins, supports_credentials=False)

    logging.basicConfig(
        level=logging.INFO if cfg.is_production else logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    init_engine(cfg.database_url, echo=False)
    rc.init_redis(
        cfg.redis_durable_url, cfg.redis_cache_url,
        allow_fallback=not cfg.is_production,
    )

    register_error_handlers(app)
    from app.platform import metrics as request_metrics
    request_metrics.init_app(app)

    @app.before_request
    def _assign_request_id():
        g.request_id = request.headers.get("X-Request-Id") or f"req-{uuid.uuid4().hex[:12]}"

    @app.before_request
    def _refuse_null_characters():
        """PostgreSQL cannot store a NUL character in text, so one in the address, the query or the JSON body would end
        in a 500. Refuse it up front with a normal 422 (refused, not cleaned: stripping could change which value matches)."""
        from app.platform.errors import ValidationError
        bad = "\x00" in request.path or any("\x00" in k or "\x00" in v for k, v in request.args.items(multi=True))
        if not bad and request.content_length:
            raw = request.get_data(cache=True)
            if b"\x00" in raw or b"\u0000" in raw.lower():           # cheap test first; only then parse
                try:
                    data = request.get_json(silent=True)
                except RecursionError:
                    data = None
                stack = [data]
                while stack and not bad:
                    x = stack.pop()
                    if isinstance(x, str):
                        bad = "\x00" in x
                    elif isinstance(x, dict):
                        for k, v in x.items():
                            if isinstance(k, str) and "\x00" in k:
                                bad = True
                                break
                            stack.append(v)
                    elif isinstance(x, list):
                        stack.extend(x)
        if bad:
            raise ValidationError("Text can't contain a null character.")

    @app.after_request
    def _echo_request_id(response):
        response.headers["X-Request-Id"] = getattr(g, "request_id", "")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.path.startswith("/static/"):
            if response.status_code in (200, 304):
                response.headers["Cache-Control"] = "public, max-age=2592000"
        else:
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if cfg.is_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.headers.get("Authorization"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    if cfg.service_role in ("all", "web"):
        from app.auth.routes import account_bp, bp as auth_bp
        from app.activity.routes import bp as activity_bp
        from app.admin.routes import bp as admin_bp
        from app.gym.routes import bp as gym_bp
        from app.relationships.routes import bp as relationships_bp
        app.register_blueprint(auth_bp)
        app.register_blueprint(account_bp)
        app.register_blueprint(gym_bp)
        app.register_blueprint(admin_bp)
        app.register_blueprint(activity_bp)
        app.register_blueprint(relationships_bp)
    if cfg.service_role in ("all", "chat"):
        from app.chat.routes import bp as chat_bp
        app.register_blueprint(chat_bp)

    @app.get("/")
    def index():
        if cfg.is_production:
            return jsonify({"service": "fitness-app-api", "env": cfg.env})
        routes = []
        for rule in sorted(app.url_map.iter_rules(), key=lambda r: str(r)):
            if rule.endpoint == "static":
                continue
            routes.append({
                "methods": sorted(rule.methods - {"HEAD", "OPTIONS"}),
                "path": rule.rule,
            })
        return jsonify({
            "service": "fitness-app-api",
            "env": cfg.env,
            "note": "JSON API only - there is no web client (Module 11).",
            "routes": routes,
        })

    @app.get("/healthz")
    def healthz():
        try:
            from sqlalchemy import select

            from app.gym.models import GymExercise
            from app.platform.db import session_scope
            with session_scope() as session:
                seeded = session.scalar(select(GymExercise.exercise_id).limit(1))
            if seeded is None:
                return jsonify({
                    "status": "error", "env": cfg.env,
                    "detail": "Database reachable but has no reference data — "
                              "run `python -m app.gym.loader`.",
                }), 503
        except Exception as exc:
            return jsonify({"status": "error", "env": cfg.env, "detail": str(exc)}), 503
        return jsonify({"status": "ok", "env": cfg.env})

    @app.get("/v1/app/config")
    def app_config():
        return jsonify({
            "minimum_supported_version": os.environ.get("MIN_APP_VERSION", "1.0.0"),
            "soft_update_version": os.environ.get("SOFT_UPDATE_VERSION", "1.0.0"),
            "google_client_id": app.config["APP_CONFIG"].google_client_id,
            "gps_enabled": app.config["APP_CONFIG"].gps_enabled,
        })

    return app
