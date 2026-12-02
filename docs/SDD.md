# System Design Document (SDD)

## CloudOps Incident & SLA Management Platform (`ha-2tier-cloud-iaas`)

| Field | Value |
| :--- | :--- |
| **Document ID** | SDD-001 |
| **Version** | 1.0 |
| **Architecture Pattern** | Stateless Multi-AZ 2-Tier Cloud IaaS + Layered Web Backend |
| **Linked Docs** | [PRD.md](./PRD.md) \| [TRD.md](./TRD.md) \| [ERD.md](./ERD.md) |

---

## 1. System Architecture & Component View

```mermaid
flowchart TB
    Users["Operators: Admin / Engineer / Viewer"] -->|"HTTP :80"| IGW["Internet Gateway"]

    subgraph VPC["AWS Custom VPC (10.0.0.0/16) - ap-south-1"]
        subgraph Public["Public Subnets (AZ-a & AZ-b)"]
            ALB["Application Load Balancer (alb-sg:80)"]
            NAT["NAT Gateway + EIP (AZ-a)"]
        end

        subgraph PrivateWeb["Private App Subnets (AZ-a & AZ-b) - Auto Scaling Group (2-3 nodes)"]
            subgraph NodeA["EC2 Node A - ap-south-1a (web-sg)"]
                NgxA["Nginx Reverse Proxy :80"] --> AppA["Gunicorn + Flask App :5000 (systemd)"]
            end
            subgraph NodeB["EC2 Node B - ap-south-1b (web-sg)"]
                NgxB["Nginx Reverse Proxy :80"] --> AppB["Gunicorn + Flask App :5000 (systemd)"]
            end
        end

        subgraph PrivateDB["Private DB Subnets (AZ-a & AZ-b) - Isolated"]
            RDS["AWS RDS MySQL 8.0 (db-sg:3306, InnoDB 7-Table Schema)"]
        end
    end

    IGW --> ALB
    ALB -->|"Round-Robin + /health checks"| NgxA
    ALB -->|"Round-Robin + /health checks"| NgxB
    AppA -->|"Parameterized SQL :3306"| RDS
    AppB -->|"Parameterized SQL :3306"| RDS
    NodeA -.->|"APT / SSM / CW :443"| NAT
    NodeB -.->|"APT / SSM / CW :443"| NAT
    NAT -.-> IGW

    SSM["AWS SSM Session Manager"] -.->|"Keyless Ops & Migrations"| PrivateWeb
    CW["CloudWatch Logs (14-day retention)"] -.->|"Scoped Log Group"| PrivateWeb
```

---

## 2. Software Layered Architecture (Inside Flask Application)

Each EC2 node runs an identical, **stateless** Flask + Gunicorn application organized into four strict layers so any request can be served interchangeably by AZ-a or AZ-b:

```mermaid
flowchart LR
    Nginx["Nginx :80"] --> Routes["1. Presentation & API Blueprints (HTML UI + JSON REST)"]
    Routes --> Auth["2. Auth & RBAC Middleware (Signed Session + Role Guard)"]
    Auth --> Services["3. Domain Services Layer (IncidentEngine, SLACalculator, RCAGate, AnalyticsEngine, AuditLogger)"]
    Services --> Repo["4. Data Access Layer (PyMySQL Parameterized Queries + ACID Transactions)"]
    Repo --> MySQL["RDS MySQL 8.0 (:3306)"]
```

### Module Responsibilities
1. **Presentation & API Blueprints (`routes/`):**
   - `health_bp`: `/health` (ALB liveness) and `/ready` (DB + schema readiness).
   - `auth_bp`: Login/logout views and session token issuance.
   - `dashboard_bp`: Live operations dashboard, incident detail timeline, RCA form, and CSV/JSON export.
   - `api_bp`: RESTful endpoints for services, SLA policies, incidents, updates, RCAs, KPIs, and audit logs.
2. **Auth & RBAC Middleware (`security/`):**
   - Validates signed HTTP-only session cookies using `APP_SECRET_KEY` shared across all ASG instances.
   - Decorators `@login_required` and `@roles_required("ADMIN", "ENGINEER")` enforce least privilege before business logic runs.
3. **Domain Services (`services/`):**
   - **`SLACalculator`:** Fetches `sla_policies` by severity, computes `ack_due_at` and `resolve_due_at` in UTC at creation, evaluates `ack_sla_breached` on acknowledgment, and evaluates `resolve_sla_breached` + `mttr_minutes` on resolution.
   - **`IncidentEngine`:** Validates allowed state transitions and coordinates atomic multi-table writes (`incidents` + `incident_updates` + `audit_logs`).
   - **`RCAGate`:** Enforces that `P1`/`P2` incidents (`sla_policies.requires_rca = 1`) cannot transition to `CLOSED` unless a valid `rca_reports` row exists.
   - **`AnalyticsEngine`:** Executes indexed SQL aggregations to generate live MTTA, MTTR, SLA compliance percentages, and exportable CSV/JSON scorecards.
   - **`AuditLogger`:** Writes immutable JSON-annotated records to `audit_logs` on every mutating transaction.
