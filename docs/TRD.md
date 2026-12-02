# Technical Requirements Document (TRD)

## CloudOps Incident & SLA Management Platform (`ha-2tier-cloud-iaas`)

| Field | Value |
| :--- | :--- |
| **Document ID** | TRD-001 |
| **Version** | 1.0 |
| **Linked PRD** | [PRD.md](./PRD.md) |
| **Cloud Provider & Region** | AWS (`ap-south-1`: `ap-south-1a`, `ap-south-1b`) |

---

## 1. Technology Stack Specification

| Layer | Technology | Version / Spec | Engineering Rationale |
| :--- | :--- | :--- | :--- |
| **Infrastructure as Code** | Terraform + AWS Provider | `>= 1.5.0` / `~> 5.0` | Declarative, reproducible multi-AZ provisioning with drift detection and clean teardown. |
| **Operating System** | Ubuntu Server LTS | `24.04 LTS` (Noble, `amd64`) | Canonical official AMI with pre-installed `amazon-ssm-agent` and 5-year security support. |
| **Reverse Proxy** | Nginx | Ubuntu package (`1.24+`) | Handles HTTP buffering, security headers, slow-client isolation, and local proxying to port `5000`. |
| **WSGI App Server** | Gunicorn (`systemd`) | `23.0.0` (2 workers × 2 threads) | Production multi-worker WSGI server managed by hardened `webapp.service` unit under unprivileged user `webapp`. |
| **Backend Framework** | Python + Flask | Python `3.12` / Flask `3.1.0` | Lightweight, modular blueprint architecture with zero ORM overhead and explicit SQL control. |
| **Database Driver** | PyMySQL | `1.1.1` | Pure-Python MySQL 8.0 driver with parameterized prepared queries and strict connect/read timeouts. |
| **Database Engine** | AWS RDS MySQL | `8.0` (`db.t3.micro`, `gp3` encrypted) | Managed ACID relational database isolated in private DB subnets with automated 7-day backups. |
| **Remote Administration** | AWS SSM Session Manager | `AmazonSSMManagedInstanceCore` | Eliminates public SSH port 22, bastion hosts, and `.pem` key management; full CloudTrail auditing. |
| **Logging & Diagnostics** | `journald` + CloudWatch Logs + Bash | 14-day retention / `verify_health.sh` | Scoped least-privilege log shipping and deterministic host/socket/DB verification. |

---

## 2. VPC Network & Routing Specification

### Subnet Layout (`10.0.0.0/16`)

| Subnet Tier | Availability Zone | CIDR Block | Auto Public IP | Route Table Target (`0.0.0.0/0`) | Hosted Resources |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **Public** | `ap-south-1a` | `10.0.1.0/24` | Yes | Internet Gateway (`igw`) | ALB Node A, NAT Gateway + EIP |
| **Public** | `ap-south-1b` | `10.0.2.0/24` | Yes | Internet Gateway (`igw`) | ALB Node B |
| **Private App** | `ap-south-1a` | `10.0.11.0/24` | **No** | NAT Gateway (when `enable_nat_gateway=true`) | EC2 Web Instances (ASG) |
| **Private App** | `ap-south-1b` | `10.0.12.0/24` | **No** | NAT Gateway (when `enable_nat_gateway=true`) | EC2 Web Instances (ASG) |
| **Private DB** | `ap-south-1a` | `10.0.21.0/24` | **No** | **None (Local VPC only)** | RDS Primary (Subnet Group) |
| **Private DB** | `ap-south-1b` | `10.0.22.0/24` | **No** | **None (Local VPC only)** | RDS Standby / Subnet Group |

- **VPC DNS:** `enable_dns_support = true` and `enable_dns_hostnames = true` are mandatory so private EC2 nodes resolve the RDS private DNS endpoint and AWS SSM service endpoints.

---

## 3. Security, Firewall & IAM Technical Controls

### Security Group Chaining Matrix

