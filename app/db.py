"""Transactional database access layer (AWS RDS MySQL 8.0 primary + SQLite test adapter)."""

from __future__ import annotations

import pathlib
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import pymysql
from pymysql.cursors import DictCursor
from werkzeug.security import generate_password_hash

from app.config import Config

SQL_DIR = pathlib.Path(__file__).resolve().parent / "sql"
REQUIRED_TABLES = (
    "users",
    "services",
    "sla_policies",
    "incidents",
    "incident_updates",
    "rca_reports",
    "audit_logs",
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def fmt_dt(dt: datetime | str | None) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    return str(dt)


def parse_dt(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0)
    raw = str(value).strip().replace("T", " ").rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


class DBConnection:
    """Thin uniform wrapper over PyMySQL (production) and sqlite3 (test suite)."""

    def __init__(self, raw_conn: Any, engine: str) -> None:
        self._conn = raw_conn
        self.engine = engine

    def _adapt_sql(self, sql: str) -> str:
        if self.engine == "sqlite":
            return sql.replace("%s", "?")
        return sql

    def fetchone(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> dict[str, Any] | None:
        adapted = self._adapt_sql(sql)
        if self.engine == "sqlite":
            cur = self._conn.execute(adapted, params)
            row = cur.fetchone()
            return dict(row) if row is not None else None
        with self._conn.cursor() as cur:
            cur.execute(adapted, params)
            row = cur.fetchone()
            return dict(row) if row is not None else None

    def fetchall(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[dict[str, Any]]:
        adapted = self._adapt_sql(sql)
        if self.engine == "sqlite":
            cur = self._conn.execute(adapted, params)
            return [dict(r) for r in cur.fetchall()]
        with self._conn.cursor() as cur:
            cur.execute(adapted, params)
            return [dict(r) for r in cur.fetchall()]

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> int:
        adapted = self._adapt_sql(sql)
        if self.engine == "sqlite":
            cur = self._conn.execute(adapted, params)
            return int(cur.lastrowid or 0)
        with self._conn.cursor() as cur:
            cur.execute(adapted, params)
            return int(cur.lastrowid or 0)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


class Database:
    """Factory for ACID transactional connections, schema init, and health probes."""

    def __init__(self, config: Config) -> None:
        self.config = config

    def _open_raw(self) -> Any:
        if self.config.db_engine == "sqlite":
            conn = sqlite3.connect(self.config.sqlite_path, timeout=5.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            return conn

        if not self.config.db_host:
            raise RuntimeError("DB_HOST environment variable is not configured.")

        return pymysql.connect(
            host=self.config.db_host,
            port=self.config.db_port,
            user=self.config.db_user,
            password=self.config.db_password,
            database=self.config.db_name,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
            connect_timeout=self.config.db_connect_timeout,
            read_timeout=self.config.db_read_timeout,
            write_timeout=self.config.db_read_timeout,
        )

    @contextmanager
    def transaction(self) -> Iterator[DBConnection]:
        conn = DBConnection(self._open_raw(), self.config.db_engine)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Apply idempotent 7-table schema DDL and optional initial admin account."""
        if self.config.db_engine == "sqlite":
            ddl = (SQL_DIR / "schema_sqlite.sql").read_text(encoding="utf-8")
            raw = self._open_raw()
            try:
                raw.executescript(ddl)
                raw.commit()
            finally:
                raw.close()
        else:
            ddl = (SQL_DIR / "schema_mysql.sql").read_text(encoding="utf-8")
            statements = [
                stmt.strip()
                for stmt in ddl.split(";")
                if stmt.strip() and not all(
                    line.strip().startswith("--") or not line.strip()
                    for line in stmt.strip().splitlines()
                )
            ]
            with self.transaction() as db:
                for stmt in statements:
                    db.execute(stmt)

        # Provision first Admin account if configured via env and no users exist yet
        if self.config.initial_admin_email and self.config.initial_admin_password:
            with self.transaction() as db:
                existing = db.fetchone("SELECT COUNT(*) AS cnt FROM users")
                if existing and int(existing["cnt"]) == 0:
                    pw_hash = generate_password_hash(
                        self.config.initial_admin_password, method="pbkdf2:sha256:600000"
                    )
                    db.execute(
                        """
                        INSERT INTO users (full_name, email, password_hash, role, is_active)
                        VALUES (%s, %s, %s, 'ADMIN', 1)
                        """,
                        (self.config.initial_admin_name, self.config.initial_admin_email, pw_hash),
                    )

    def check_health(self) -> dict[str, Any]:
        """Execute a short-timeout connectivity & schema readiness check."""
        result: dict[str, Any] = {
            "engine": self.config.db_engine,
            "reachable": False,
            "schema_ready": False,
            "status": "unconfigured",
            "host": self.config.db_host if self.config.db_engine == "mysql" else self.config.sqlite_path,
            "port": self.config.db_port if self.config.db_engine == "mysql" else None,
            "name": self.config.db_name,
            "latency_ms": None,
            "version": None,
            "tables_found": 0,
            "error": None,
        }

        if self.config.db_engine == "mysql" and not self.config.db_host:
            result["error"] = "DB_HOST is not configured"
            return result

        start = time.monotonic()
        conn: DBConnection | None = None
        try:
            conn = DBConnection(self._open_raw(), self.config.db_engine)
            if self.config.db_engine == "sqlite":
                ver = conn.fetchone("SELECT sqlite_version() AS v")
                rows = conn.fetchall("SELECT name FROM sqlite_master WHERE type = 'table'")
                found = {r["name"] for r in rows}
            else:
                ver = conn.fetchone("SELECT VERSION() AS v")
                rows = conn.fetchall("SHOW TABLES")
                found = {next(iter(r.values())) for r in rows}

            elapsed = round((time.monotonic() - start) * 1000, 2)
            matched = sum(1 for t in REQUIRED_TABLES if t in found)
            result["reachable"] = True
            result["schema_ready"] = matched == len(REQUIRED_TABLES)
            result["status"] = "connected" if result["schema_ready"] else "schema_incomplete"
            result["latency_ms"] = elapsed
            result["version"] = str(ver["v"]) if ver else "unknown"
            result["tables_found"] = matched
        except (pymysql.MySQLError, sqlite3.Error, OSError, RuntimeError) as exc:
            result["status"] = "unreachable"
            result["latency_ms"] = round((time.monotonic() - start) * 1000, 2)
            result["error"] = f"{exc.__class__.__name__}: {exc.args[0] if exc.args else 'connection failed'}"
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        return result
