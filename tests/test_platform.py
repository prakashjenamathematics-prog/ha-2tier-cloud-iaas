"""End-to-end integration tests for CloudOps Incident & SLA Management Platform."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from app.config import Config
from app.security import hash_password


class CloudOpsPlatformTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_file = str(Path(self.tmp_dir.name) / "test_cloudops.db")

        cfg = Config(
            app_env="test",
            secret_key="test-shared-secret-key-at-least-32-chars-long",
            db_engine="sqlite",
            db_host="",
            db_port=3306,
            db_name="webappdb",
            db_user="appadmin",
            db_password="",
            sqlite_path=self.db_file,
            db_connect_timeout=2,
            db_read_timeout=5,
            session_cookie_secure=False,
            initial_admin_email="admin@cloudops.internal",
            initial_admin_password="AdminPassword123!",
            initial_admin_name="Lead Admin",
            auto_init_db=True,
        )
        self.app = create_app(cfg)
        self.client = self.app.test_client()

        # Provision Engineer and Viewer accounts directly for RBAC testing
        with self.app.db.transaction() as db:
            db.execute(
                """
                INSERT INTO users (full_name, email, password_hash, role, is_active)
                VALUES (%s, %s, %s, 'ENGINEER', 1)
                """,
                ("On-Call SRE", "sre@cloudops.internal", hash_password("EngineerPass123!")),
            )
            db.execute(
                """
                INSERT INTO users (full_name, email, password_hash, role, is_active)
                VALUES (%s, %s, %s, 'VIEWER', 1)
                """,
                ("Stakeholder Viewer", "viewer@cloudops.internal", hash_password("ViewerPass123!")),
            )

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _login(self, email: str, password: str) -> None:
        resp = self.client.post("/api/auth/login", json={"email": email, "password": password})
        self.assertEqual(resp.status_code, 200, f"Login failed: {resp.get_data(as_text=True)}")

    def test_health_and_ready_endpoints(self) -> None:
        with patch("app.metadata._get_imds_token", return_value=None):
            h = self.client.get("/health")
            self.assertEqual(h.status_code, 200)
            h_data = h.get_json()
            self.assertEqual(h_data["status"], "healthy")
            self.assertEqual(h_data["database"]["tables_found"], 7)

            r = self.client.get("/ready")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.get_json()["database"]["schema_ready"])

    def test_rbac_enforcement_and_auth_rejection(self) -> None:
        # Unauthenticated API call -> 401
        self.assertEqual(self.client.get("/api/incidents").status_code, 401)
        # Wrong password -> 401
        bad = self.client.post(
            "/api/auth/login",
            json={"email": "admin@cloudops.internal", "password": "WrongPassword!"},
        )
        self.assertEqual(bad.status_code, 401)

        # Viewer cannot create services, incidents, or view audit logs
        self._login("viewer@cloudops.internal", "ViewerPass123!")
        self.assertEqual(
            self.client.post("/api/services", json={"service_code": "SVC-01", "name": "Test"}).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/audit-logs").status_code, 403)
        self.assertEqual(self.client.get("/api/reports/kpi").status_code, 200)

        # Engineer cannot create services or view audit logs
        self._login("sre@cloudops.internal", "EngineerPass123!")
        self.assertEqual(
            self.client.post("/api/services", json={"service_code": "SVC-01", "name": "Test"}).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/audit-logs").status_code, 403)

    def test_full_incident_sla_rca_gate_kpi_and_csv_export(self) -> None:
        # 1. Admin registers a Tier-1 critical service and verifies SLA policies
        self._login("admin@cloudops.internal", "AdminPassword123!")
        svc_resp = self.client.post(
            "/api/services",
            json={
                "service_code": "SVC-PAY-01",
                "name": "Payments Gateway API",
                "criticality_tier": "TIER_1_CRITICAL",
                "owner_team": "Platform SRE",
                "uptime_target_pct": 99.95,
            },
        )
        self.assertEqual(svc_resp.status_code, 201)
        service_id = svc_resp.get_json()["service"]["id"]

        # Duplicate service code rejected with 409
        dup_resp = self.client.post(
            "/api/services",
            json={
                "service_code": "SVC-PAY-01",
                "name": "Duplicate",
                "criticality_tier": "TIER_1_CRITICAL",
                "owner_team": "Platform SRE",
            },
        )
        self.assertEqual(dup_resp.status_code, 409)

        policies = self.client.get("/api/sla-policies").get_json()["sla_policies"]
        self.assertEqual(len(policies), 4)
        p1 = next(p for p in policies if p["severity"] == "P1")
        self.assertEqual(p1["ack_target_minutes"], 15)
        self.assertEqual(p1["resolve_target_minutes"], 120)
        self.assertEqual(p1["requires_rca"], 1)

        # 2. Engineer opens a P1 incident (SLA deadlines computed automatically)
        self._login("sre@cloudops.internal", "EngineerPass123!")
        inc_resp = self.client.post(
            "/api/incidents",
            json={
                "service_id": service_id,
                "severity": "P1",
                "title": "Checkout 502 spike in ap-south-1a",
                "description": "ALB target group reported upstream 502 errors after config rollout.",
            },
        )
        self.assertEqual(inc_resp.status_code, 201)
        inc = inc_resp.get_json()["incident"]
        inc_id = inc["id"]
        self.assertTrue(inc["incident_key"].startswith("INC-"))
        self.assertEqual(inc["status"], "OPEN")
        self.assertIsNotNone(inc["ack_due_at"])
        self.assertIsNotNone(inc["resolve_due_at"])

        # 3. Invalid state jump (OPEN -> CLOSED) rejected with 409
        bad_jump = self.client.patch(
            f"/api/incidents/{inc_id}/status",
            json={"status": "CLOSED", "note": "Trying to bypass lifecycle"},
        )
        self.assertEqual(bad_jump.status_code, 409)

        # 4. Valid progression: OPEN -> ACKNOWLEDGED -> INVESTIGATING -> RESOLVED
        ack = self.client.patch(
            f"/api/incidents/{inc_id}/status",
            json={"status": "ACKNOWLEDGED", "note": "On-call SRE acknowledged alert via SSM"},
        )
        self.assertEqual(ack.status_code, 200)
        self.assertIsNotNone(ack.get_json()["incident"]["acknowledged_at"])
        self.assertEqual(ack.get_json()["incident"]["ack_sla_breached"], 0)

        inv = self.client.patch(
            f"/api/incidents/{inc_id}/status",
            json={"status": "INVESTIGATING", "note": "Inspecting Gunicorn journald logs"},
        )
        self.assertEqual(inv.status_code, 200)

        upd = self.client.post(
            f"/api/incidents/{inc_id}/updates",
            json={"note": "Identified Nginx upstream timeout regression; rolling back release."},
        )
        self.assertEqual(upd.status_code, 201)

        res = self.client.patch(
            f"/api/incidents/{inc_id}/status",
            json={"status": "RESOLVED", "note": "Rolled back release; /health and /ready 200 across both AZs"},
        )
        self.assertEqual(res.status_code, 200)
        resolved_inc = res.get_json()["incident"]
        self.assertIsNotNone(resolved_inc["resolved_at"])
        self.assertIsNotNone(resolved_inc["mttr_minutes"])
        self.assertEqual(resolved_inc["resolve_sla_breached"], 0)

        # 5. Mandatory RCA Gate: closing P1 without RCA MUST fail with HTTP 422
        blocked_close = self.client.patch(
            f"/api/incidents/{inc_id}/status",
            json={"status": "CLOSED", "note": "Attempting closure before RCA"},
        )
        self.assertEqual(blocked_close.status_code, 422)

        # Submit structured RCA
        rca_resp = self.client.put(
            f"/api/incidents/{inc_id}/rca",
            json={
                "root_cause_category": "CONFIGURATION",
                "root_cause_summary": "Nginx proxy_read_timeout misconfigured below DB query ceiling.",
                "mitigation_steps": "Reverted Nginx configuration and reloaded service via rolling refresh.",
                "preventive_actions": "Added automated nginx -t and synthetic latency checks to CI pipeline.",
            },
        )
        self.assertEqual(rca_resp.status_code, 200)

        # Now closure succeeds
        closed = self.client.patch(
            f"/api/incidents/{inc_id}/status",
            json={"status": "CLOSED", "note": "RCA reviewed and verified; closing incident"},
        )
        self.assertEqual(closed.status_code, 200)
        self.assertEqual(closed.get_json()["incident"]["status"], "CLOSED")

        # 6. Verify Result-Producing KPI Engine, CSV Export & Immutable Audit Trail
        self._login("admin@cloudops.internal", "AdminPassword123!")
        kpi_resp = self.client.get("/api/reports/kpi?days=30")
        self.assertEqual(kpi_resp.status_code, 200)
        kpi_data = kpi_resp.get_json()
        self.assertEqual(kpi_data["kpis"]["total_incidents"], 1)
        self.assertEqual(kpi_data["kpis"]["active_incidents"], 0)
        self.assertEqual(kpi_data["kpis"]["resolve_sla_compliance_pct"], 100.0)
        self.assertEqual(kpi_data["kpis"]["rca_completion_pct"], 100.0)
        self.assertEqual(len(kpi_data["service_scorecard"]), 1)
        self.assertEqual(len(kpi_data["severity_breakdown"]), 4)
        self.assertEqual(kpi_data["rca_breakdown"][0]["root_cause_category"], "CONFIGURATION")

        csv_resp = self.client.get("/api/reports/export?format=csv&days=30")
        self.assertEqual(csv_resp.status_code, 200)
        csv_text = csv_resp.get_data(as_text=True)
        self.assertIn("SVC-PAY-01", csv_text)
        self.assertIn("CONFIGURATION", csv_text)

        audit_resp = self.client.get("/api/audit-logs")
        self.assertEqual(audit_resp.status_code, 200)
        actions = [row["action"] for row in audit_resp.get_json()["audit_logs"]]
        for expected in ("SERVICE_CREATE", "INCIDENT_CREATE", "INCIDENT_STATUS_CHANGE", "RCA_SUBMIT", "COMPLIANCE_REPORT_EXPORT"):
            self.assertIn(expected, actions)

        # 7. Verify server-rendered UI views return 200 without leaking secrets
        for path in ("/", "/incidents", "/incidents/new", f"/incidents/{inc_id}", "/services", "/reports", "/users", "/audit", "/system-health"):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200, f"Page {path} failed with {page.status_code}")
            html = page.get_data(as_text=True)
            self.assertNotIn("AdminPassword123!", html)
            self.assertNotIn("EngineerPass123!", html)


if __name__ == "__main__":
    unittest.main()
