from __future__ import annotations

import redis.exceptions
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None,
                 status: int | None = None, retry_after: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status:
            self.status = status
        self.retry_after = retry_after


class ValidationError(ApiError):
    status, code = 422, "validation_failed"


class Unauthorized(ApiError):
    status, code = 401, "unauthorized"


class Revoked(ApiError):
    status, code = 403, "revoked"


class Forbidden(ApiError):
    status, code = 403, "forbidden"


class ServicePaused(ApiError):
    """The person who manages this account has paused the service (the screens show a pause message, not a sign-out)."""
    status, code = 403, "service_paused"
    MESSAGE = "Access paused. Ask your link manager."

    def __init__(self, message: str | None = None):
        super().__init__(message or self.MESSAGE)


class NotFound(ApiError):
    status, code = 404, "not_found"


class Conflict(ApiError):
    status, code = 409, "conflict"


class RateLimited(ApiError):
    status, code = 429, "rate_limited"


class QuotaExhausted(ApiError):
    status, code = 429, "quota_exhausted"


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(RecursionError)
    def _handle_recursion(exc: RecursionError):
        response = jsonify({"error": {"code": "validation_failed", "message": "Expected a JSON object body."}})
        response.status_code = 400
        return response

    @app.errorhandler(ApiError)
    def _handle_api_error(exc: ApiError):
        body = {"error": {"code": exc.code, "message": exc.message}}
        response = jsonify(body)
        response.status_code = exc.status
        if exc.status >= 500:
            try:
                from app.platform import alerts
                alerts.notify_exception(exc, status=exc.status)
            except Exception:
                pass
        if exc.retry_after is not None:
            response.headers["Retry-After"] = str(exc.retry_after)
        return response

    @app.errorhandler(404)
    def _handle_404(_):
        return jsonify({"error": {"code": "not_found", "message": "No such endpoint"}}), 404

    @app.errorhandler(HTTPException)
    def _handle_http_exception(exc: HTTPException):
        code = exc.name.lower().replace(" ", "_")
        return jsonify({"error": {"code": code, "message": exc.description}}), exc.code

    @app.errorhandler(Exception)
    def _handle_unexpected(exc: Exception):
        app.logger.exception("Unhandled exception", exc_info=exc)
        if isinstance(exc, (redis.exceptions.ConnectionError,
                            redis.exceptions.TimeoutError,
                            redis.exceptions.BusyLoadingError)):
            app.logger.error("Redis unavailable (not recorded as an AppIssue): %r", exc)
        else:
            try:
                from app.platform.db import session_scope
                from app.platform.models import record_issue
                with session_scope() as session:
                    record_issue(
                        session, issue_type="server_error", message=repr(exc),
                        path=request.path, user_id=getattr(g, "user_id", None),
                        request_id=getattr(g, "request_id", None),
                    )
            except Exception:
                app.logger.exception("Failed to record the above exception as an issue")
        try:
            from app.platform import alerts
            alerts.notify_exception(exc, status=500)
        except Exception:
            app.logger.warning("alerts hook failed", exc_info=True)
        return jsonify({
            "error": {"code": "internal_error", "message": "Something went wrong"}
        }), 500
