# Entity-Relationship Diagram & Database Schema (ERD)

## CloudOps Incident & SLA Management Platform (`ha-2tier-cloud-iaas`)

| Field | Value |
| :--- | :--- |
| **Document ID** | ERD-001 |
| **Version** | 1.0 |
| **Database Engine** | AWS RDS MySQL 8.0 (InnoDB, `utf8mb4_unicode_ci`) |
| **Normalization Level** | Third Normal Form (3NF) |
| **Linked Docs** | [PRD.md](./PRD.md) \| [TRD.md](./TRD.md) \| [SDD.md](./SDD.md) |

---

## 1. Visual Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ SERVICES : "owns"
    USERS ||--o{ INCIDENTS : "reports"
    USERS ||--o{ INCIDENTS : "assigned_to"
    USERS ||--o{ INCIDENT_UPDATES : "authors"
    USERS ||--o{ RCA_REPORTS : "submits"
    USERS ||--o{ AUDIT_LOGS : "performs"

    SERVICES ||--o{ INCIDENTS : "experiences"
    SLA_POLICIES ||--o{ INCIDENTS : "governs"

    INCIDENTS ||--o{ INCIDENT_UPDATES : "tracks"
    INCIDENTS ||--o| RCA_REPORTS : "documented_by"

    USERS {
        BIGINT id PK
        VARCHAR full_name
        VARCHAR email UK
        VARCHAR password_hash
        ENUM role
        BOOLEAN is_active
        DATETIME created_at
        DATETIME updated_at
    }

    SERVICES {
        BIGINT id PK
        VARCHAR service_code UK
        VARCHAR name
        ENUM criticality_tier
        VARCHAR owner_team
        BIGINT owner_user_id FK
        DECIMAL uptime_target_pct
        ENUM lifecycle_status
        DATETIME created_at
        DATETIME updated_at
    }

    SLA_POLICIES {
        BIGINT id PK
        ENUM severity UK
        VARCHAR label
        INT ack_target_minutes
        INT resolve_target_minutes
        BOOLEAN requires_rca
        DATETIME updated_at
    }

    INCIDENTS {
        BIGINT id PK
        VARCHAR incident_key UK
        BIGINT service_id FK
        BIGINT sla_policy_id FK
        VARCHAR title
        TEXT description
        ENUM severity
        ENUM status
        BIGINT reported_by_user_id FK
        BIGINT assigned_to_user_id FK
        DATETIME created_at
        DATETIME ack_due_at
        DATETIME acknowledged_at
        BOOLEAN ack_sla_breached
        DATETIME resolve_due_at
        DATETIME resolved_at
        BOOLEAN resolve_sla_breached
        INT mttr_minutes
        DATETIME closed_at
        DATETIME updated_at
    }

    INCIDENT_UPDATES {
        BIGINT id PK
        BIGINT incident_id FK
        BIGINT author_user_id FK
        ENUM previous_status
        ENUM new_status
        TEXT note
        DATETIME created_at
    }

    RCA_REPORTS {
        BIGINT id PK
        BIGINT incident_id FK
        ENUM root_cause_category
        TEXT root_cause_summary
        TEXT mitigation_steps
        TEXT preventive_actions
        BIGINT submitted_by_user_id FK
        DATETIME submitted_at
        DATETIME updated_at
    }

    AUDIT_LOGS {
        BIGINT id PK
        BIGINT actor_user_id FK
        VARCHAR entity_type
        BIGINT entity_id
        VARCHAR action
        VARCHAR source_ip
        JSON details_json
        DATETIME created_at
    }
```

---

## 2. Cardinality & Referential Integrity Rules

| Relationship | Cardinality | Foreign Key Rule | Business Meaning |
| :--- | :---: | :--- | :--- |
| `users` → `services` | `1 : N` | `ON DELETE RESTRICT` | Every registered service has an accountable technical owner. |
| `services` → `incidents` | `1 : N` | `ON DELETE RESTRICT` | Historical outages remain tied to their service even if the service is later decommissioned. |
| `sla_policies` → `incidents` | `1 : N` | `ON DELETE RESTRICT` | Each incident references the exact SLA policy (`P1`–`P4`) active at creation. |
| `users` → `incidents` (reporter) | `1 : N` | `ON DELETE RESTRICT` | Every incident has a verifiable reporting user. |
| `users` → `incidents` (assignee) | `0..1 : N` | `ON DELETE SET NULL` | An incident may be unassigned while `OPEN`, then claimed by an on-call Engineer. |
| `incidents` → `incident_updates` | `1 : N` | `ON DELETE CASCADE` | Timeline entries belong strictly to their parent incident. |
| `incidents` → `rca_reports` | `1 : 0..1` | `UNIQUE(incident_id)`, `ON DELETE CASCADE` | Each incident has at most one canonical Root Cause Analysis (mandatory to close `P1`/`P2`). |
| `users` → `audit_logs` | `0..1 : N` | `ON DELETE SET NULL` | Append-only audit log preserves history even if an account is later deactivated. |

---

## 3. Data Dictionary

### 3.1 `users`
Stores authenticated platform operators and stakeholders with RBAC roles.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `BIGINT UNSIGNED` | `PK, AUTO_INCREMENT` | Surrogate primary key. |
| `full_name` | `VARCHAR(120)` | `NOT NULL` | Display name of the engineer/admin/viewer. |
| `email` | `VARCHAR(190)` | `NOT NULL, UNIQUE` | Login identifier (lowercased). |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` | Salted PBKDF2-SHA256 password digest. |
| `role` | `ENUM('ADMIN','ENGINEER','VIEWER')` | `NOT NULL, DEFAULT 'VIEWER'` | Enforces route & action permissions. |
| `is_active` | `TINYINT(1)` | `NOT NULL, DEFAULT 1` | Soft-disable accounts without breaking historical FKs. |
| `created_at` / `updated_at` | `DATETIME` | `NOT NULL` | UTC audit timestamps. |

### 3.2 `services`
Catalog of monitored cloud/enterprise applications and infrastructure components.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `BIGINT UNSIGNED` | `PK, AUTO_INCREMENT` | Surrogate primary key. |
| `service_code` | `VARCHAR(32)` | `NOT NULL, UNIQUE` | Short business code (e.g., `SVC-AUTH-01`, `SVC-RDS-01`). |
| `name` | `VARCHAR(120)` | `NOT NULL` | Human-readable service name. |
| `criticality_tier` | `ENUM('TIER_1_CRITICAL','TIER_2_HIGH','TIER_3_STANDARD')` | `NOT NULL` | Business impact tier. |
| `owner_team` | `VARCHAR(80)` | `NOT NULL` | Owning engineering squad or department. |
| `owner_user_id` | `BIGINT UNSIGNED` | `NOT NULL, FK -> users(id)` | Accountable service owner. |
| `uptime_target_pct` | `DECIMAL(5,2)` | `NOT NULL, DEFAULT 99.90` | Contractual monthly availability target. |
| `lifecycle_status` | `ENUM('ACTIVE','MAINTENANCE','DECOMMISSIONED')` | `NOT NULL, DEFAULT 'ACTIVE'` | Operational state. |

### 3.3 `sla_policies`
Authoritative contractual response and resolution targets per incident severity.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `BIGINT UNSIGNED` | `PK, AUTO_INCREMENT` | Surrogate primary key. |
| `severity` | `ENUM('P1','P2','P3','P4')` | `NOT NULL, UNIQUE` | Severity classification. |
| `label` | `VARCHAR(40)` | `NOT NULL` | Human label (`Critical`, `High`, `Medium`, `Low`). |
| `ack_target_minutes` | `INT UNSIGNED` | `NOT NULL` | Maximum allowed minutes from creation to acknowledgment. |
| `resolve_target_minutes` | `INT UNSIGNED` | `NOT NULL` | Maximum allowed minutes from creation to resolution. |
| `requires_rca` | `TINYINT(1)` | `NOT NULL` | `1` for `P1`/`P2` (blocks `CLOSED` without RCA). |

### 3.4 `incidents`
Core transactional table tracking every outage, SLA deadlines, and resolution metrics.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `BIGINT UNSIGNED` | `PK, AUTO_INCREMENT` | Surrogate primary key. |
| `incident_key` | `VARCHAR(24)` | `NOT NULL, UNIQUE` | Human-friendly ticket ID (e.g., `INC-2026-0001`). |
| `service_id` | `BIGINT UNSIGNED` | `NOT NULL, FK -> services(id)` | Impacted service. |
| `sla_policy_id` | `BIGINT UNSIGNED` | `NOT NULL, FK -> sla_policies(id)` | Applied SLA contract. |
| `title` / `description` | `VARCHAR(200)` / `TEXT` | `NOT NULL` | Concise outage summary and technical symptoms. |
| `severity` | `ENUM('P1','P2','P3','P4')` | `NOT NULL` | Incident severity. |
| `status` | `ENUM('OPEN','ACKNOWLEDGED','INVESTIGATING','MITIGATED','RESOLVED','CLOSED')` | `NOT NULL, DEFAULT 'OPEN'` | Current lifecycle state. |
| `reported_by_user_id` | `BIGINT UNSIGNED` | `NOT NULL, FK -> users(id)` | Creator of the incident. |
| `assigned_to_user_id` | `BIGINT UNSIGNED` | `NULL, FK -> users(id)` | On-call owner. |
| `ack_due_at` / `resolve_due_at` | `DATETIME` | `NOT NULL` | Pre-computed UTC SLA deadlines (`created_at + target_minutes`). |
| `acknowledged_at` / `resolved_at` / `closed_at` | `DATETIME` | `NULL` | Lifecycle completion timestamps used for MTTA/MTTR. |
| `ack_sla_breached` / `resolve_sla_breached` | `TINYINT(1)` | `NOT NULL, DEFAULT 0` | Evaluated SLA breach flags. |
| `mttr_minutes` | `INT UNSIGNED` | `NULL` | Persisted resolution duration (`TIMESTAMPDIFF(MINUTE, created_at, resolved_at)`). |

### 3.5 `incident_updates`, `rca_reports`, and `audit_logs`
- **`incident_updates`**: Chronological worklog capturing `previous_status`, `new_status`, `author_user_id`, and `note`.
- **`rca_reports`**: 1:1 structured post-mortem (`root_cause_category`, `root_cause_summary`, `mitigation_steps`, `preventive_actions`, `submitted_by_user_id`).
- **`audit_logs`**: Append-only compliance log (`actor_user_id`, `entity_type`, `entity_id`, `action`, `source_ip`, `details_json`, `created_at`).

---

## 4. Indexing Strategy

| Index Name | Table & Columns | Query Pattern Accelerated |
| :--- | :--- | :--- |
| `idx_incidents_status_due` | `incidents(status, resolve_due_at)` | Live SLA At-Risk Queue (open incidents ordered by imminent breach). |
| `idx_incidents_service_created` | `incidents(service_id, created_at)` | Per-service 30/90-day reliability & MTTR report aggregation. |
| `idx_incidents_severity_status` | `incidents(severity, status)` | Active P1/P2 executive header counters. |
| `idx_updates_incident_created` | `incident_updates(incident_id, created_at)` | Chronological timeline rendering on incident detail view. |
| `idx_audit_entity_created` | `audit_logs(entity_type, entity_id, created_at)` | Fast compliance lookup for a specific incident or policy. |

---

## 5. Production MySQL 8.0 DDL Schema

```sql
-- ============================================================================
-- CloudOps Incident & SLA Management Platform - MySQL 8.0 Production Schema
-- ============================================================================

CREATE TABLE IF NOT EXISTS users (
    id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    full_name     VARCHAR(120) NOT NULL,
    email         VARCHAR(190) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role          ENUM('ADMIN', 'ENGINEER', 'VIEWER') NOT NULL DEFAULT 'VIEWER',
    is_active     TINYINT(1) NOT NULL DEFAULT 1,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uk_users_email UNIQUE (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS services (
    id                BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    service_code      VARCHAR(32) NOT NULL,
    name              VARCHAR(120) NOT NULL,
    criticality_tier  ENUM('TIER_1_CRITICAL', 'TIER_2_HIGH', 'TIER_3_STANDARD') NOT NULL DEFAULT 'TIER_2_HIGH',
    owner_team        VARCHAR(80) NOT NULL,
    owner_user_id     BIGINT UNSIGNED NOT NULL,
    uptime_target_pct DECIMAL(5,2) NOT NULL DEFAULT 99.90,
    lifecycle_status  ENUM('ACTIVE', 'MAINTENANCE', 'DECOMMISSIONED') NOT NULL DEFAULT 'ACTIVE',
    created_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uk_services_code UNIQUE (service_code),
    CONSTRAINT fk_services_owner FOREIGN KEY (owner_user_id) REFERENCES users(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sla_policies (
    id                     BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    severity               ENUM('P1', 'P2', 'P3', 'P4') NOT NULL,
    label                  VARCHAR(40) NOT NULL,
    ack_target_minutes     INT UNSIGNED NOT NULL,
    resolve_target_minutes INT UNSIGNED NOT NULL,
    requires_rca           TINYINT(1) NOT NULL DEFAULT 0,
    updated_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uk_sla_severity UNIQUE (severity)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS incidents (
    id                   BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    incident_key         VARCHAR(24) NOT NULL,
    service_id           BIGINT UNSIGNED NOT NULL,
    sla_policy_id        BIGINT UNSIGNED NOT NULL,
    title                VARCHAR(200) NOT NULL,
    description          TEXT NOT NULL,
    severity             ENUM('P1', 'P2', 'P3', 'P4') NOT NULL,
    status               ENUM('OPEN', 'ACKNOWLEDGED', 'INVESTIGATING', 'MITIGATED', 'RESOLVED', 'CLOSED') NOT NULL DEFAULT 'OPEN',
    reported_by_user_id  BIGINT UNSIGNED NOT NULL,
    assigned_to_user_id  BIGINT UNSIGNED NULL,
    created_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ack_due_at           DATETIME NOT NULL,
    acknowledged_at      DATETIME NULL,
    ack_sla_breached     TINYINT(1) NOT NULL DEFAULT 0,
    resolve_due_at       DATETIME NOT NULL,
    resolved_at          DATETIME NULL,
    resolve_sla_breached TINYINT(1) NOT NULL DEFAULT 0,
    mttr_minutes         INT UNSIGNED NULL,
    closed_at            DATETIME NULL,
    updated_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uk_incidents_key UNIQUE (incident_key),
    CONSTRAINT fk_incidents_service FOREIGN KEY (service_id) REFERENCES services(id) ON DELETE RESTRICT,
    CONSTRAINT fk_incidents_sla FOREIGN KEY (sla_policy_id) REFERENCES sla_policies(id) ON DELETE RESTRICT,
    CONSTRAINT fk_incidents_reporter FOREIGN KEY (reported_by_user_id) REFERENCES users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_incidents_assignee FOREIGN KEY (assigned_to_user_id) REFERENCES users(id) ON DELETE SET NULL,
    INDEX idx_incidents_status_due (status, resolve_due_at),
    INDEX idx_incidents_service_created (service_id, created_at),
    INDEX idx_incidents_severity_status (severity, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS incident_updates (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    incident_id     BIGINT UNSIGNED NOT NULL,
    author_user_id  BIGINT UNSIGNED NOT NULL,
    previous_status ENUM('OPEN', 'ACKNOWLEDGED', 'INVESTIGATING', 'MITIGATED', 'RESOLVED', 'CLOSED') NULL,
    new_status      ENUM('OPEN', 'ACKNOWLEDGED', 'INVESTIGATING', 'MITIGATED', 'RESOLVED', 'CLOSED') NOT NULL,
    note            TEXT NOT NULL,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_updates_incident FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE,
    CONSTRAINT fk_updates_author FOREIGN KEY (author_user_id) REFERENCES users(id) ON DELETE RESTRICT,
    INDEX idx_updates_incident_created (incident_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rca_reports (
    id                   BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    incident_id          BIGINT UNSIGNED NOT NULL,
    root_cause_category  ENUM('INFRASTRUCTURE', 'APPLICATION', 'DATABASE', 'NETWORK', 'CONFIGURATION', 'HUMAN_ERROR', 'THIRD_PARTY') NOT NULL,
    root_cause_summary   TEXT NOT NULL,
    mitigation_steps     TEXT NOT NULL,
    preventive_actions   TEXT NOT NULL,
    submitted_by_user_id BIGINT UNSIGNED NOT NULL,
    submitted_at         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uk_rca_incident UNIQUE (incident_id),
    CONSTRAINT fk_rca_incident FOREIGN KEY (incident_id) REFERENCES incidents(id) ON DELETE CASCADE,
    CONSTRAINT fk_rca_submitter FOREIGN KEY (submitted_by_user_id) REFERENCES users(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS audit_logs (
    id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    actor_user_id BIGINT UNSIGNED NULL,
    entity_type   VARCHAR(40) NOT NULL,
    entity_id     BIGINT UNSIGNED NOT NULL,
    action        VARCHAR(50) NOT NULL,
    source_ip     VARCHAR(45) NULL,
    details_json  JSON NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_audit_actor FOREIGN KEY (actor_user_id) REFERENCES users(id) ON DELETE SET NULL,
    INDEX idx_audit_entity_created (entity_type, entity_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Seed Baseline SLA Policies (Idempotent)
INSERT IGNORE INTO sla_policies (severity, label, ack_target_minutes, resolve_target_minutes, requires_rca) VALUES
    ('P1', 'Critical', 15,  120,  1),
    ('P2', 'High',     30,  240,  1),
    ('P3', 'Medium',   120, 1440, 0),
    ('P4', 'Low',      480, 4320, 0);
```

---

## 6. Result-Producing Analytical Queries

### 6.1 30-Day Executive KPI Summary (MTTA, MTTR & SLA Compliance %)
```sql
SELECT
    COUNT(*) AS total_incidents,
    SUM(CASE WHEN status NOT IN ('RESOLVED', 'CLOSED') THEN 1 ELSE 0 END) AS active_incidents,
    ROUND(AVG(TIMESTAMPDIFF(MINUTE, created_at, acknowledged_at)), 1) AS mtta_minutes,
    ROUND(AVG(mttr_minutes), 1) AS mttr_minutes,
    ROUND(
        100.0 * SUM(CASE WHEN ack_sla_breached = 0 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0),
        2
    ) AS ack_sla_compliance_pct,
    ROUND(
        100.0 * SUM(CASE WHEN resolved_at IS NOT NULL AND resolve_sla_breached = 0 THEN 1 ELSE 0 END)
        / NULLIF(SUM(CASE WHEN resolved_at IS NOT NULL THEN 1 ELSE 0 END), 0),
        2
    ) AS resolve_sla_compliance_pct
FROM incidents
WHERE created_at >= UTC_TIMESTAMP() - INTERVAL 30 DAY;
```

### 6.2 Per-Service Reliability & Downtime Scorecard
```sql
SELECT
    s.service_code,
    s.name AS service_name,
    s.criticality_tier,
    COUNT(i.id) AS incident_count,
    COALESCE(SUM(i.mttr_minutes), 0) AS total_downtime_minutes,
    ROUND(AVG(i.mttr_minutes), 1) AS avg_mttr_minutes,
    SUM(CASE WHEN i.resolve_sla_breached = 1 THEN 1 ELSE 0 END) AS sla_breaches
FROM services s
LEFT JOIN incidents i
    ON i.service_id = s.id
    AND i.created_at >= UTC_TIMESTAMP() - INTERVAL 30 DAY
GROUP BY s.id, s.service_code, s.name, s.criticality_tier
ORDER BY sla_breaches DESC, total_downtime_minutes DESC;
```
