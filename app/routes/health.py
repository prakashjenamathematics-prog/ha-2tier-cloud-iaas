"""ALB liveness (/health), deep DB readiness (/ready), and node health UI."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, render_template

from app.metadata import get_instance_metadata
from app.security import login_required

health_bp = Blueprint("health", __name__)


def _health_payload() -> dict:
    return {
        "status": "healthy",
        "service": "cloudops-incident-sla-platform",
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "instance": get_instance_metadata(),
        "database": current_app.db.check_health(),
    }


@health_bp.route("/health", methods=["GET"])
def health():
    """ALB target group liveness endpoint (HTTP 200 while Nginx+Gunicorn process is healthy)."""
    return jsonify(_health_payload()), 200


@health_bp.route("/ready", methods=["GET"])
def ready():
    """Deep readiness endpoint confirming RDS MySQL reachability and all 7 tables present."""
    payload = _health_payload()
    db_info = payload["database"]
    if db_info["reachable"] and db_info["schema_ready"]:
        return jsonify(payload), 200
    payload["status"] = "degraded"
    return jsonify(payload), 503


@health_bp.route("/system-health", methods=["GET"])
@login_required
def system_health_page():
    payload = _health_payload()
    return render_template("system_health.html", payload=payload)
