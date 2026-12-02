"""Core Incident Lifecycle, SLA Policy Engine, Service Catalog, and Mandatory RCA Gate."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from app.db import DBConnection, fmt_dt, parse_dt, utc_now
from app.services.audit_service import record_audit

VALID_SEVERITIES = ("P1", "P2", "P3", "P4")
VALID_TIERS = ("TIER_1_CRITICAL", "TIER_2_HIGH", "TIER_3_STANDARD")
VALID_SERVICE_STATUSES = ("ACTIVE", "MAINTENANCE", "DECOMMISSIONED")
VALID_RCA_CATEGORIES = (
    "INFRASTRUCTURE",
    "APPLICATION",
    "DATABASE",
    "NETWORK",
    "CONFIGURATION",
    "HUMAN_ERROR",
    "THIRD_PARTY",
)

# Strict Incident Lifecycle State Machine (see docs/SDD.md Section 3)
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "OPEN": ("ACKNOWLEDGED",),
    "ACKNOWLEDGED": ("INVESTIGATING", "MITIGATED", "RESOLVED"),
    "INVESTIGATING": ("MITIGATED", "RESOLVED"),
    "MITIGATED": ("INVESTIGATING", "RESOLVED"),
    "RESOLVED": ("CLOSED", "INVESTIGATING"),
    "CLOSED": (),
}


class DomainError(Exception):
    """Typed domain rule violation carrying an HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ------------------------------------------------------------------------------
# Service Catalog Operations
# ------------------------------------------------------------------------------


def list_services(db: DBConnection, *, active_only: bool = False) -> list[dict[str, Any]]:
    where = "WHERE s.lifecycle_status = 'ACTIVE'" if active_only else ""
    return db.fetchall(
        f"""
        SELECT
            s.id,
            s.service_code,
            s.name,
            s.criticality_tier,
            s.owner_team,
            s.owner_user_id,
            s.uptime_target_pct,
            s.lifecycle_status,
            s.created_at,
            u.full_name AS owner_name,
            u.email AS owner_email,
            (
                SELECT COUNT(*)
                FROM incidents i
                WHERE i.service_id = s.id AND i.status NOT IN ('RESOLVED', 'CLOSED')
            ) AS open_incidents
        FROM services s
        JOIN users u ON u.id = s.owner_user_id
        {where}
        ORDER BY s.criticality_tier ASC, s.service_code ASC
        """
    )


def create_service(
    db: DBConnection,
    *,
    service_code: str,
    name: str,
    criticality_tier: str,
    owner_team: str,
    owner_user_id: int,
    uptime_target_pct: float,
    actor_user_id: int,
    source_ip: str | None = None,
) -> dict[str, Any]:
    code = service_code.strip().upper()
    clean_name = name.strip()
    team = owner_team.strip()

    if not code or len(code) > 32:
        raise DomainError("service_code is required (max 32 characters).", 400)
    if not clean_name or len(clean_name) > 120:
        raise DomainError("Service name is required (max 120 characters).", 400)
    if criticality_tier not in VALID_TIERS:
        raise DomainError(f"Invalid criticality_tier. Allowed: {', '.join(VALID_TIERS)}", 400)
    if not team or len(team) > 80:
        raise DomainError("owner_team is required (max 80 characters).", 400)
    if not (90.0 <= uptime_target_pct <= 100.0):
        raise DomainError("uptime_target_pct must be between 90.00 and 100.00.", 400)

    owner = db.fetchone("SELECT id FROM users WHERE id = %s AND is_active = 1", (owner_user_id,))
    if not owner:
        raise DomainError("Selected service owner does not exist or is inactive.", 400)

    dup = db.fetchone("SELECT id FROM services WHERE service_code = %s", (code,))
    if dup:
        raise DomainError(f"Service code '{code}' already exists.", 409)

    now = fmt_dt(utc_now())
    svc_id = db.execute(
        """
        INSERT INTO services (
            service_code, name, criticality_tier, owner_team,
            owner_user_id, uptime_target_pct, lifecycle_status, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, 'ACTIVE', %s, %s)
        """,
        (code, clean_name, criticality_tier, team, owner_user_id, uptime_target_pct, now, now),
    )

    record_audit(
        db,
        actor_user_id=actor_user_id,
        entity_type="SERVICE",
        entity_id=svc_id,
        action="SERVICE_CREATE",
        source_ip=source_ip,
        details={"service_code": code, "name": clean_name, "tier": criticality_tier},
    )
    return db.fetchone("SELECT * FROM services WHERE id = %s", (svc_id,)) or {}


