"""Workstation launcher for running the CloudOps Incident & SLA Platform locally.

Uses SQLite locally when Docker/MySQL are not installed on the workstation while
preserving the exact 7-table schema, RBAC, SLA engine, RCA gate, and KPI analytics.
Production deployments (Docker Compose & AWS EC2) always run against MySQL 8.0.
"""

from __future__ import annotations

import os
import secrets
import sys
from datetime import timedelta

from app import create_app
from app.config import Config
from app.db import fmt_dt, utc_now
from app.security import hash_password
from app.services.incident_service import (
    create_incident,
    create_service,
    save_rca_report,
    transition_incident_status,
)


def bootstrap_workstation_workspace(app) -> tuple[str, str, str]:
    """Initialize realistic starter accounts, services, and incidents if DB is empty."""
    admin_pw = os.getenv("LOCAL_ADMIN_PASSWORD", "AdminLocal@2026")
    eng_pw = os.getenv("LOCAL_ENGINEER_PASSWORD", "EngineerLocal@2026")
    viewer_pw = os.getenv("LOCAL_VIEWER_PASSWORD", "ViewerLocal@2026")

    with app.db.transaction() as db:
        existing = db.fetchone("SELECT COUNT(*) AS cnt FROM users")
        if existing and int(existing["cnt"]) > 0:
            return admin_pw, eng_pw, viewer_pw

        now = fmt_dt(utc_now())
        admin_id = db.execute(
            "INSERT INTO users (full_name, email, password_hash, role, is_active, created_at, updated_at) VALUES (%s, %s, %s, 'ADMIN', 1, %s, %s)",
            ("CloudOps Lead", "admin@cloudops.internal", hash_password(admin_pw), now, now),
        )
        eng_id = db.execute(
            "INSERT INTO users (full_name, email, password_hash, role, is_active, created_at, updated_at) VALUES (%s, %s, %s, 'ENGINEER', 1, %s, %s)",
            ("On-Call SRE", "sre@cloudops.internal", hash_password(eng_pw), now, now),
        )
        db.execute(
            "INSERT INTO users (full_name, email, password_hash, role, is_active, created_at, updated_at) VALUES (%s, %s, %s, 'VIEWER', 1, %s, %s)",
            ("Engineering Director", "director@cloudops.internal", hash_password(viewer_pw), now, now),
        )

        # Register 4 realistic production services
        s_pay = create_service(
            db,
            service_code="SVC-PAY-01",
            name="Payments Checkout API",
            criticality_tier="TIER_1_CRITICAL",
            owner_team="Payments SRE",
            owner_user_id=admin_id,
            uptime_target_pct=99.95,
            actor_user_id=admin_id,
            source_ip="127.0.0.1",
        )
        s_auth = create_service(
            db,
            service_code="SVC-AUTH-01",
            name="Identity & SSO Gateway",
            criticality_tier="TIER_1_CRITICAL",
            owner_team="Security Platform",
            owner_user_id=admin_id,
            uptime_target_pct=99.99,
            actor_user_id=admin_id,
            source_ip="127.0.0.1",
        )
        s_rds = create_service(
            db,
            service_code="SVC-RDS-01",
            name="Primary Order Ledger MySQL",
            criticality_tier="TIER_1_CRITICAL",
            owner_team="Database Reliability",
            owner_user_id=eng_id,
            uptime_target_pct=99.95,
            actor_user_id=admin_id,
            source_ip="127.0.0.1",
        )
        s_rep = create_service(
            db,
            service_code="SVC-RPT-02",
            name="Nightly Billing Reports",
            criticality_tier="TIER_3_STANDARD",
            owner_team="Data Engineering",
            owner_user_id=eng_id,
            uptime_target_pct=99.50,
            actor_user_id=admin_id,
            source_ip="127.0.0.1",
        )

        # Closed P1 incident with completed RCA (produces real MTTA/MTTR/RCA analytics)
        inc1 = create_incident(
            db,
            service_id=int(s_pay["id"]),
            severity="P1",
            title="Elevated 502 errors behind ap-south-1a ALB target",
            description="Gunicorn worker pool exhausted during flash-sale traffic spike before ASG scale-out completed.",
            reported_by_user_id=eng_id,
            assigned_to_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc1["id"]),
            new_status="ACKNOWLEDGED",
            note="On-call SRE acknowledged via CloudWatch alarm and connected through AWS SSM.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc1["id"]),
            new_status="RESOLVED",
            note="ASG scaled to 3 nodes across AZs and proxy_read_timeout tuned; 502 rate returned to 0%.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        # Backdate realistic 6m MTTA and 38m MTTR for accurate KPI demonstration
        created_1 = utc_now() - timedelta(days=3, hours=4)
        db.execute(
            """
            UPDATE incidents
            SET created_at = %s, ack_due_at = %s, acknowledged_at = %s,
                resolve_due_at = %s, resolved_at = %s, mttr_minutes = 38,
                ack_sla_breached = 0, resolve_sla_breached = 0
            WHERE id = %s
            """,
            (
                fmt_dt(created_1),
                fmt_dt(created_1 + timedelta(minutes=15)),
                fmt_dt(created_1 + timedelta(minutes=6)),
                fmt_dt(created_1 + timedelta(minutes=120)),
                fmt_dt(created_1 + timedelta(minutes=38)),
                int(inc1["id"]),
            ),
        )
        save_rca_report(
            db,
            incident_id=int(inc1["id"]),
            root_cause_category="CONFIGURATION",
            root_cause_summary="Gunicorn worker timeout mismatched Nginx upstream timeout during peak traffic.",
            mitigation_steps="Scaled ASG to 3 nodes and aligned proxy_read_timeout to 30s.",
            preventive_actions="Lowered CPU target tracking threshold review and added load test to CI.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc1["id"]),
            new_status="CLOSED",
            note="Post-mortem approved by CloudOps Lead.",
            actor_user_id=admin_id,
            source_ip="127.0.0.1",
        )

        # Closed P2 Database incident with completed RCA
        inc2 = create_incident(
            db,
            service_id=int(s_rds["id"]),
            severity="P2",
            title="Slow query lock contention on order settlement table",
            description="Missing composite index caused query latency > 2.5s on primary MySQL instance.",
            reported_by_user_id=eng_id,
            assigned_to_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc2["id"]),
            new_status="ACKNOWLEDGED",
            note="Captured slow query digest via performance_schema.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc2["id"]),
            new_status="RESOLVED",
            note="Applied online composite index; p95 latency dropped from 2.6s to 18ms.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        created_2 = utc_now() - timedelta(days=1, hours=6)
        db.execute(
            """
            UPDATE incidents
            SET created_at = %s, ack_due_at = %s, acknowledged_at = %s,
                resolve_due_at = %s, resolved_at = %s, mttr_minutes = 64,
                ack_sla_breached = 0, resolve_sla_breached = 0
            WHERE id = %s
            """,
            (
                fmt_dt(created_2),
                fmt_dt(created_2 + timedelta(minutes=30)),
                fmt_dt(created_2 + timedelta(minutes=11)),
                fmt_dt(created_2 + timedelta(minutes=240)),
                fmt_dt(created_2 + timedelta(minutes=64)),
                int(inc2["id"]),
            ),
        )
        save_rca_report(
            db,
            incident_id=int(inc2["id"]),
            root_cause_category="DATABASE",
            root_cause_summary="Unindexed range scan on settlement timestamp triggered InnoDB row locks.",
            mitigation_steps="Added composite covering index online without table lock.",
            preventive_actions="Enforced EXPLAIN query review gate on all schema PRs.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc2["id"]),
            new_status="CLOSED",
            note="Verified zero lock waits across 24h peak window.",
            actor_user_id=admin_id,
            source_ip="127.0.0.1",
        )

        # Active P2 & P3 incidents for immediate live triage on dashboard
        inc3 = create_incident(
            db,
            service_id=int(s_auth["id"]),
            severity="P2",
            title="Intermittent token refresh latency in ap-south-1b",
            description="Client login token refresh calls exceeding 800ms p95 from ap-south-1b web node.",
            reported_by_user_id=eng_id,
            assigned_to_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc3["id"]),
            new_status="ACKNOWLEDGED",
            note="Acknowledged; running ss -tulnp and verify_health.sh over SSM.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )
        transition_incident_status(
            db,
            incident_id=int(inc3["id"]),
            new_status="INVESTIGATING",
            note="Profiling upstream connection pool reuse.",
            actor_user_id=eng_id,
            source_ip="127.0.0.1",
        )

        create_incident(
            db,
            service_id=int(s_rep["id"]),
            severity="P3",
            title="Delayed overnight CSV archive upload",
            description="Batch billing export finished 22 minutes behind schedule; no data loss.",
            reported_by_user_id=admin_id,
            assigned_to_user_id=None,
            source_ip="127.0.0.1",
        )

    return admin_pw, eng_pw, viewer_pw


