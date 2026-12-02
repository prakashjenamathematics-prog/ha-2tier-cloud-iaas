"""Flask application factory for CloudOps Incident & SLA Management Platform."""

from __future__ import annotations

import logging
from datetime import timedelta

from flask import Flask, g, render_template

from app.config import Config
from app.db import Database
from app.routes.api import api_bp
from app.routes.auth import auth_bp
from app.routes.health import health_bp
from app.routes.web import web_bp
from app.security import get_csrf_token, load_current_user

logger = logging.getLogger(__name__)


def create_app(config: Config | None = None) -> Flask:
    cfg = config or Config.from_env()
    app = Flask(__name__, template_folder="templates", static_folder="static")

    app.secret_key = cfg.secret_key
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = cfg.session_cookie_secure
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)

    app.platform_config = cfg
    app.db = Database(cfg)

    if cfg.auto_init_db:
        try:
            app.db.init_schema()
        except Exception as exc:
            # Allow process boot so ALB /health reports web liveness while RDS initializes
            logger.warning("Deferred database initialization: %s", exc)

    app.before_request(load_current_user)

    @app.context_processor
    def inject_globals():
        return {
            "current_user": g.get("user"),
            "csrf_token": get_csrf_token,
            "app_env": cfg.app_env,
        }

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("error.html", code=403, title="Access Denied", message="Your role does not have permission for this action."), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", code=404, title="Not Found", message="The requested resource could not be found."), 404

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(web_bp)
    app.register_blueprint(api_bp)

    return app
