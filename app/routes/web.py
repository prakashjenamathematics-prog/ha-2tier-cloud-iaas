"""Server-rendered operational UI routes for CloudOps Incident & SLA Platform."""

from __future__ import annotations

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from app.metadata import get_instance_metadata
from app.security import get_client_ip, login_required, roles_required, validate_csrf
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
    VALID_RCA_CATEGORIES,
    VALID_SERVICE_STATUSES,
    VALID_SEVERITIES,
    VALID_TIERS,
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
    update_service_status,
    update_sla_policy,
)

web_bp = Blueprint("web", __name__)


@web_bp.route("/", methods=["GET"])
@login_required
def dashboard():
    days = max(1, min(365, request.args.get("days", default=30, type=int)))
    with current_app.db.transaction() as db:
        kpis = compute_kpi_summary(db, days=days)
        scorecard = service_reliability_scorecard(db, days=days)
        sev_stats = severity_breakdown(db, days=days)
        rca_stats = rca_category_breakdown(db, days=days)
        open_queue = [
            inc for inc in list_incidents(db) if inc["status"] not in ("RESOLVED", "CLOSED")
        ]
    return render_template(
        "dashboard.html",
        kpis=kpis,
        scorecard=scorecard,
        sev_stats=sev_stats,
        rca_stats=rca_stats,
        open_queue=open_queue,
        instance=get_instance_metadata(),
    )


@web_bp.route("/incidents", methods=["GET"])
@login_required
def incidents_list():
    status = request.args.get("status") or None
    severity = request.args.get("severity") or None
    service_id = request.args.get("service_id", type=int)
    breached = request.args.get("breached") == "1"

    with current_app.db.transaction() as db:
        incidents = list_incidents(
            db, status=status, severity=severity, service_id=service_id, breached_only=breached
        )
        services = list_services(db)
    return render_template(
        "incidents.html",
        incidents=incidents,
        services=services,
        severities=VALID_SEVERITIES,
        filters={"status": status, "severity": severity, "service_id": service_id, "breached": breached},
    )


@web_bp.route("/incidents/new", methods=["GET", "POST"])
@roles_required("ADMIN", "ENGINEER")
def incident_new():
    if request.method == "POST":
        if not validate_csrf():
            flash("Invalid form token. Please try again.", "error")
            return redirect(url_for("web.incident_new"))
        try:
            service_id = int(request.form.get("service_id", "0"))
            assignee_raw = request.form.get("assigned_to_user_id", "").strip()
            assignee_id = int(assignee_raw) if assignee_raw else None
            with current_app.db.transaction() as db:
                inc = create_incident(
                    db,
                    service_id=service_id,
                    severity=request.form.get("severity", "P3"),
                    title=request.form.get("title", ""),
                    description=request.form.get("description", ""),
                    reported_by_user_id=int(g.user["id"]),
                    assigned_to_user_id=assignee_id,
                    source_ip=get_client_ip(),
                )
            flash(f"Incident {inc['incident_key']} logged with active SLA deadlines.", "success")
            return redirect(url_for("web.incident_detail", incident_id=inc["id"]))
        except (DomainError, ValueError) as exc:
            flash(getattr(exc, "message", str(exc)), "error")

    with current_app.db.transaction() as db:
        services = list_services(db, active_only=True)
        policies = list_sla_policies(db)
        engineers = db.fetchall(
            "SELECT id, full_name, role FROM users WHERE is_active = 1 AND role IN ('ADMIN', 'ENGINEER') ORDER BY full_name"
        )
    return render_template("incident_new.html", services=services, policies=policies, engineers=engineers)


@web_bp.route("/incidents/<int:incident_id>", methods=["GET"])
@login_required
def incident_detail(incident_id: int):
    with current_app.db.transaction() as db:
        inc = get_incident_detail(db, incident_id)
        engineers = db.fetchall(
            "SELECT id, full_name, role FROM users WHERE is_active = 1 AND role IN ('ADMIN', 'ENGINEER') ORDER BY full_name"
        )
    if not inc:
        flash("Incident not found.", "error")
        return redirect(url_for("web.incidents_list"))
    return render_template(
        "incident_detail.html",
        incident=inc,
        engineers=engineers,
        rca_categories=VALID_RCA_CATEGORIES,
    )


@web_bp.route("/incidents/<int:incident_id>/status", methods=["POST"])
@roles_required("ADMIN", "ENGINEER")
def incident_transition(incident_id: int):
    if not validate_csrf():
        flash("Invalid form token.", "error")
        return redirect(url_for("web.incident_detail", incident_id=incident_id))
    try:
        assignee_raw = request.form.get("assigned_to_user_id", "").strip()
        assignee_id = int(assignee_raw) if assignee_raw else None
        with current_app.db.transaction() as db:
            inc = transition_incident_status(
                db,
                incident_id=incident_id,
                new_status=request.form.get("new_status", ""),
                note=request.form.get("note", ""),
                actor_user_id=int(g.user["id"]),
                assigned_to_user_id=assignee_id,
                source_ip=get_client_ip(),
            )
        flash(f"{inc['incident_key']} transitioned to {inc['status']}.", "success")
    except (DomainError, ValueError) as exc:
        flash(getattr(exc, "message", str(exc)), "error")
    return redirect(url_for("web.incident_detail", incident_id=incident_id))


@web_bp.route("/incidents/<int:incident_id>/updates", methods=["POST"])
@roles_required("ADMIN", "ENGINEER")
def incident_add_update(incident_id: int):
    if not validate_csrf():
        flash("Invalid form token.", "error")
        return redirect(url_for("web.incident_detail", incident_id=incident_id))
    try:
        with current_app.db.transaction() as db:
            add_incident_update(
                db,
                incident_id=incident_id,
                note=request.form.get("note", ""),
                actor_user_id=int(g.user["id"]),
                source_ip=get_client_ip(),
            )
        flash("Timeline update recorded.", "success")
    except DomainError as exc:
        flash(exc.message, "error")
    return redirect(url_for("web.incident_detail", incident_id=incident_id))


