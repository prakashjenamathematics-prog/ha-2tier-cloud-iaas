# Product Requirements Document (PRD)

## CloudOps Incident & SLA Management Platform (`ha-2tier-cloud-iaas`)

| Field | Value |
| :--- | :--- |
| **Document ID** | PRD-001 |
| **Version** | 1.0 |
| **Status** | Approved Baseline |
| **Product Name** | CloudOps Incident & SLA Management Platform |
| **Target Infrastructure** | AWS Highly Available 2-Tier IaaS (VPC, ALB, Multi-AZ EC2 ASG, Private RDS MySQL 8.0) |

---

## 1. Executive Summary & Real-World Problem Statement

### The Problem
Engineering teams, managed service providers (MSPs), and university/enterprise IT operations frequently track production outages, server failures, and service disruptions using ad-hoc chat messages, emails, or static spreadsheets. This creates four concrete business and operational failures:

1. **Missed SLA Commitments:** Without automated response and resolution countdowns per severity level (`P1`–`P4`), teams discover SLA breaches only *after* clients or leadership complain.
2. **Unmeasured Downtime & Slow Recovery:** Organizations cannot accurately compute **MTTA (Mean Time to Acknowledge)**, **MTTR (Mean Time to Resolve)**, or per-service reliability trends when incident timelines are unstructured.
3. **Recurring Incidents:** Without enforcing structured **Root Cause Analysis (RCA)** and preventive action tracking for high-severity outages, the same failures repeat across releases.
4. **Single Point of Failure in Tooling & Missing Audit Trails:** Hosting operational tools on a single public server creates downtime right when the tool is needed most, and lacks the immutable audit trail required for ISO 27001 / SOC 2 operational governance.

### The Product Solution
**CloudOps Incident & SLA Management Platform** is a production-grade, Highly Available 2-Tier web application deployed on AWS IaaS. It provides a single system of record for registering critical services, logging and triaging production incidents, enforcing contractual SLA timers, capturing mandatory RCAs, and producing verifiable operational KPI reports—backed by a Multi-AZ AWS web tier and an isolated private MySQL database tier.

---

## 2. Result-Producing Model (Concrete Outputs & Business Value)

Unlike a demo or static status page, every user action in this system feeds a **structured relational data model** that produces measurable operational outputs:

| Operational Metric / Output | Formula / Derivation | Business Decision Enabled |
| :--- | :--- | :--- |
| **MTTA (Mean Time to Acknowledge)** | `AVG(TIMESTAMPDIFF(MINUTE, created_at, acknowledged_at))` | Measures on-call alerting speed and staffing gaps. |
| **MTTR (Mean Time to Resolve)** | `AVG(TIMESTAMPDIFF(MINUTE, created_at, resolved_at))` | Quantifies engineering recovery efficiency per service. |
| **Response SLA Compliance (%)** | `(Total Incidents - Ack Breached) / Total Incidents × 100` | Verifies contractual response guarantees by severity. |
| **Resolution SLA Compliance (%)** | `(Resolved Incidents - Resolve Breached) / Resolved × 100` | Generates auditable monthly SLA scorecards for leadership/clients. |
| **Service Reliability & Breach Queue** | Live query of open incidents sorted by `resolve_due_at ASC` | Prioritizes engineering work before breaches occur. |
| **RCA Completion Rate (%)** | `Closed P1/P2 with Verified RCA / Total Closed P1/P2 × 100` | Prevents recurring root causes through enforced post-mortems. |
| **Exportable Compliance Reports** | Downloadable CSV & JSON reports filtered by date range/service | Delivers audit-ready evidence for management reviews. |

---

## 3. Target Users & Role-Based Access Control (RBAC)

| Role | Primary Persona | Core Capabilities |
| :--- | :--- | :--- |
| **Admin** | Cloud Infrastructure Lead / IT Operations Manager | Manage users & roles, register/edit monitored services, configure `P1`–`P4` SLA policies, close incidents, export compliance reports, inspect audit logs. |
| **Engineer** | SRE / DevOps / Systems Engineer | Create incidents, acknowledge/assign ownership, post timeline worklogs, update lifecycle state, submit Root Cause Analysis (RCA) reports, view KPI dashboards. |
| **Viewer** | Executive Stakeholder / Client Account Manager | Read-only access to service catalog, active incident status, SLA compliance dashboards, and exported summary reports. |

---

## 4. Functional Requirements

### FR-01: Authentication & Role-Based Access Control
- Users authenticate with email and salted hashed passwords (PBKDF2-SHA256 / Werkzeug).
- Sessions are stateless-safe across multiple load-balanced EC2 nodes (signed HTTP-only cookies or DB-backed sessions).
- Every protected route enforces role permissions (`Admin`, `Engineer`, `Viewer`) and logs authentication/authorization events.

### FR-02: Service Catalog Management
- Admins register production services with unique service codes (e.g., `SVC-PAY-01`), criticality tier (`TIER_1_CRITICAL`, `TIER_2_HIGH`, `TIER_3_STANDARD`), owning team, and monthly uptime target (e.g., `99.90%`).
- Services can be set to `ACTIVE`, `MAINTENANCE`, or `DECOMMISSIONED` without breaking historical incident records.