| Security Group | Direction | Protocol / Port | Source / Destination | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `alb-sg` | Inbound | TCP `80` | `var.allowed_alb_ingress_cidr` (`0.0.0.0/0`) | Public web traffic to ALB |
| `alb-sg` | Outbound | TCP `80` | `web-sg` (SG ID reference) | Forward HTTP strictly to registered web nodes |
| `web-sg` | Inbound | TCP `80` | `alb-sg` (SG ID reference) | Accept traffic **only** from ALB (no port 22 SSH) |
| `web-sg` | Outbound | TCP `3306` | `db-sg` (SG ID reference) | Query private RDS MySQL tier |
| `web-sg` | Outbound | TCP `443` | `0.0.0.0/0` | AWS SSM Agent, CloudWatch Logs, HTTPS APT/PyPI |
| `web-sg` | Outbound | TCP `80` | `0.0.0.0/0` | Ubuntu EC2 regional APT mirrors |
| `db-sg` | Inbound | TCP `3306` | `web-sg` (SG ID reference) | Accept MySQL traffic **only** from web tier |
| `db-sg` | Outbound | **None** | **None** | Zero outbound initiation; stateful return traffic allowed |

### IAM Least-Privilege Specification
- **Trust Policy:** `ec2.amazonaws.com` (`sts:AssumeRole`).
- **Managed Policy:** `arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore`.
- **Inline Policy (`cw-logs-minimal`):** Allows only `logs:CreateLogStream`, `logs:PutLogEvents`, and `logs:DescribeLogStreams` restricted strictly to `aws_cloudwatch_log_group.webapp.arn` and `${arn}:*`.

### Application & Host Hardening Requirements
1. **IMDSv2 Enforcement:** Launch Template sets `http_tokens = "required"` and `http_put_response_hop_limit = 1`, preventing SSRF attacks from exfiltrating instance credentials.
2. **Stateless Multi-AZ Sessions:** Because the ALB distributes requests across EC2 instances in `ap-south-1a` and `ap-south-1b` without sticky sessions, Flask MUST store session state either in HMAC-signed cookies (using a shared `APP_SECRET_KEY` injected across all ASG instances) or in a MySQL sessions table—never in local server RAM or local disk.
3. **Database Security:** Every SQL statement MUST use PyMySQL bound parameters (`%s`)—never string interpolation. Passwords stored in `users.password_hash` MUST use `werkzeug.security.generate_password_hash` (`pbkdf2:sha256:600000`).
4. **Systemd Sandboxing:** `webapp.service` runs under non-login system user `webapp` with `NoNewPrivileges=true`, `PrivateTmp=true`, `ProtectSystem=strict`, `ProtectHome=true`, and `/etc/webapp.env` restricted to `chmod 0600`.
5. **Secrets Hygiene:** No AWS keys, `APP_SECRET_KEY`, or `DB_PASSWORD` may ever be committed to Git. Provide secrets via `TF_VAR_*` environment variables (and AWS Secrets Manager in V2).

---

## 4. Compute, Scaling & Health Check Technical Requirements

- **AMI Selection:** Dynamic `data "aws_ami" "ubuntu"` lookup owned by Canonical (`099720109477`) matching `ubuntu-noble-24.04-amd64-server-*`.
- **Root Storage:** 20 GiB `gp3`, `encrypted = true`, `delete_on_termination = true`.
- **Auto Scaling Group:**
  - Capacity: `min_size = 2`, `desired_capacity = 2`, `max_size = 3`.
  - Health Check: `health_check_type = "ELB"`, `health_check_grace_period = 300` seconds.
  - Scaling Policy: `TargetTrackingScaling` maintaining `ASGAverageCPUUtilization = 70.0%`.
  - Rolling Updates: `instance_refresh` (`strategy = "Rolling"`, `min_healthy_percentage = 50`).
- **ALB Target Group Health Probe:**
  - Endpoint: `GET /health` on port `80` (proxied by Nginx to Gunicorn `127.0.0.1:5000`).
  - Criteria: HTTP `200`, `interval = 30s`, `timeout = 5s`, `healthy_threshold = 2`, `unhealthy_threshold = 3`.
  - **Architectural Rule:** `/health` verifies web-tier liveness (returns `200` even during brief RDS maintenance so ASG does not terminate healthy web servers); `/ready` enforces end-to-end DB + schema readiness (`200` / `503`).

---

## 5. Database Engine & Schema Operations Requirements