def update_service_status(
    db: DBConnection,
    *,
    service_id: int,
    lifecycle_status: str,
    actor_user_id: int,
    source_ip: str | None = None,
) -> dict[str, Any]:
    if lifecycle_status not in VALID_SERVICE_STATUSES:
        raise DomainError(f"Invalid status. Allowed: {', '.join(VALID_SERVICE_STATUSES)}", 400)
    svc = db.fetchone("SELECT * FROM services WHERE id = %s", (service_id,))
    if not svc:
        raise DomainError("Service not found.", 404)

    db.execute(
        "UPDATE services SET lifecycle_status = %s, updated_at = %s WHERE id = %s",
        (lifecycle_status, fmt_dt(utc_now()), service_id),
    )
    record_audit(
        db,
        actor_user_id=actor_user_id,
        entity_type="SERVICE",
        entity_id=service_id,
        action="SERVICE_STATUS_UPDATE",
        source_ip=source_ip,
        details={"from": svc["lifecycle_status"], "to": lifecycle_status},
    )
    return db.fetchone("SELECT * FROM services WHERE id = %s", (service_id,)) or {}


# ------------------------------------------------------------------------------
# SLA Policy Engine Operations
# ------------------------------------------------------------------------------


def list_sla_policies(db: DBConnection) -> list[dict[str, Any]]:
    return db.fetchall("SELECT * FROM sla_policies ORDER BY severity ASC")


def update_sla_policy(
    db: DBConnection,
    *,
    severity: str,
    ack_target_minutes: int,
    resolve_target_minutes: int,
    requires_rca: bool,
    actor_user_id: int,
    source_ip: str | None = None,
) -> dict[str, Any]:
    sev = severity.upper()
    if sev not in VALID_SEVERITIES:
        raise DomainError("Invalid severity.", 400)
    if ack_target_minutes < 1 or resolve_target_minutes < ack_target_minutes:
        raise DomainError("resolve_target_minutes must be >= ack_target_minutes (>= 1).", 400)

    policy = db.fetchone("SELECT * FROM sla_policies WHERE severity = %s", (sev,))
    if not policy:
        raise DomainError("SLA policy not found.", 404)

    db.execute(
        """
        UPDATE sla_policies
        SET ack_target_minutes = %s, resolve_target_minutes = %s, requires_rca = %s, updated_at = %s
        WHERE severity = %s
        """,
        (ack_target_minutes, resolve_target_minutes, 1 if requires_rca else 0, fmt_dt(utc_now()), sev),
    )
    record_audit(
        db,
        actor_user_id=actor_user_id,
        entity_type="SLA_POLICY",
        entity_id=int(policy["id"]),
        action="SLA_POLICY_UPDATE",
        source_ip=source_ip,
        details={
            "severity": sev,
            "ack_target_minutes": ack_target_minutes,
            "resolve_target_minutes": resolve_target_minutes,
            "requires_rca": requires_rca,
        },
    )
    return db.fetchone("SELECT * FROM sla_policies WHERE severity = %s", (sev,)) or {}


# ------------------------------------------------------------------------------
# Incident Lifecycle & Mandatory RCA Gate
# ------------------------------------------------------------------------------