### FR-03: Configurable SLA Policy Engine
- Defines exact response (`ack_target_minutes`) and resolution (`resolve_target_minutes`) budgets for each severity:
  - **P1 (Critical):** Acknowledge ≤ 15 min, Resolve ≤ 120 min (2 hours)
  - **P2 (High):** Acknowledge ≤ 30 min, Resolve ≤ 240 min (4 hours)
  - **P3 (Medium):** Acknowledge ≤ 120 min, Resolve ≤ 1,440 min (24 hours)
  - **P4 (Low):** Acknowledge ≤ 480 min, Resolve ≤ 4,320 min (72 hours)
- Upon incident creation, the system automatically computes and persists `ack_due_at` and `resolve_due_at`.

### FR-04: Incident Lifecycle & State Enforcement
- Supported states: `OPEN` → `ACKNOWLEDGED` → `INVESTIGATING` → `MITIGATED` → `RESOLVED` → `CLOSED` (with controlled reopen `RESOLVED` → `INVESTIGATING`).
- Moving to `ACKNOWLEDGED` automatically stamps `acknowledged_at` and evaluates `ack_sla_breached`.
- Moving to `RESOLVED` automatically stamps `resolved_at`, calculates total resolution duration (`mttr_minutes`), and evaluates `resolve_sla_breached`.

### FR-05: Chronological Investigation Timeline (`incident_updates`)
- Engineers record timestamped diagnostic notes, mitigation steps, and status transitions.
- Every status transition writes an atomic timeline entry so handoffs across shifts preserve full context.

### FR-06: Mandatory Root Cause Analysis (RCA) Gate
- For **P1** and **P2** incidents, the system **blocks transition to `CLOSED`** until a structured RCA record is submitted containing:
  - Root cause category (`INFRASTRUCTURE`, `APPLICATION`, `DATABASE`, `NETWORK`, `CONFIGURATION`, `HUMAN_ERROR`, `THIRD_PARTY`)
  - Technical root cause summary
  - Immediate mitigation taken
  - Preventive corrective actions & owner

### FR-07: Real-Time KPI Analytics & Report Export
- Live dashboard aggregates: Active P1/P2 count, SLA-at-risk queue, 30-day MTTA, 30-day MTTR, Overall SLA Compliance %, and per-service incident breakdown.
- Supports exporting filtered SLA compliance datasets as **CSV** and **JSON**.

### FR-08: Immutable Audit Trail
- Every mutating action (`CREATE`, `UPDATE`, `STATUS_CHANGE`, `RCA_SUBMIT`, `POLICY_UPDATE`, `EXPORT`) writes an append-only row to `audit_logs` capturing `actor_user_id`, `entity_type`, `entity_id`, `action`, `source_ip`, and `details_json`.

### FR-09: Infrastructure Health & Readiness Endpoints
- `GET /health`: Returns HTTP `200` web-tier liveness (with EC2 AZ, private IP, and DB reachability summary) for AWS ALB Target Group checks.
- `GET /ready`: Returns HTTP `200` when RDS MySQL is reachable and schema-ready, or `503` when degraded.

---

## 5. Non-Functional Requirements (NFR)

| ID | Category | Measurable Requirement |
| :--- | :--- | :--- |
| **NFR-01** | **High Availability** | Web tier runs ≥ 2 EC2 instances across 2 Availability Zones (`ap-south-1a`, `ap-south-1b`) behind an AWS ALB with automated ELB health replacement. |
| **NFR-02** | **Performance** | `p95` API/page response time < 300 ms under 50 concurrent users; database health/read queries capped at 2-second timeouts. |
| **NFR-03** | **Security & Isolation** | Zero public IPs on EC2/RDS; zero open SSH port 22; strict SG chaining (`alb-sg` → `web-sg` → `db-sg`); IMDSv2 required; parameterized SQL only; keyless AWS SSM admin access. |
| **NFR-04** | **Scalability** | Auto Scaling Group scales horizontally from 2 to 3 instances when average CPU utilization exceeds 70%. |
| **NFR-05** | **Data Durability & Recovery** | ACID InnoDB transactions on encrypted `gp3` RDS MySQL 8.0 with 7-day automated backups (RPO ≤ 5 min with PITR; Multi-AZ toggle available for production failover). |
| **NFR-06** | **Observability** | Structured Gunicorn/Flask logs via `journald` + scoped CloudWatch Log Group (14-day retention) and on-instance `verify_health.sh` diagnostics. |
| **NFR-07** | **Cost Governance** | Free-Tier aligned compute/DB (`t3.micro`, `db.t3.micro`), toggleable NAT Gateway (`enable_nat_gateway`), and single-command `terraform destroy` cleanup. |

---

## 6. Release Scope & Roadmap

| Phase | Scope | Status |
| :--- | :--- | :--- |
| **Phase 1: Cloud IaaS Foundation** | Modular Terraform VPC, Multi-AZ Subnets, NAT, SG Chaining, IAM/SSM, ALB, ASG, Private RDS MySQL, Nginx + Gunicorn + `systemd`, `verify_health.sh`. | Implemented |
| **Phase 2: Core Product Engine** | 7-table MySQL schema, RBAC Auth, Service Registry, SLA Policy Engine, Incident Lifecycle & Timeline, Mandatory RCA Gate, KPI Dashboard & CSV/JSON Export. | Specified (PRD/TRD/ERD/SDD ready for build) |
| **Phase 3: Enterprise Extensions** | ACM HTTPS/TLS on ALB, AWS Secrets Manager for DB credentials, RDS Multi-AZ, SNS/Webhook SLA breach notifications, S3+DynamoDB Terraform remote state. | Planned V2 |