- **Engine:** MySQL `8.0` InnoDB (`character_set_server = utf8mb4`, `collation_server = utf8mb4_unicode_ci`).
- **Isolation:** `publicly_accessible = false`, attached to `aws_db_subnet_group.main` spanning both private DB subnets.
- **Storage & Backup:** `20 GiB` encrypted `gp3` with autoscaling up to `50 GiB`, `backup_retention_period = 7` days, `auto_minor_version_upgrade = true`.
- **Schema Initialization & Migrations:** Idempotent SQL migration script (`schema.sql` using `CREATE TABLE IF NOT EXISTS` + `INSERT IGNORE` for default `P1`–`P4` SLA policies) executed safely during bootstrap or via a controlled `flask init-db` CLI command over SSM.
- **Connection Discipline:** Per-request short-lived connections (or small bounded pool) with `connect_timeout = 2s`, `read_timeout = 5s`, explicit `commit()` / `rollback()` transactions, and guaranteed `close()` in `finally` blocks.

---

## 6. REST & Web Endpoint Contract

| Method & Path | Auth / Role | Purpose | Success Response |
| :--- | :--- | :--- | :--- |
| `GET /health` | Public (ALB) | Web-tier liveness + AZ/IP/DB reachability JSON | `200 OK` |
| `GET /ready` | Public / Ops | Deep readiness (DB reachable & schema valid) | `200 OK` / `503` |
| `POST /api/auth/login` | Public | Authenticate user, issue signed HTTP-only session | `200 OK` / `401` |
| `POST /api/auth/logout` | Authenticated | Invalidate active session | `200 OK` |
| `GET /` | Authenticated (or Dashboard) | Main Operations Dashboard (KPIs, SLA Queue, Active Incidents) | `200 OK` (HTML/JSON) |
| `GET /api/services` | Any Role | List registered services and active incident counts | `200 OK` |
| `POST /api/services` | `Admin` | Register a new monitored service | `201 Created` |
| `GET /api/sla-policies` | Any Role | Retrieve active `P1`–`P4` SLA target definitions | `200 OK` |
| `PUT /api/sla-policies/<severity>` | `Admin` | Update response/resolution SLA target minutes | `200 OK` |
| `GET /api/incidents` | Any Role | Filterable incident list (`status`, `severity`, `service_id`, `breached`) | `200 OK` |
| `POST /api/incidents` | `Admin`, `Engineer` | Create incident, auto-compute `ack_due_at` & `resolve_due_at`, log audit | `201 Created` |
| `GET /api/incidents/<id>` | Any Role | Incident details + full chronological timeline + RCA record | `200 OK` / `404` |
| `PATCH /api/incidents/<id>/status` | `Admin`, `Engineer` | Execute validated state transition, update MTTA/MTTR & breach flags | `200 OK` / `409` |
| `POST /api/incidents/<id>/updates` | `Admin`, `Engineer` | Append timestamped investigation/worklog entry | `201 Created` |
| `PUT /api/incidents/<id>/rca` | `Admin`, `Engineer` | Create or update structured Root Cause Analysis (required to close P1/P2) | `200 OK` |
| `GET /api/reports/kpi` | Any Role | Real-time MTTA, MTTR, SLA Compliance %, Service Reliability metrics | `200 OK` |
| `GET /api/reports/export?format=csv` | `Admin`, `Viewer` | Download auditable SLA & Incident compliance report (CSV or JSON) | `200 OK` (`text/csv`) |
| `GET /api/audit-logs` | `Admin` | Paginated immutable compliance audit trail | `200 OK` |

---

## 7. Verification & Quality Gates

| Verification Stage | Tool / Command | Pass Criteria |
| :--- | :--- | :--- |
| **IaC Formatting & Syntax** | `terraform fmt -check -recursive && terraform validate` | Exit code `0`, zero formatting diffs, valid resource graph. |
| **IaC Plan Review** | `terraform plan -out=tfplan` | Expected resource counts; zero unintended public exposure on EC2/RDS. |
| **Shell Script Validation** | `bash -n scripts/verify_health.sh terraform/user_data.sh` | Exit code `0`; strict Unix `LF` line endings. |
| **Application Test Suite** | `pytest` / Flask test client | All auth, SLA calculation, state-machine, RCA gate, KPI, and `/health` tests pass. |
| **On-Instance Production Verification** | `sudo /usr/local/bin/verify_health.sh` via SSM | Ports `:80` and `:5000` listening, `nginx` & `webapp` active, `nc -zv` to RDS `:3306` passes, ALB `/health` returns `200`. |
