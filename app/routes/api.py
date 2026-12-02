"""RESTful JSON API matching docs/TRD.md Section 6."""

from __future__ import annotations

from flask import Blueprint, Response, current_app, g, jsonify, request

from app.security import get_client_ip, login_required, roles_required
from app.services.analytics_service import (
    compute_kpi_summary,
    export_incidents_dataset,
    rca_category_breakdown,
    render_csv_report,
    service_reliability_scorecard,
    severity_breakdown,
)
from app.services.audit_service import list_audit_logs, record_audit
from app.services.incident_service import (
    DomainError,
    add_incident_update,
    create_incident,
    create_service,
    get_incident_detail,
    list_incidents,
    list_services,
    list_sla_policies,
    save_rca_report,
    transition_incident_status,
    update_sla_policy,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.errorhandler(DomainError)
def handle_domain_error(exc: DomainError):
    return jsonify({"error": exc.message}), exc.status_code


@api_bp.route("/services", methods=["GET"])
@login_required
def api_list_services():
    with current_app.db.transaction() as db:
        return jsonify({"services": list_services(db)}), 200


@api_bp.route("/services", methods=["POST"])
@roles_required("ADMIN")
def api_create_service():
    data = request.get_json(silent=True) or {}
    with current_app.db.transaction() as db:
        svc = create_service(
            db,
            service_code=str(data.get("service_code", "")),
            name=str(data.get("name", "")),
            criticality_tier=str(data.get("criticality_tier", "TIER_2_HIGH")),
            owner_team=str(data.get("owner_team", "")),
            owner_user_id=int(data.get("owner_user_id", g.user["id"])),
            uptime_target_pct=float(data.get("uptime_target_pct", 99.90)),
            actor_user_id=int(g.user["id"]),
            source_ip=get_client_ip(),
        )
    return jsonify({"service": svc}), 201


@api_bp.route("/sla-policies", methods=["GET"])
@login_required
def api_list_sla_policies():
    with current_app.db.transaction() as db:
        return jsonify({"sla_policies": list_sla_policies(db)}), 200


@api_bp.route("/sla-policies/<severity>", methods=["PUT"])
@roles_required("ADMIN")
def api_update_sla_policy(severity: str):
    data = request.get_json(silent=True) or {}
    with current_app.db.transaction() as db:
        policy = update_sla_policy(
            db,
            severity=severity,
            ack_target_minutes=int(data.get("ack_target_minutes", 0)),
            resolve_target_minutes=int(data.get("resolve_target_minutes", 0)),
            requires_rca=bool(data.get("requires_rca", False)),
            actor_user_id=int(g.user["id"]),
            source_ip=get_client_ip(),
        )
    return jsonify({"sla_policy": policy}), 200


@api_bp.route("/incidents", methods=["GET"])
@login_required
def api_list_incidents():
    with current_app.db.transaction() as db:
        rows = list_incidents(
            db,
            status=request.args.get("status"),
            severity=request.args.get("severity"),
            service_id=request.args.get("service_id", type=int),
            breached_only=request.args.get("breached") == "1",
        )
    return jsonify({"incidents": rows}), 200


@api_bp.route("/incidents", methods=["POST"])
@roles_required("ADMIN", "ENGINEER")
def api_create_incident():
    data = request.get_json(silent=True) or {}
    assignee = data.get("assigned_to_user_id")
    with current_app.db.transaction() as db:
        inc = create_incident(
            db,
            service_id=int(data.get("service_id", 0)),
            severity=str(data.get("severity", "P3")),
            title=str(data.get("title", "")),
            description=str(data.get("description", "")),
            reported_by_user_id=int(g.user["id"]),
            assigned_to_user_id=int(assignee) if assignee is not None else None,
            source_ip=get_client_ip(),
        )
    return jsonify({"incident": inc}), 201


@api_bp.route("/incidents/<int:incident_id>", methods=["GET"])
@login_required
def api_get_incident(incident_id: int):
    with current_app.db.transaction() as db:
        inc = get_incident_detail(db, incident_id)
    if not inc:
        return jsonify({"error": "Incident not found"}), 404
    return jsonify({"incident": inc}), 200


@api_bp.route("/incidents/<int:incident_id>/status", methods=["PATCH"])
@roles_required("ADMIN", "ENGINEER")
def api_transition_incident(incident_id: int):
    data = request.get_json(silent=True) or {}
    assignee = data.get("assigned_to_user_id")
    with current_app.db.transaction() as db:
        inc = transition_incident_status(
            db,
            incident_id=incident_id,
            new_status=str(data.get("status", "")),
            note=str(data.get("note", "")),
            actor_user_id=int(g.user["id"]),
            assigned_to_user_id=int(assignee) if assignee is not None else None,
            source_ip=get_client_ip(),
        )
    return jsonify({"incident": inc}), 200


@api_bp.route("/incidents/<int:incident_id>/updates", methods=["POST"])
@roles_required("ADMIN", "ENGINEER")
def api_add_update(incident_id: int):
    data = request.get_json(silent=True) or {}
    with current_app.db.transaction() as db:
        upd = add_incident_update(
            db,
            incident_id=incident_id,
            note=str(data.get("note", "")),
            actor_user_id=int(g.user["id"]),
            source_ip=get_client_ip(),
        )
    return jsonify({"update": upd}), 201


@api_bp.route("/incidents/<int:incident_id>/rca", methods=["PUT"])
@roles_required("ADMIN", "ENGINEER")
def api_save_rca(incident_id: int):
    data = request.get_json(silent=True) or {}
    with current_app.db.transaction() as db:
        rca = save_rca_report(
            db,
            incident_id=incident_id,
            root_cause_category=str(data.get("root_cause_category", "")),
            root_cause_summary=str(data.get("root_cause_summary", "")),
            mitigation_steps=str(data.get("mitigation_steps", "")),
            preventive_actions=str(data.get("preventive_actions", "")),
            actor_user_id=int(g.user["id"]),
            source_ip=get_client_ip(),
        )
    return jsonify({"rca": rca}), 200


@api_bp.route("/reports/kpi", methods=["GET"])
@login_required
def api_reports_kpi():
    days = max(1, min(365, request.args.get("days", default=30, type=int)))
    with current_app.db.transaction() as db:
        kpis = compute_kpi_summary(db, days=days)
        scorecard = service_reliability_scorecard(db, days=days)
        sev_stats = severity_breakdown(db, days=days)
        rca_stats = rca_category_breakdown(db, days=days)
    return jsonify(
        {
            "kpis": kpis,
            "service_scorecard": scorecard,
            "severity_breakdown": sev_stats,
            "rca_breakdown": rca_stats,
        }
    ), 200


@api_bp.route("/reports/export", methods=["GET"])
@roles_required("ADMIN", "VIEWER")
def api_reports_export():
    days = max(1, min(365, request.args.get("days", default=30, type=int)))
    fmt = request.args.get("format", "json").lower()
    with current_app.db.transaction() as db:
        rows = export_incidents_dataset(db, days=days)
        record_audit(
            db,
            actor_user_id=int(g.user["id"]),
            entity_type="REPORT",
            entity_id=0,
            action="COMPLIANCE_REPORT_EXPORT",
            source_ip=get_client_ip(),
            details={"format": fmt, "days": days, "row_count": len(rows)},
        )
    if fmt == "csv":
        return Response(
            render_csv_report(rows),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=sla-compliance-{days}d.csv"},
        )
    return jsonify({"window_days": days, "incidents": rows}), 200


@api_bp.route("/audit-logs", methods=["GET"])
@roles_required("ADMIN")
def api_audit_logs():
    limit = max(1, min(200, request.args.get("limit", default=50, type=int)))
    offset = max(0, request.args.get("offset", default=0, type=int))
    with current_app.db.transaction() as db:
        logs = list_audit_logs(db, limit=limit, offset=offset)
    return jsonify({"audit_logs": logs}), 200
