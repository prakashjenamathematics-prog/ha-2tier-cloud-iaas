"""Authentication, RBAC decorators, and CSRF token utilities."""

from __future__ import annotations

import hmac
import secrets
from functools import wraps
from typing import Any, Callable

from flask import abort, current_app, g, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


def hash_password(raw_password: str) -> str:
    return generate_password_hash(raw_password, method="pbkdf2:sha256:600000")


def verify_password(password_hash: str, raw_password: str) -> bool:
    return check_password_hash(password_hash, raw_password)


def get_client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return forwarded or (request.remote_addr or "unknown")


def get_csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return str(token)


def validate_csrf() -> bool:
    expected = session.get("_csrf_token")
    submitted = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not submitted:
        return False
    return hmac.compare_digest(str(expected), str(submitted))


def load_current_user() -> None:
    """Hydrate g.user on each request from stateless signed session cookie."""
    user_id = session.get("user_id")
    g.user = None
    if not user_id:
        return
    try:
        with current_app.db.transaction() as db:
            row = db.fetchone(
                "SELECT id, full_name, email, role, is_active FROM users WHERE id = %s",
                (int(user_id),),
            )
            if row and int(row["is_active"]) == 1:
                g.user = row
            else:
                session.clear()
    except Exception:
        g.user = None


def _is_api_request() -> bool:
    return request.path.startswith("/api/") or request.is_json


def login_required(fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if g.get("user") is None:
            if _is_api_request():
                return jsonify({"error": "Authentication required"}), 401
            return redirect(url_for("auth.login_page", next=request.full_path))
        return fn(*args, **kwargs)

    return wrapper


def roles_required(*allowed_roles: str) -> Callable[..., Any]:
    allowed = {r.upper() for r in allowed_roles}

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = g.get("user")
            if user is None:
                if _is_api_request():
                    return jsonify({"error": "Authentication required"}), 401
                return redirect(url_for("auth.login_page", next=request.full_path))
            if str(user["role"]).upper() not in allowed:
                if _is_api_request():
                    return jsonify({"error": "Insufficient role permissions"}), 403
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
