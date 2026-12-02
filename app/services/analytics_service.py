"""Result-producing Operational KPI Engine & Auditable CSV/JSON Compliance Export."""

from __future__ import annotations

import csv
import io
from datetime import timedelta
from typing import Any

from app.db import DBConnection, fmt_dt, utc_now


def compute_kpi_summary(db: DBConnection, *, days: int = 30) -> dict[str, Any]:
    cutoff = fmt_dt(utc_now() - timedelta(days=days))

    if db.engine == "sqlite":
        mtta_expr = "ROUND(AVG(CASE WHEN acknowledged_at IS NOT NULL THEN (julianday(acknowledged_at) - julianday(created_at)) * 1440.0 END), 1)"
    else:
        mtta_expr = "ROUND(AVG(CASE WHEN acknowledged_at IS NOT NULL THEN TIMESTAMPDIFF(MINUTE, created_at, acknowledged_at) END), 1)"

    row = db.fetchone(
        f"""
        SELECT
            COUNT(*) AS total_incidents,
            COALESCE(SUM(CASE WHEN status NOT IN ('RESOLVED', 'CLOSED') THEN 1 ELSE 0 END), 0) AS active_incidents,
            COALESCE(SUM(CASE WHEN severity IN ('P1', 'P2') AND status NOT IN ('RESOLVED', 'CLOSED') THEN 1 ELSE 0 END), 0) AS active_critical_high,
            {mtta_expr} AS mtta_minutes,
            ROUND(AVG(mttr_minutes), 1) AS mttr_minutes,
            COALESCE(SUM(CASE WHEN acknowledged_at IS NOT NULL THEN 1 ELSE 0 END), 0) AS acknowledged_count,
            COALESCE(SUM(CASE WHEN acknowledged_at IS NOT NULL AND ack_sla_breached = 0 THEN 1 ELSE 0 END), 0) AS ack_within_sla,
            COALESCE(SUM(CASE WHEN resolved_at IS NOT NULL THEN 1 ELSE 0 END), 0) AS resolved_count,
            COALESCE(SUM(CASE WHEN resolved_at IS NOT NULL AND resolve_sla_breached = 0 THEN 1 ELSE 0 END), 0) AS resolved_within_sla,
            COALESCE(SUM(CASE WHEN resolve_sla_breached = 1 THEN 1 ELSE 0 END), 0) AS total_resolve_breaches
        FROM incidents
        WHERE created_at >= %s
        """,
        (cutoff,),
    ) or {}

    ack_count = int(row.get("acknowledged_count") or 0)
    ack_ok = int(row.get("ack_within_sla") or 0)
    res_count = int(row.get("resolved_count") or 0)
    res_ok = int(row.get("resolved_within_sla") or 0)

    ack_pct = round((ack_ok / ack_count) * 100.0, 2) if ack_count > 0 else 100.0
    resolve_pct = round((res_ok / res_count) * 100.0, 2) if res_count > 0 else 100.0

    # RCA compliance rate for closed incidents whose policy requires RCA
    rca_row = db.fetchone(
        """
        SELECT
            COUNT(*) AS required_closed,
            COALESCE(SUM(CASE WHEN r.id IS NOT NULL THEN 1 ELSE 0 END), 0) AS with_rca
        FROM incidents i
        JOIN sla_policies p ON p.id = i.sla_policy_id
        LEFT JOIN rca_reports r ON r.incident_id = i.id
        WHERE i.created_at >= %s AND i.status = 'CLOSED' AND p.requires_rca = 1
        """,
        (cutoff,),
    ) or {}
    req_closed = int(rca_row.get("required_closed") or 0)
    with_rca = int(rca_row.get("with_rca") or 0)
    rca_pct = round((with_rca / req_closed) * 100.0, 2) if req_closed > 0 else 100.0

    return {
        "window_days": days,
        "total_incidents": int(row.get("total_incidents") or 0),
        "active_incidents": int(row.get("active_incidents") or 0),
        "active_critical_high": int(row.get("active_critical_high") or 0),
        "mtta_minutes": float(row["mtta_minutes"]) if row.get("mtta_minutes") is not None else None,
        "mttr_minutes": float(row["mttr_minutes"]) if row.get("mttr_minutes") is not None else None,
        "ack_sla_compliance_pct": ack_pct,
        "resolve_sla_compliance_pct": resolve_pct,
        "total_resolve_breaches": int(row.get("total_resolve_breaches") or 0),
        "rca_completion_pct": rca_pct,
    }