def main() -> int:
    if os.getenv("APP_ENV", "local").strip().lower() == "production":
        print("Refusing to run local workstation launcher with APP_ENV=production.", file=sys.stderr)
        return 1

    os.environ.setdefault("APP_ENV", "local")
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "5000"))

    cfg = Config(
        app_env="local",
        secret_key=os.getenv("APP_SECRET_KEY", secrets.token_hex(32)),
        db_engine="sqlite",
        db_host="",
        db_port=3306,
        db_name="webappdb",
        db_user="appadmin",
        db_password="",
        sqlite_path=os.getenv("SQLITE_PATH", "cloudops.db"),
        db_connect_timeout=2,
        db_read_timeout=5,
        session_cookie_secure=False,
        initial_admin_email="",
        initial_admin_password="",
        initial_admin_name="",
        auto_init_db=True,
    )

    app = create_app(cfg)
    admin_pw, eng_pw, viewer_pw = bootstrap_workstation_workspace(app)

    print("=" * 72)
    print("  CloudOps Incident & SLA Management Platform (Local Workstation Mode)")
    print(f"  URL: http://{host}:{port}")
    print("-" * 72)
    print(f"  Admin    : admin@cloudops.internal    | {admin_pw}")
    print(f"  Engineer : sre@cloudops.internal      | {eng_pw}")
    print(f"  Viewer   : director@cloudops.internal | {viewer_pw}")
    print("=" * 72)

    app.run(host=host, port=port, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