4. **Data Access Layer (`db/`):**
   - Manages short-timeout PyMySQL connections (`connect_timeout=2`, `read_timeout=5`), context-managed `BEGIN / COMMIT / ROLLBACK`, and strictly parameterized queries.

---

## 3. Incident Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> OPEN : Engineer/Admin logs incident (SLA timers start)
    OPEN --> ACKNOWLEDGED : On-call claims incident (stamps acknowledged_at, checks Ack SLA)
    ACKNOWLEDGED --> INVESTIGATING : Diagnostics begin
    INVESTIGATING --> MITIGATED : Temporary fix restores service
    INVESTIGATING --> RESOLVED : Permanent fix deployed (stamps resolved_at, computes MTTR & Resolve SLA)
    MITIGATED --> RESOLVED : Root fix confirmed (stamps resolved_at, computes MTTR & Resolve SLA)
    RESOLVED --> INVESTIGATING : Regression detected (reopened with audit note)
    RESOLVED --> CLOSED : RCA Gate passed (mandatory RCA for P1/P2; optional for P3/P4)
    CLOSED --> [*]
```

### State Transition Guard Rules
- Invalid jumps (e.g., `OPEN` → `CLOSED` directly) return `HTTP 409 Conflict`.
- `OPEN` → `ACKNOWLEDGED` sets `acknowledged_at = UTC_TIMESTAMP()` and `ack_sla_breached = (acknowledged_at > ack_due_at)`.
- `*` → `RESOLVED` sets `resolved_at = UTC_TIMESTAMP()`, `mttr_minutes = TIMESTAMPDIFF(MINUTE, created_at, resolved_at)`, and `resolve_sla_breached = (resolved_at > resolve_due_at)`.
- `RESOLVED` → `CLOSED` checks `sla_policies.requires_rca`; if `1` and no row exists in `rca_reports` for `incident_id`, the API rejects closure with `HTTP 422 Unprocessable Entity` prompting RCA submission.

---

## 4. Core Workflow Sequence Diagrams

### 4.1 Incident Creation & Atomic SLA Deadline Assignment

```mermaid
sequenceDiagram
    actor Eng as On-Call Engineer
    participant ALB as AWS ALB (Public Subnet)
    participant WebA as EC2 AZ-a (Nginx + Flask)
    participant DB as Private RDS MySQL 8.0

    Eng->>ALB: POST /api/incidents (service_id, severity=P1, title, description)
    ALB->>WebA: Forward HTTP :80 (alb-sg -> web-sg)
    WebA->>WebA: Verify signed session & ENGINEER/ADMIN role
    WebA->>DB: BEGIN TRANSACTION
    WebA->>DB: SELECT * FROM sla_policies WHERE severity = 'P1'
    DB-->>WebA: ack_target=15m, resolve_target=120m, requires_rca=1
    WebA->>WebA: Compute ack_due_at = now+15m, resolve_due_at = now+120m
    WebA->>DB: INSERT INTO incidents (...)
    WebA->>DB: INSERT INTO incident_updates (new_status='OPEN', note='Incident opened')
    WebA->>DB: INSERT INTO audit_logs (action='INCIDENT_CREATE', ...)
    WebA->>DB: COMMIT
    DB-->>WebA: Commit OK (incident_key=INC-2026-0001)
    WebA-->>ALB: 201 Created (incident JSON + SLA countdown)
    ALB-->>Eng: 201 Created
```

### 4.2 Cross-AZ Resolution, Mandatory RCA Gate & KPI Calculation

```mermaid
sequenceDiagram
    actor Eng as On-Call Engineer
    participant ALB as AWS ALB (Public Subnet)
    participant WebB as EC2 AZ-b (Nginx + Flask)
    participant DB as Private RDS MySQL 8.0

    Note over Eng,WebB: Next request lands on AZ-b seamlessly because sessions are stateless

    Eng->>ALB: PATCH /api/incidents/1/status (status=RESOLVED, note='Rolled back bad config')
    ALB->>WebB: Forward HTTP :80
    WebB->>DB: UPDATE incidents SET status='RESOLVED', resolved_at=NOW(), mttr_minutes=..., resolve_sla_breached=...
    WebB->>DB: INSERT INTO incident_updates & audit_logs
    DB-->>WebB: Committed
    WebB-->>Eng: 200 OK (MTTR=42 min, Resolve SLA=Met)

    Eng->>ALB: PUT /api/incidents/1/rca (category='CONFIGURATION', summary, mitigation, preventive_actions)
    ALB->>WebB: Forward HTTP :80
    WebB->>DB: UPSERT rca_reports + INSERT audit_logs
    WebB-->>Eng: 200 OK (RCA Recorded)

    Eng->>ALB: PATCH /api/incidents/1/status (status=CLOSED)
    ALB->>WebB: Forward HTTP :80
    WebB->>DB: Verify rca_reports EXISTS for P1 incident -> PASS
    WebB->>DB: UPDATE incidents SET status='CLOSED', closed_at=NOW()
    WebB-->>Eng: 200 OK (Incident Closed; KPIs & Compliance Reports Updated)
