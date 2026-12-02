# CloudOps Incident & SLA Management Platform (`ha-2tier-cloud-iaas`)

A production-grade, **Highly Available 2-Tier Web Application** built on **AWS IaaS** using **Terraform**, **Ubuntu 24.04 LTS**, **Nginx**, **Python Flask + Gunicorn (`systemd`)**, and **AWS RDS MySQL 8.0**.

Instead of a toy status script, this repository implements a real enterprise operations product—tracking critical services, enforcing `P1`–`P4` contractual SLA deadlines, governing incident lifecycles with mandatory Root Cause Analysis (RCA) gates, recording an immutable compliance audit trail, and computing live **MTTA**, **MTTR**, **SLA Compliance %**, and exportable CSV/JSON reports.

---

## Engineering Documentation

| Document | Scope |
| :--- | :--- |
| [**Product Requirements Document (PRD)**](./docs/PRD.md) | Real-world problem statement, RBAC personas (`Admin`, `Engineer`, `Viewer`), result-producing KPI model, functional & non-functional requirements. |
| [**Technical Requirements Document (TRD)**](./docs/TRD.md) | AWS VPC/subnet CIDR plan, SG chaining matrix, IAM least-privilege rules, stateless multi-AZ sessions, REST/Web API contract, quality gates. |
| [**Entity-Relationship Diagram (ERD)**](./docs/ERD.md) | 7-table 3NF Mermaid `erDiagram`, data dictionary, indexes, production MySQL 8.0 DDL, and analytical KPI SQL queries. |
| [**System Design Document (SDD)**](./docs/SDD.md) | Multi-AZ architecture diagram, 4-layer backend design, Incident State Machine, cross-AZ sequence diagrams, failover matrix, threat controls. |
| [**SRE Operational Runbook**](./docs/RUNBOOK.md) | SSM keyless ops, incident triage procedures, rolling S3 releases, Multi-AZ failover drills, and RDS Point-in-Time Recovery (PITR). |

---

## AWS 2-Tier Cloud Architecture

```mermaid
flowchart TB
    Internet["Operators: Admin / Engineer / Viewer (HTTP :80)"] --> IGW["Internet Gateway (IGW)"]

    subgraph VPC["Custom VPC (10.0.0.0/16) - ap-south-1"]
        subgraph PublicTier["Public Subnets (10.0.1.0/24 AZ-a, 10.0.2.0/24 AZ-b)"]
            ALB["Application Load Balancer (alb-sg:80)"]
            NAT["NAT Gateway + EIP in AZ-a (enable_nat_gateway)"]
        end

        subgraph PrivateAppTier["Private App Subnets (10.0.11.0/24 AZ-a, 10.0.12.0/24 AZ-b)"]
            subgraph ASG["Auto Scaling Group (min 2, desired 2, max 3 | t3.micro)"]
                WebA["EC2 Ubuntu AZ-a: Nginx :80 -> Gunicorn/Flask :5000 (web-sg)"]
                WebB["EC2 Ubuntu AZ-b: Nginx :80 -> Gunicorn/Flask :5000 (web-sg)"]
            end
        end

        subgraph PrivateDBTier["Private DB Subnets (10.0.21.0/24 AZ-a, 10.0.22.0/24 AZ-b)"]
            RDS["AWS RDS MySQL 8.0 db.t3.micro (db-sg:3306, publicly_accessible=false)"]
        end
    end

    IGW --> ALB
    ALB -->|"HTTP :80 (alb-sg -> web-sg)"| WebA
    ALB -->|"HTTP :80 (alb-sg -> web-sg)"| WebB
    WebA -->|"MySQL :3306 (web-sg -> db-sg)"| RDS
    WebB -->|"MySQL :3306 (web-sg -> db-sg)"| RDS
    WebA -.->|"OS updates / SSM / S3 / CW"| NAT
    WebB -.->|"OS updates / SSM / S3 / CW"| NAT
    NAT -.-> IGW

    S3["Private Encrypted S3 Release Bucket (s3:GetObject)"] -.->|"HTTPS :443"| ASG
    SSM["AWS SSM Session Manager (No Open SSH :22)"] -.->|"HTTPS :443"| ASG
    CW["CloudWatch Logs (14-Day Scoped Log Group)"] -.->|"HTTPS :443"| ASG
```

---

## How the Platform Produces Results

1. **Service Registry & SLA Policies (`Admin`):** Register production services (`services`) with criticality tiers and uptime targets, and configure `P1`–`P4` response/resolution minute budgets (`sla_policies`).
2. **Incident Logging & Automated SLA Timers (`Engineer` / `Admin`):** Opening an incident atomically computes UTC `ack_due_at` and `resolve_due_at`, generates a race-free `INC-YYYY-XXXX` key, writes an opening entry in `incident_updates`, and logs to `audit_logs`.
3. **Strict State Machine & Mandatory RCA Gate:**
   - Valid transitions: `OPEN → ACKNOWLEDGED → INVESTIGATING → MITIGATED → RESOLVED → CLOSED` (plus controlled reopen).
   - Transitioning to `ACKNOWLEDGED` and `RESOLVED` computes `ack_sla_breached`, `resolve_sla_breached`, and `mttr_minutes`.
   - **P1/P2 Governance:** Attempting to close a `P1` or `P2` incident without a completed Root Cause Analysis in `rca_reports` is blocked (`HTTP 422`).
