-- ============================================================================
-- SQLite 3 Parity Schema (strictly for local automated testing without MySQL)
-- ============================================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'VIEWER' CHECK (role IN ('ADMIN', 'ENGINEER', 'VIEWER')),
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
    updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
);

CREATE TABLE IF NOT EXISTS services (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    service_code      TEXT NOT NULL UNIQUE,
    name              TEXT NOT NULL,
    criticality_tier  TEXT NOT NULL DEFAULT 'TIER_2_HIGH' CHECK (criticality_tier IN ('TIER_1_CRITICAL', 'TIER_2_HIGH', 'TIER_3_STANDARD')),
    owner_team        TEXT NOT NULL,
    owner_user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    uptime_target_pct REAL NOT NULL DEFAULT 99.90,
    lifecycle_status  TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (lifecycle_status IN ('ACTIVE', 'MAINTENANCE', 'DECOMMISSIONED')),
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
    updated_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
);

CREATE TABLE IF NOT EXISTS sla_policies (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    severity               TEXT NOT NULL UNIQUE CHECK (severity IN ('P1', 'P2', 'P3', 'P4')),
    label                  TEXT NOT NULL,
    ack_target_minutes     INTEGER NOT NULL,
    resolve_target_minutes INTEGER NOT NULL,
    requires_rca           INTEGER NOT NULL DEFAULT 0,
    updated_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
);

CREATE TABLE IF NOT EXISTS incidents (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_key         TEXT NOT NULL UNIQUE,
    service_id           INTEGER NOT NULL REFERENCES services(id) ON DELETE RESTRICT,
    sla_policy_id        INTEGER NOT NULL REFERENCES sla_policies(id) ON DELETE RESTRICT,
    title                TEXT NOT NULL,
    description          TEXT NOT NULL,
    severity             TEXT NOT NULL CHECK (severity IN ('P1', 'P2', 'P3', 'P4')),
    status               TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'INVESTIGATING', 'MITIGATED', 'RESOLVED', 'CLOSED')),
    reported_by_user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    assigned_to_user_id  INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
    ack_due_at           TEXT NOT NULL,
    acknowledged_at      TEXT NULL,
    ack_sla_breached     INTEGER NOT NULL DEFAULT 0,
    resolve_due_at       TEXT NOT NULL,
    resolved_at          TEXT NULL,
    resolve_sla_breached INTEGER NOT NULL DEFAULT 0,
    mttr_minutes         INTEGER NULL,
    closed_at            TEXT NULL,
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_incidents_status_due ON incidents(status, resolve_due_at);
CREATE INDEX IF NOT EXISTS idx_incidents_service_created ON incidents(service_id, created_at);
CREATE INDEX IF NOT EXISTS idx_incidents_severity_status ON incidents(severity, status);

CREATE TABLE IF NOT EXISTS incident_updates (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id     INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    author_user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    previous_status TEXT NULL CHECK (previous_status IN ('OPEN', 'ACKNOWLEDGED', 'INVESTIGATING', 'MITIGATED', 'RESOLVED', 'CLOSED')),
    new_status      TEXT NOT NULL CHECK (new_status IN ('OPEN', 'ACKNOWLEDGED', 'INVESTIGATING', 'MITIGATED', 'RESOLVED', 'CLOSED')),
    note            TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_updates_incident_created ON incident_updates(incident_id, created_at);

CREATE TABLE IF NOT EXISTS rca_reports (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id          INTEGER NOT NULL UNIQUE REFERENCES incidents(id) ON DELETE CASCADE,
    root_cause_category  TEXT NOT NULL CHECK (root_cause_category IN ('INFRASTRUCTURE', 'APPLICATION', 'DATABASE', 'NETWORK', 'CONFIGURATION', 'HUMAN_ERROR', 'THIRD_PARTY')),
    root_cause_summary   TEXT NOT NULL,
    mitigation_steps     TEXT NOT NULL,
    preventive_actions   TEXT NOT NULL,
    submitted_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    submitted_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now')),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_user_id INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
    entity_type   TEXT NOT NULL,
    entity_id     INTEGER NOT NULL,
    action        TEXT NOT NULL,
    source_ip     TEXT NULL,
    details_json  TEXT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%S', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_audit_entity_created ON audit_logs(entity_type, entity_id, created_at);

INSERT OR IGNORE INTO sla_policies (severity, label, ack_target_minutes, resolve_target_minutes, requires_rca) VALUES
    ('P1', 'Critical', 15,  120,  1),
    ('P2', 'High',     30,  240,  1),
    ('P3', 'Medium',   120, 1440, 0),
    ('P4', 'Low',      480, 4320, 0);