```

---

## 5. High Availability, Failure Modes & Recovery Matrix

| Failure Scenario | Automatic System Behavior | Impact on Users | Recovery Mechanism |
| :--- | :--- | :--- | :--- |
| **Gunicorn worker crashes** | `systemd` (`Restart=always`, `RestartSec=3`) restarts `webapp.service` in 3 seconds. | Near-zero (other EC2 node handles ALB traffic). | Automatic via `systemd`. |
| **Entire EC2 instance fails** | ALB marks target unhealthy after 3 failed `/health` checks (90s max) and drains traffic to healthy AZ node. | Zero downtime (traffic routed to surviving AZ). | ASG (`ELB` health check) terminates & launches replacement instance automatically. |
| **Availability Zone `ap-south-1a` outage** | ALB stops routing to AZ-a targets; AZ-b instance absorbs traffic; ASG launches replacement in healthy AZ. | Degraded capacity briefly, service remains available. | Multi-AZ ALB + ASG rebalancing. |
| **Traffic / CPU spike (> 70%)** | ASG Target Tracking policy launches 3rd EC2 instance (`max_size = 3`) behind ALB. | Stable latency under load. | Automatic scale-out and scale-in. |
| **Brief RDS maintenance / reboot** | `/health` stays HTTP `200` (preventing ASG thrashing); `/ready` returns `503`; UI shows degraded DB banner gracefully. | Temporary read/write pause only; web fleet stays intact. | Automatic reconnect once RDS returns (or automatic 60–120s failover when `db_multi_az = true`). |

---

## 6. Security Architecture & Threat Mitigations

| Threat Vector | Architectural Mitigation Implemented |
| :--- | :--- |
| **Direct Internet attack on EC2 or RDS** | Both tiers reside in private subnets with `map_public_ip_on_launch = false` and `publicly_accessible = false`. |
| **SSH Brute-Force / Leaked `.pem` Keys** | Port 22 is completely closed; remote shell uses AWS SSM Session Manager governed by IAM + CloudTrail. |
| **Lateral VPC movement to Database** | `db-sg` accepts TCP `3306` exclusively from `web-sg` ID; `private_db` route table has no internet/NAT route. |
| **SSRF Metadata Credential Theft** | Launch Template requires IMDSv2 (`http_tokens = "required"`, `hop_limit = 1`). |
| **SQL Injection** | 100% PyMySQL parameterized queries (`%s`); strict input validation on enums, IDs, and lengths. |
| **Privilege Escalation / Unauthorized Mutation** | Server-side RBAC decorators (`Admin`, `Engineer`, `Viewer`) + immutable `audit_logs` on every write. |
| **Credential Leakage in Code / Logs** | Secrets injected via `TF_VAR_*` / `/etc/webapp.env` (`chmod 600`); `.gitignore` blocks `.tfvars`/`.env`; error handlers sanitize DB exceptions. |

---

## 7. End-to-End Execution & Operational Lifecycle

1. **Provision Infrastructure (`terraform apply`):** Terraform builds the VPC, 6 subnets, IGW, NAT Gateway, chained Security Groups, IAM/SSM profile, private RDS MySQL 8.0, ALB, and 2-node Multi-AZ ASG.
2. **Automated Bootstrapping (`user_data.sh`):** Each Ubuntu 24.04 EC2 node automatically installs Nginx + Python venv + Flask/Gunicorn/PyMySQL, writes `/etc/webapp.env` (`chmod 600`), enables `webapp.service` and `nginx.service`, and installs `/usr/local/bin/verify_health.sh`.
3. **Database Schema Initialization:** Idempotent MySQL 8.0 schema DDL creates the 7 relational tables and seeds `P1`–`P4` SLA policies.
4. **Operational Usage (Producing Results):**
   - Admins register monitored services and configure SLA policies.
   - Engineers log, acknowledge, update, resolve outages, and submit mandatory P1/P2 RCAs.
   - Leadership & Viewers monitor live SLA breach queues, view real-time MTTA/MTTR/SLA Compliance %, and export audit-ready CSV/JSON reports.
5. **Continuous Verification:** Operators connect via `aws ssm start-session` and run `sudo /usr/local/bin/verify_health.sh` to validate sockets, HTTP paths, `systemd` services, RDS TCP connectivity, and host resources.