def list_incidents(
    db: DBConnection,
    *,
    status: str | None = None,
    severity: str | None = None,
    service_id: int | None = None,
    breached_only: bool = False,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("i.status = %s")
        params.append(status.upper())
    if severity:
        clauses.append("i.severity = %s")
        params.append(severity.upper())
    if service_id:
        clauses.append("i.service_id = %s")
        params.append(int(service_id))
    if breached_only:
        clauses.append("(i.ack_sla_breached = 1 OR i.resolve_sla_breached = 1)")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = db.fetchall(
        f"""
        SELECT
            i.*,
            s.service_code,
            s.name AS service_name,
            s.criticality_tier,
            p.requires_rca,
            rep.full_name AS reporter_name,
            asg.full_name AS assignee_name
        FROM incidents i
        JOIN services s ON s.id = i.service_id
        JOIN sla_policies p ON p.id = i.sla_policy_id
        JOIN users rep ON rep.id = i.reported_by_user_id
        LEFT JOIN users asg ON asg.id = i.assigned_to_user_id
        {where}
        ORDER BY
            CASE WHEN i.status IN ('RESOLVED', 'CLOSED') THEN 1 ELSE 0 END ASC,
            i.resolve_due_at ASC,
            i.id DESC
        """,
        params,
    )
    now = utc_now()
    for row in rows:
        _attach_live_sla_fields(row, now)
    return rows


def _attach_live_sla_fields(row: dict[str, Any], now: Any) -> None:
    resolve_due = parse_dt(row.get("resolve_due_at"))
    ack_due = parse_dt(row.get("ack_due_at"))
    status = row.get("status")

    if status not in ("RESOLVED", "CLOSED") and resolve_due is not None:
        remaining = int((resolve_due - now).total_seconds() // 60)
        row["resolve_minutes_remaining"] = remaining
        row["resolve_at_risk"] = remaining <= 30
        row["live_resolve_breached"] = remaining < 0 or bool(row.get("resolve_sla_breached"))
    else:
        row["resolve_minutes_remaining"] = None
        row["resolve_at_risk"] = False
        row["live_resolve_breached"] = bool(row.get("resolve_sla_breached"))

    if status == "OPEN" and ack_due is not None:
        row["live_ack_breached"] = now > ack_due or bool(row.get("ack_sla_breached"))
    else:
        row["live_ack_breached"] = bool(row.get("ack_sla_breached"))


def get_incident_detail(db: DBConnection, incident_id: int) -> dict[str, Any] | None:
    inc = db.fetchone(
        """
        SELECT
            i.*,
            s.service_code,
            s.name AS service_name,
            s.criticality_tier,
            s.owner_team,
            p.label AS severity_label,
            p.ack_target_minutes,
            p.resolve_target_minutes,
            p.requires_rca,
            rep.full_name AS reporter_name,
            rep.email AS reporter_email,
            asg.full_name AS assignee_name,
            asg.email AS assignee_email
        FROM incidents i
        JOIN services s ON s.id = i.service_id
        JOIN sla_policies p ON p.id = i.sla_policy_id
        JOIN users rep ON rep.id = i.reported_by_user_id
        LEFT JOIN users asg ON asg.id = i.assigned_to_user_id
        WHERE i.id = %s
        """,
        (incident_id,),
    )
    if not inc:
        return None

    _attach_live_sla_fields(inc, utc_now())
    inc["updates"] = db.fetchall(
        """
        SELECT
            iu.*,
            u.full_name AS author_name,
            u.role AS author_role
        FROM incident_updates iu
        JOIN users u ON u.id = iu.author_user_id
        WHERE iu.incident_id = %s
        ORDER BY iu.id ASC
        """,
        (incident_id,),
    )
    inc["rca"] = db.fetchone(
        """
        SELECT r.*, u.full_name AS submitter_name
        FROM rca_reports r
        JOIN users u ON u.id = r.submitted_by_user_id
        WHERE r.incident_id = %s
        """,
        (incident_id,),
    )
    inc["allowed_next_statuses"] = list(ALLOWED_TRANSITIONS.get(str(inc["status"]), ()))
    return inc


def create_incident(
    db: DBConnection,
    *,
    service_id: int,
    severity: str,
    title: str,
    description: str,
    reported_by_user_id: int,
    assigned_to_user_id: int | None = None,
    source_ip: str | None = None,
) -> dict[str, Any]:
    sev = severity.upper().strip()
    clean_title = title.strip()
    clean_desc = description.strip()

    if sev not in VALID_SEVERITIES:
        raise DomainError("Severity must be one of P1, P2, P3, P4.", 400)
    if not clean_title or len(clean_title) > 200:
        raise DomainError("Incident title is required (max 200 characters).", 400)
    if not clean_desc:
        raise DomainError("Incident technical description is required.", 400)

    svc = db.fetchone("SELECT id, service_code, lifecycle_status FROM services WHERE id = %s", (service_id,))
    if not svc:
        raise DomainError("Target service does not exist.", 404)
    if svc["lifecycle_status"] == "DECOMMISSIONED":
        raise DomainError("Cannot open incidents against a decommissioned service.", 409)

    policy = db.fetchone("SELECT * FROM sla_policies WHERE severity = %s", (sev,))
    if not policy:
        raise DomainError(f"No SLA policy configured for severity {sev}.", 500)

    if assigned_to_user_id:
        asg = db.fetchone("SELECT id FROM users WHERE id = %s AND is_active = 1", (assigned_to_user_id,))
        if not asg:
            raise DomainError("Selected assignee does not exist or is inactive.", 400)

    now = utc_now()
    ack_due = now + timedelta(minutes=int(policy["ack_target_minutes"]))
    resolve_due = now + timedelta(minutes=int(policy["resolve_target_minutes"]))
    tmp_key = f"TMP-{uuid.uuid4().hex[:16]}"

    inc_id = db.execute(
        """
        INSERT INTO incidents (
            incident_key, service_id, sla_policy_id, title, description,
            severity, status, reported_by_user_id, assigned_to_user_id,
            created_at, ack_due_at, resolve_due_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, 'OPEN', %s, %s, %s, %s, %s, %s)
        """,
        (
            tmp_key,
            service_id,
            int(policy["id"]),
            clean_title,
            clean_desc,
            sev,
            reported_by_user_id,
            assigned_to_user_id,
            fmt_dt(now),
            fmt_dt(ack_due),
            fmt_dt(resolve_due),
            fmt_dt(now),
        ),
    )

    incident_key = f"INC-{now.year}-{inc_id:04d}"
    db.execute("UPDATE incidents SET incident_key = %s WHERE id = %s", (incident_key, inc_id))

    db.execute(
        """
        INSERT INTO incident_updates (incident_id, author_user_id, previous_status, new_status, note, created_at)
        VALUES (%s, %s, NULL, 'OPEN', %s, %s)
        """,
        (
            inc_id,
            reported_by_user_id,
            f"Incident opened under {sev} SLA (Ack target: {policy['ack_target_minutes']}m, Resolve target: {policy['resolve_target_minutes']}m).",
            fmt_dt(now),
        ),
    )

    record_audit(
        db,
        actor_user_id=reported_by_user_id,
        entity_type="INCIDENT",
        entity_id=inc_id,
        action="INCIDENT_CREATE",
        source_ip=source_ip,
        details={"incident_key": incident_key, "service_code": svc["service_code"], "severity": sev},
    )
    return get_incident_detail(db, inc_id) or {}


def transition_incident_status(
    db: DBConnection,
    *,
    incident_id: int,
    new_status: str,
    note: str,
    actor_user_id: int,
    assigned_to_user_id: int | None = None,
    source_ip: str | None = None,
) -> dict[str, Any]:
    target = new_status.upper().strip()
    clean_note = note.strip()
    if not clean_note:
        raise DomainError("A worklog note explaining this status transition is required.", 400)

    inc = db.fetchone(
        """
        SELECT i.*, p.requires_rca
        FROM incidents i
        JOIN sla_policies p ON p.id = i.sla_policy_id
        WHERE i.id = %s
        """,
        (incident_id,),
    )
    if not inc:
        raise DomainError("Incident not found.", 404)

    current = str(inc["status"])
    allowed = ALLOWED_TRANSITIONS.get(current, ())
    if target not in allowed:
        raise DomainError(
            f"Invalid transition from {current} to {target}. Allowed next states: {', '.join(allowed) or 'None'}.",
            409,
        )

    # Mandatory RCA Closure Gate for P1/P2 (or any policy with requires_rca=1)
    if target == "CLOSED" and int(inc["requires_rca"]) == 1:
        rca = db.fetchone("SELECT id FROM rca_reports WHERE incident_id = %s", (incident_id,))
        if not rca:
            raise DomainError(
                f"Cannot close {inc['severity']} incident {inc['incident_key']} before submitting a Root Cause Analysis (RCA) report.",
                422,
            )

    now = utc_now()
    created_dt = parse_dt(inc["created_at"]) or now
    ack_due_dt = parse_dt(inc["ack_due_at"]) or now
    resolve_due_dt = parse_dt(inc["resolve_due_at"]) or now

    acknowledged_at = inc["acknowledged_at"]
    ack_breached = int(inc["ack_sla_breached"])
    resolved_at = inc["resolved_at"]
    resolve_breached = int(inc["resolve_sla_breached"])
    mttr_minutes = inc["mttr_minutes"]
    closed_at = inc["closed_at"]
    assignee_id = assigned_to_user_id if assigned_to_user_id is not None else inc["assigned_to_user_id"]

    if target == "ACKNOWLEDGED":
        if acknowledged_at is None:
            acknowledged_at = fmt_dt(now)
            ack_breached = 1 if now > ack_due_dt else 0
        if assignee_id is None:
            assignee_id = actor_user_id
    elif target == "RESOLVED":
        if acknowledged_at is None:
            acknowledged_at = fmt_dt(now)
            ack_breached = 1 if now > ack_due_dt else 0
        resolved_at = fmt_dt(now)
        mttr_minutes = max(0, int((now - created_dt).total_seconds() // 60))
        resolve_breached = 1 if now > resolve_due_dt else 0
    elif target == "CLOSED":
        closed_at = fmt_dt(now)
    elif target == "INVESTIGATING" and current == "RESOLVED":
        # Controlled reopen clears resolved_at so MTTR recalculates upon final fix
        resolved_at = None
        mttr_minutes = None

    db.execute(
        """
        UPDATE incidents
        SET status = %s,
            assigned_to_user_id = %s,
            acknowledged_at = %s,
            ack_sla_breached = %s,
            resolved_at = %s,
            resolve_sla_breached = %s,
            mttr_minutes = %s,
            closed_at = %s,
            updated_at = %s
        WHERE id = %s
        """,
        (
            target,
            assignee_id,
            acknowledged_at,
            ack_breached,
            resolved_at,
            resolve_breached,
            mttr_minutes,
            closed_at,
            fmt_dt(now),
            incident_id,
        ),
    )

    db.execute(
        """
        INSERT INTO incident_updates (incident_id, author_user_id, previous_status, new_status, note, created_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (incident_id, actor_user_id, current, target, clean_note, fmt_dt(now)),
    )

    record_audit(
        db,
        actor_user_id=actor_user_id,
        entity_type="INCIDENT",
        entity_id=incident_id,
        action="INCIDENT_STATUS_CHANGE",
        source_ip=source_ip,
        details={
            "incident_key": inc["incident_key"],
            "from": current,
            "to": target,
            "mttr_minutes": mttr_minutes,
            "resolve_sla_breached": bool(resolve_breached),
        },
    )
    return get_incident_detail(db, incident_id) or {}


def add_incident_update(
    db: DBConnection,
    *,
    incident_id: int,
    note: str,
    actor_user_id: int,
    source_ip: str | None = None,
) -> dict[str, Any]:
    clean_note = note.strip()
    if not clean_note:
        raise DomainError("Timeline update note cannot be empty.", 400)

    inc = db.fetchone("SELECT id, incident_key, status FROM incidents WHERE id = %s", (incident_id,))
    if not inc:
        raise DomainError("Incident not found.", 404)
    if inc["status"] == "CLOSED":
        raise DomainError("Cannot post worklog updates to a closed incident.", 409)

    now = fmt_dt(utc_now())
    upd_id = db.execute(
        """
        INSERT INTO incident_updates (incident_id, author_user_id, previous_status, new_status, note, created_at)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (incident_id, actor_user_id, inc["status"], inc["status"], clean_note, now),
    )
    record_audit(
        db,
        actor_user_id=actor_user_id,
        entity_type="INCIDENT",
        entity_id=incident_id,
        action="INCIDENT_WORKLOG_ADD",
        source_ip=source_ip,
        details={"incident_key": inc["incident_key"], "update_id": upd_id},
    )
    return db.fetchone("SELECT * FROM incident_updates WHERE id = %s", (upd_id,)) or {}


def save_rca_report(
    db: DBConnection,
    *,
    incident_id: int,
    root_cause_category: str,
    root_cause_summary: str,
    mitigation_steps: str,
    preventive_actions: str,
    actor_user_id: int,
    source_ip: str | None = None,
) -> dict[str, Any]:
    cat = root_cause_category.upper().strip()
    summary = root_cause_summary.strip()
    mitigation = mitigation_steps.strip()
    preventive = preventive_actions.strip()

    if cat not in VALID_RCA_CATEGORIES:
        raise DomainError(f"Invalid root_cause_category. Allowed: {', '.join(VALID_RCA_CATEGORIES)}", 400)
    if not summary or not mitigation or not preventive:
        raise DomainError("root_cause_summary, mitigation_steps, and preventive_actions are all required.", 400)

    inc = db.fetchone("SELECT id, incident_key, status FROM incidents WHERE id = %s", (incident_id,))
    if not inc:
        raise DomainError("Incident not found.", 404)

    now = fmt_dt(utc_now())
    existing = db.fetchone("SELECT id FROM rca_reports WHERE incident_id = %s", (incident_id,))
    if existing:
        db.execute(
            """
            UPDATE rca_reports
            SET root_cause_category = %s,
                root_cause_summary = %s,
                mitigation_steps = %s,
                preventive_actions = %s,
                submitted_by_user_id = %s,
                updated_at = %s
            WHERE incident_id = %s
            """,
            (cat, summary, mitigation, preventive, actor_user_id, now, incident_id),
        )
        action = "RCA_UPDATE"
    else:
        db.execute(
            """
            INSERT INTO rca_reports (
                incident_id, root_cause_category, root_cause_summary,
                mitigation_steps, preventive_actions, submitted_by_user_id, submitted_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (incident_id, cat, summary, mitigation, preventive, actor_user_id, now, now),
        )
        action = "RCA_SUBMIT"

    record_audit(
        db,
        actor_user_id=actor_user_id,
        entity_type="RCA_REPORT",
        entity_id=incident_id,
        action=action,
        source_ip=source_ip,
        details={"incident_key": inc["incident_key"], "category": cat},
    )
    return db.fetchone("SELECT * FROM rca_reports WHERE incident_id = %s", (incident_id,)) or {}