def service_reliability_scorecard(db: DBConnection, *, days: int = 30) -> list[dict[str, Any]]:
    cutoff = fmt_dt(utc_now() - timedelta(days=days))
    rows = db.fetchall(
        """
        SELECT
            s.id,
            s.service_code,
            s.name AS service_name,
            s.criticality_tier,
            s.owner_team,
            s.uptime_target_pct,
            s.lifecycle_status,
            COUNT(i.id) AS incident_count,
            COALESCE(SUM(CASE WHEN i.status NOT IN ('RESOLVED', 'CLOSED') THEN 1 ELSE 0 END), 0) AS open_count,
            COALESCE(SUM(i.mttr_minutes), 0) AS total_downtime_minutes,
            ROUND(AVG(i.mttr_minutes), 1) AS avg_mttr_minutes,
            COALESCE(SUM(CASE WHEN i.resolve_sla_breached = 1 THEN 1 ELSE 0 END), 0) AS sla_breaches
        FROM services s
        LEFT JOIN incidents i
            ON i.service_id = s.id
            AND i.created_at >= %s
        GROUP BY s.id, s.service_code, s.name, s.criticality_tier, s.owner_team, s.uptime_target_pct, s.lifecycle_status
        ORDER BY sla_breaches DESC, total_downtime_minutes DESC, s.service_code ASC
        """,
        (cutoff,),
    )
    window_minutes = days * 24 * 60
    for row in rows:
        downtime = int(row.get("total_downtime_minutes") or 0)
        achieved = max(0.0, round(100.0 * (1.0 - (downtime / window_minutes)), 3))
        row["achieved_uptime_pct"] = achieved
        row["meets_uptime_target"] = achieved >= float(row["uptime_target_pct"])
    return rows


def severity_breakdown(db: DBConnection, *, days: int = 30) -> list[dict[str, Any]]:
    cutoff = fmt_dt(utc_now() - timedelta(days=days))
    rows = db.fetchall(
        """
        SELECT
            p.severity,
            p.label,
            COUNT(i.id) AS total_count,
            COALESCE(SUM(CASE WHEN i.status NOT IN ('RESOLVED', 'CLOSED') THEN 1 ELSE 0 END), 0) AS open_count,
            COALESCE(SUM(CASE WHEN i.resolve_sla_breached = 1 THEN 1 ELSE 0 END), 0) AS breached_count
        FROM sla_policies p
        LEFT JOIN incidents i
            ON i.severity = p.severity
            AND i.created_at >= %s
        GROUP BY p.severity, p.label
        ORDER BY p.severity ASC
        """,
        (cutoff,),
    )
    grand_total = sum(int(r["total_count"] or 0) for r in rows)
    for row in rows:
        cnt = int(row["total_count"] or 0)
        row["share_pct"] = round((cnt / grand_total) * 100.0, 1) if grand_total > 0 else 0.0
    return rows


def rca_category_breakdown(db: DBConnection, *, days: int = 30) -> list[dict[str, Any]]:
    cutoff = fmt_dt(utc_now() - timedelta(days=days))
    rows = db.fetchall(
        """
        SELECT
            r.root_cause_category,
            COUNT(*) AS rca_count
        FROM rca_reports r
        JOIN incidents i ON i.id = r.incident_id
        WHERE i.created_at >= %s
        GROUP BY r.root_cause_category
        ORDER BY rca_count DESC, r.root_cause_category ASC
        """,
        (cutoff,),
    )
    total = sum(int(r["rca_count"] or 0) for r in rows)
    for row in rows:
        cnt = int(row["rca_count"] or 0)
        row["share_pct"] = round((cnt / total) * 100.0, 1) if total > 0 else 0.0
    return rows


def export_incidents_dataset(db: DBConnection, *, days: int = 30) -> list[dict[str, Any]]:
    cutoff = fmt_dt(utc_now() - timedelta(days=days))
    return db.fetchall(
        """
        SELECT
            i.incident_key,
            s.service_code,
            s.name AS service_name,
            i.severity,
            i.status,
            i.title,
            rep.email AS reported_by,
            asg.email AS assigned_to,
            i.created_at,
            i.ack_due_at,
            i.acknowledged_at,
            i.ack_sla_breached,
            i.resolve_due_at,
            i.resolved_at,
            i.resolve_sla_breached,
            i.mttr_minutes,
            i.closed_at,
            r.root_cause_category
        FROM incidents i
        JOIN services s ON s.id = i.service_id
        JOIN users rep ON rep.id = i.reported_by_user_id
        LEFT JOIN users asg ON asg.id = i.assigned_to_user_id
        LEFT JOIN rca_reports r ON r.incident_id = i.id
        WHERE i.created_at >= %s
        ORDER BY i.created_at DESC
        """,
        (cutoff,),
    )


def render_csv_report(rows: list[dict[str, Any]]) -> str:
    fieldnames = [
        "incident_key",
        "service_code",
        "service_name",
        "severity",
        "status",
        "title",
        "reported_by",
        "assigned_to",
        "created_at",
        "ack_due_at",
        "acknowledged_at",
        "ack_sla_breached",
        "resolve_due_at",
        "resolved_at",
        "resolve_sla_breached",
        "mttr_minutes",
        "closed_at",
        "root_cause_category",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k, "") for k in fieldnames})
    return buf.getvalue()
