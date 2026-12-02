"""Append-only security and compliance audit logging service."""

from __future__ import annotations

import json
from typing import Any

from app.db import DBConnection, fmt_dt, utc_now


def record_audit(
    db: DBConnection,
    *,
    actor_user_id: int | None,
    entity_type: str,
    entity_id: int,
    action: str,
    source_ip: str | None = None,
    details: dict[str, Any] | None = None,
) -> int:
    payload = json.dumps(details or {}, default=str)
    return db.execute(
        """
        INSERT INTO audit_logs (actor_user_id, entity_type, entity_id, action, source_ip, details_json, created_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (actor_user_id, entity_type, entity_id, action, source_ip, payload, fmt_dt(utc_now())),
    )


def list_audit_logs(db: DBConnection, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT
            a.id,
            a.entity_type,
            a.entity_id,
            a.action,
            a.source_ip,
            a.details_json,
            a.created_at,
            u.full_name AS actor_name,
            u.email AS actor_email,
            u.role AS actor_role
        FROM audit_logs a
        LEFT JOIN users u ON u.id = a.actor_user_id
        ORDER BY a.id DESC
        LIMIT %s OFFSET %s
        """,
        (limit, offset),
    )
    for row in rows:
        raw = row.get("details_json")
        if isinstance(raw, str):
            try:
                row["details"] = json.loads(raw)
            except ValueError:
                row["details"] = {"raw": raw}
        else:
            row["details"] = raw or {}
    return rows