4. **Live KPI Engine & Compliance Exports (`Admin` / `Viewer`):** Computes 30-day **MTTA**, **MTTR**, **Ack/Resolve SLA Compliance %**, **RCA Completion %**, a **Per-Service Reliability Scorecard**, and downloads auditable **CSV/JSON compliance reports**.

---

## Repository Structure

```text
ha-2tier-cloud-iaas/
├── .gitignore
├── .env.example                     # Non-secret template for containerized deployment
├── Dockerfile                       # Production Python 3.12 + Gunicorn container image
├── docker-compose.yml               # Nginx + CloudOps Platform + isolated MySQL 8.0 stack
├── deploy/
│   └── nginx.docker.conf            # Nginx reverse proxy for containerized deployment
├── docs/
│   ├── PRD.md                       # Product Requirements Document
│   ├── TRD.md                       # Technical Requirements Document
│   ├── ERD.md                       # Entity-Relationship Diagram & MySQL 8.0 DDL
│   └── SDD.md                       # System Design Document
├── app/
│   ├── __init__.py                  # Flask factory, RBAC & CSRF hooks, schema init
│   ├── wsgi.py                      # Gunicorn WSGI entry point (app.wsgi:app)
│   ├── config.py                    # Strict environment-driven configuration
│   ├── db.py                        # ACID transactional DB layer (PyMySQL + SQLite test adapter)
│   ├── security.py                  # PBKDF2-SHA256 hashing, RBAC decorators, CSRF protection
│   ├── metadata.py                  # AWS EC2 IMDSv2 metadata lookup
│   ├── cli.py                       # SSM operator CLI (init-db, create-user)
│   ├── requirements.txt             # Flask, gunicorn, PyMySQL, boto3
│   ├── webapp.service               # Hardened systemd unit
│   ├── nginx.conf                   # EC2 Nginx reverse proxy (:80 -> 127.0.0.1:5000)
│   ├── sql/                         # Canonical MySQL 8.0 schema + SQLite test parity schema
│   ├── services/                    # Incident/SLA engine, KPI analytics engine, audit logger
│   ├── routes/                      # Web UI, REST API, Auth/RBAC, and /health & /ready probes
│   ├── static/style.css             # Enterprise Slate/Navy/Blue stylesheet
│   └── templates/                   # Responsive Jinja2 views (Dashboard, Queue, Detail, RCA, Reports, Audit)
├── scripts/
│   └── verify_health.sh             # On-instance Linux diagnostic script (ss, curl, systemctl, nc, df/free)
├── tests/
│   └── test_platform.py             # End-to-end integration test suite (7 tables, RBAC, SLA, RCA gate, KPIs, CSV)
└── terraform/
    ├── versions.tf                  # Terraform >= 1.5, AWS ~> 5.0, Archive ~> 2.4
    ├── variables.tf                 # Network, compute, RDS, and sensitive secret variables
    ├── vpc.tf                       # Multi-AZ VPC, 6 subnets, IGW, toggleable NAT GW, route tables
    ├── security.tf                  # Strict SG chaining: alb-sg -> web-sg -> db-sg
    ├── iam.tf                       # EC2 IAM role (SSM + scoped CloudWatch + scoped S3 artifact read)
    ├── alb.tf                       # Internet-facing ALB, Target Group (/health), HTTP listener
    ├── database.tf                  # Isolated Private DB Subnet Group + RDS MySQL 8.0 (db.t3.micro)
    ├── compute.tf                   # Private S3 release bucket + archive_file + Ubuntu 24.04 LT + ASG
    ├── outputs.tf                   # ALB URLs, RDS endpoint, S3 bucket, SSM discovery command
    ├── user_data.sh                 # EC2 bootstrap pulling versioned app zip from private S3 via IAM
    └── terraform.tfvars.example     # Safe non-secret variable template
```

---

## 1. Run Automated Integration Tests & Local Workstation App

Verify all 7 relational tables, RBAC enforcement, SLA calculation, strict state machine, mandatory P1/P2 RCA gate, KPI analytics, CSV compliance export, and `/health` + `/ready` endpoints:

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PS:  .\.venv\Scripts\Activate.ps1
pip install Flask==3.1.0 PyMySQL==1.1.1
python -m unittest discover -s tests -v
```

Launch the full web application directly on your workstation (no Docker or external DB required):

```bash
python run_local.py
# Opens on http://127.0.0.1:5000 and prints local Admin / Engineer / Viewer credentials
```

---

## 2. Run Locally (Full Containerized MySQL 8.0 Stack)

Requires Docker with Compose v2:

```bash
cp .env.example .env
# Edit .env to set strong passwords and a 32+ char APP_SECRET_KEY

