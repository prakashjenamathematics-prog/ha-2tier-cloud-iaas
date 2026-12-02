"""Authentication, session management, and Admin RBAC user provisioning."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.db import fmt_dt, utc_now
from app.security import (
    get_client_ip,
    hash_password,
    roles_required,
    validate_csrf,
    verify_password,
)
from app.services.audit_service import record_audit

auth_bp = Blueprint("auth", __name__)
VALID_ROLES = ("ADMIN", "ENGINEER", "VIEWER")


def _authenticate(email: str, password: str) -> dict | None:
    clean_email = email.strip().lower()
    if not clean_email or not password:
        return None
    with current_app.db.transaction() as db:
        user = db.fetchone(
            "SELECT id, full_name, email, password_hash, role, is_active FROM users WHERE email = %s",
            (clean_email,),
        )
        if not user or int(user["is_active"]) != 1:
            return None
        if not verify_password(str(user["password_hash"]), password):
            return None
        record_audit(
            db,
            actor_user_id=int(user["id"]),
            entity_type="USER",
            entity_id=int(user["id"]),
            action="USER_LOGIN",
            source_ip=get_client_ip(),
            details={"email": clean_email, "role": user["role"]},
        )
        return {
            "id": int(user["id"]),
            "full_name": user["full_name"],
            "email": user["email"],
            "role": user["role"],
        }


@auth_bp.route("/login", methods=["GET", "POST"])
def login_page():
    if g.get("user") is not None:
        return redirect(url_for("web.dashboard"))

    error = None
    if request.method == "POST":
        if not validate_csrf():
            error = "Session verification failed. Please retry signing in."
        else:
            email = request.form.get("email", "")
            password = request.form.get("password", "")
            user = _authenticate(email, password)
            if user:
                session.clear()
                session["user_id"] = user["id"]
                session.permanent = True
                next_url = request.args.get("next") or url_for("web.dashboard")
                if not next_url.startswith("/") or next_url.startswith("//"):
                    next_url = url_for("web.dashboard")
                return redirect(next_url)
            error = "Invalid email or password."

    return render_template("login.html", error=error)


@auth_bp.route("/logout", methods=["POST"])
def logout_page():
    if g.get("user") is not None and validate_csrf():
        with current_app.db.transaction() as db:
            record_audit(
                db,
                actor_user_id=int(g.user["id"]),
                entity_type="USER",
                entity_id=int(g.user["id"]),
                action="USER_LOGOUT",
                source_ip=get_client_ip(),
            )
    session.clear()
    return redirect(url_for("auth.login_page"))


@auth_bp.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    user = _authenticate(str(data.get("email", "")), str(data.get("password", "")))
    if not user:
        return jsonify({"error": "Invalid email or password"}), 401
    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True
    return jsonify({"user": user}), 200


@auth_bp.route("/api/auth/logout", methods=["POST"])
def api_logout():
    if g.get("user") is not None:
        with current_app.db.transaction() as db:
            record_audit(
                db,
                actor_user_id=int(g.user["id"]),
                entity_type="USER",
                entity_id=int(g.user["id"]),
                action="USER_LOGOUT",
                source_ip=get_client_ip(),
            )
    session.clear()
    return jsonify({"status": "signed_out"}), 200


@auth_bp.route("/users", methods=["GET", "POST"])
@roles_required("ADMIN")
def users_page():
    if request.method == "POST":
        if not validate_csrf():
            flash("Invalid form token. Please retry.", "error")
            return redirect(url_for("auth.users_page"))

        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "ENGINEER").upper()

        if not full_name or not email or len(password) < 8 or role not in VALID_ROLES:
            flash("Provide name, unique email, valid role, and password (min 8 chars).", "error")
        else:
            try:
                now = fmt_dt(utc_now())
                with current_app.db.transaction() as db:
                    exists = db.fetchone("SELECT id FROM users WHERE email = %s", (email,))
                    if exists:
                        flash(f"Account with email {email} already exists.", "error")
                    else:
                        new_id = db.execute(
                            """
                            INSERT INTO users (full_name, email, password_hash, role, is_active, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, 1, %s, %s)
                            """,
                            (full_name, email, hash_password(password), role, now, now),
                        )
                        record_audit(
                            db,
                            actor_user_id=int(g.user["id"]),
                            entity_type="USER",
                            entity_id=new_id,
                            action="USER_CREATE",
                            source_ip=get_client_ip(),
                            details={"email": email, "role": role},
                        )
                        flash(f"Created {role} account for {email}.", "success")
            except Exception as exc:
                flash(f"Unable to create account: {exc}", "error")
        return redirect(url_for("auth.users_page"))

    with current_app.db.transaction() as db:
        users = db.fetchall(
            "SELECT id, full_name, email, role, is_active, created_at FROM users ORDER BY id ASC"
        )
    return render_template("users.html", users=users, roles=VALID_ROLES)