@web_bp.route("/incidents/<int:incident_id>/rca", methods=["POST"])
@roles_required("ADMIN", "ENGINEER")
def incident_save_rca(incident_id: int):
    if not validate_csrf():
        flash("Invalid form token.", "error")
        return redirect(url_for("web.incident_detail", incident_id=incident_id))
    try:
        with current_app.db.transaction() as db:
            save_rca_report(
                db,
                incident_id=incident_id,
                root_cause_category=request.form.get("root_cause_category", ""),
                root_cause_summary=request.form.get("root_cause_summary", ""),
                mitigation_steps=request.form.get("mitigation_steps", ""),
                preventive_actions=request.form.get("preventive_actions", ""),
                actor_user_id=int(g.user["id"]),
                source_ip=get_client_ip(),
            )
        flash("Root Cause Analysis saved. Incident is now eligible for closure.", "success")
    except DomainError as exc:
        flash(exc.message, "error")
    return redirect(url_for("web.incident_detail", incident_id=incident_id))


@web_bp.route("/services", methods=["GET", "POST"])
@login_required
def services_page():
    if request.method == "POST":
        if str(g.user["role"]).upper() != "ADMIN":
            flash("Only Admins may modify the service catalog.", "error")
            return redirect(url_for("web.services_page"))
        if not validate_csrf():
            flash("Invalid form token.", "error")
            return redirect(url_for("web.services_page"))
        try:
            action = request.form.get("form_action", "create")
            with current_app.db.transaction() as db:
                if action == "status":
                    update_service_status(
                        db,
                        service_id=int(request.form.get("service_id", "0")),
                        lifecycle_status=request.form.get("lifecycle_status", "ACTIVE"),
                        actor_user_id=int(g.user["id"]),
                        source_ip=get_client_ip(),
                    )
                    flash("Service lifecycle status updated.", "success")
                else:
                    create_service(
                        db,
                        service_code=request.form.get("service_code", ""),
                        name=request.form.get("name", ""),
                        criticality_tier=request.form.get("criticality_tier", "TIER_2_HIGH"),
                        owner_team=request.form.get("owner_team", ""),
                        owner_user_id=int(request.form.get("owner_user_id", str(g.user["id"]))),
                        uptime_target_pct=float(request.form.get("uptime_target_pct", "99.90")),
                        actor_user_id=int(g.user["id"]),
                        source_ip=get_client_ip(),
                    )
                    flash("Service registered in catalog.", "success")
        except (DomainError, ValueError) as exc:
            flash(getattr(exc, "message", str(exc)), "error")
        return redirect(url_for("web.services_page"))

    with current_app.db.transaction() as db:
        services = list_services(db)
        owners = db.fetchall("SELECT id, full_name, role FROM users WHERE is_active = 1 ORDER BY full_name")
    return render_template(
        "services.html",
        services=services,
        owners=owners,
        tiers=VALID_TIERS,
        statuses=VALID_SERVICE_STATUSES,
    )


@web_bp.route("/reports", methods=["GET", "POST"])
@login_required
def reports_page():
    if request.method == "POST":
        if str(g.user["role"]).upper() != "ADMIN":
            flash("Only Admins may modify SLA policies.", "error")
            return redirect(url_for("web.reports_page"))
        if not validate_csrf():
            flash("Invalid form token.", "error")
            return redirect(url_for("web.reports_page"))
        try:
            with current_app.db.transaction() as db:
                update_sla_policy(
                    db,
                    severity=request.form.get("severity", ""),
                    ack_target_minutes=int(request.form.get("ack_target_minutes", "0")),
                    resolve_target_minutes=int(request.form.get("resolve_target_minutes", "0")),
                    requires_rca=request.form.get("requires_rca") == "1",
                    actor_user_id=int(g.user["id"]),
                    source_ip=get_client_ip(),
                )
            flash("SLA policy updated.", "success")
        except (DomainError, ValueError) as exc:
            flash(getattr(exc, "message", str(exc)), "error")
        return redirect(url_for("web.reports_page"))

    days = max(1, min(365, request.args.get("days", default=30, type=int)))
    with current_app.db.transaction() as db:
        policies = list_sla_policies(db)
        kpis = compute_kpi_summary(db, days=days)
        scorecard = service_reliability_scorecard(db, days=days)
        sev_stats = severity_breakdown(db, days=days)
        rca_stats = rca_category_breakdown(db, days=days)
    return render_template(
        "reports.html",
        policies=policies,
        kpis=kpis,
        scorecard=scorecard,
        sev_stats=sev_stats,
        rca_stats=rca_stats,
        days=days,
    )


@web_bp.route("/reports/export", methods=["GET"])
@login_required
def reports_export():
    days = max(1, min(365, request.args.get("days", default=30, type=int)))
    with current_app.db.transaction() as db:
        rows = export_incidents_dataset(db, days=days)
        record_audit(
            db,
            actor_user_id=int(g.user["id"]),
            entity_type="REPORT",
            entity_id=0,
            action="COMPLIANCE_REPORT_EXPORT",
            source_ip=get_client_ip(),
            details={"format": "csv", "days": days, "row_count": len(rows)},
        )
    csv_text = render_csv_report(rows)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=sla-compliance-{days}d.csv"},
    )


@web_bp.route("/audit", methods=["GET"])
@roles_required("ADMIN")
def audit_page():
    with current_app.db.transaction() as db:
        logs = list_audit_logs(db, limit=150)
    return render_template("audit.html", logs=logs)
