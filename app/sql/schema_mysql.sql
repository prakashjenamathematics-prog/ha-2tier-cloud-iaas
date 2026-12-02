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

INSERT IGNORE INTO sla_policies (severity, label, ack_target_minutes, resolve_target_minutes, requires_rca) VALUES
    ('P1', 'Critical', 15,  120,  1),
    ('P2', 'High',     30,  240,  1),
    ('P3', 'Medium',   120, 1440, 0),
    ('P4', 'Low',      480, 4320, 0);