docker compose up --build -d
curl -i http://localhost:8080/health
curl -i http://localhost:8080/ready
```

Open `http://localhost:8080` and sign in using `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` from `.env`.

Run the Linux diagnostic script inside the web container:
```bash
docker compose exec web env LOCAL_HEALTH_URL=http://127.0.0.1:5000/health ALB_URL=http://nginx /usr/local/bin/verify_health.sh
```

Stop and remove containers/volumes:
```bash
docker compose down -v
```

---

## 3. Deploy to AWS IaaS with Terraform

### Prerequisites
- Terraform `>= 1.5.0`
- AWS CLI v2 + Session Manager Plugin
- Authenticated AWS credentials with permissions in `ap-south-1`

> **Cost Notice:** `t3.micro` and `db.t3.micro` qualify for AWS Free Tier on eligible accounts, while the **ALB** and **NAT Gateway** incur hourly AWS charges. Always run `terraform destroy` when done.

### Step 1: Configure Non-Secret Variables & Export Secrets

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
```

**Linux / macOS / Git Bash:**
```bash
export TF_VAR_db_password="StrongDbPassword123!"
export TF_VAR_app_secret_key="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export TF_VAR_initial_admin_password="StrongAdminPassword123!"
```

**Windows PowerShell:**
```powershell
$env:TF_VAR_db_password = "StrongDbPassword123!"
$env:TF_VAR_app_secret_key = (python -c "import secrets; print(secrets.token_hex(32))")
$env:TF_VAR_initial_admin_password = "StrongAdminPassword123!"
```

### Step 2: Initialize, Validate, and Plan

```bash
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan -out=tfplan
```

### Step 3: Deploy Manually

```bash
terraform apply tfplan
terraform output
```

Allow 3–5 minutes for RDS MySQL initialization and EC2 bootstrapping, then verify:

```bash
ALB_URL=$(terraform output -raw alb_url)
curl -Iv "${ALB_URL}/health"
curl -Iv "${ALB_URL}/ready"
```

Open `${ALB_URL}` in your browser and sign in with `initial_admin_email` and `TF_VAR_initial_admin_password`.

---

## 4. Verify Private Instances via AWS SSM (`verify_health.sh`)

```bash
# Discover private EC2 instance IDs
aws ec2 describe-instances \
  --region ap-south-1 \
  --filters "Name=tag:Name,Values=ha-2tier-cloud-iaas-prod-web" "Name=instance-state-name,Values=running" \
  --query "Reservations[].Instances[].[InstanceId,Placement.AvailabilityZone,PrivateIpAddress]" \
  --output table

# Start keyless, IAM-audited shell session (zero SSH port 22)
aws ssm start-session --region ap-south-1 --target <INSTANCE_ID>
```

Inside the private Ubuntu host:
```bash
sudo /usr/local/bin/verify_health.sh "" "http://<ALB_DNS_NAME>"
```

Provision additional users or re-run schema checks via the SSM Operator CLI:
```bash
sudo -u webapp /opt/webapp/venv/bin/python -m app.cli create-user \
  --name "On-Call SRE" --email "sre@cloudops.internal" --password "StrongUserPass123!" --role ENGINEER
```

---

## 5. Tear Down AWS Resources

```bash
cd terraform
terraform destroy
```

---

## Troubleshooting & Architecture Decisions

- **Security Group Chaining (`alb-sg` → `web-sg` → `db-sg`):** Each tier permits traffic strictly from the upstream Security Group ID rather than broad VPC CIDRs. `db-sg` defines zero outbound rules.
- **Private S3 Release Artifact Deployment:** Packaging `/app` via Terraform `archive_file` into a private, AES-256 encrypted, public-blocked S3 bucket keeps EC2 `user_data.sh` compact (< 4 KB, well below AWS's 16 KB limit) and automatically rolls new releases across the ASG via `instance_refresh`.
- **Why Private Subnets Use a NAT Gateway:** Private EC2 nodes have no public IPs, eliminating direct internet exposure while using outbound-only NAT for Ubuntu security updates, PyPI installs, S3 artifact fetch, CloudWatch Logs, and SSM registration (`enable_nat_gateway` toggles NAT for cost control).
- **Why SSM Replaces Open SSH (Port 22):** Eliminates bastion hosts, `.pem` key sprawl, and brute-force attacks while recording every administrative session in CloudTrail.
- **Stateless Multi-AZ Sessions & `/health` vs. `/ready`:** Shared HMAC-signed cookies allow requests to bounce seamlessly across AZ-a and AZ-b behind the ALB; `/health` reports web-tier liveness (`200`) to prevent ASG instance thrashing during transient DB maintenance, while `/ready` verifies full RDS + 7-table schema readiness (`200`/`503`).
