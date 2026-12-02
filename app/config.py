"""Environment-driven configuration for CloudOps Incident & SLA Platform."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    app_env: str
    secret_key: str
    db_engine: str
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    sqlite_path: str
    db_connect_timeout: int
    db_read_timeout: int
    session_cookie_secure: bool
    initial_admin_email: str
    initial_admin_password: str
    initial_admin_name: str
    auto_init_db: bool

    @classmethod
    def from_env(cls) -> "Config":
        app_env = os.getenv("APP_ENV", "production").strip().lower()
        secret_key = os.getenv("APP_SECRET_KEY", "").strip()
        if not secret_key:
            if app_env in {"test", "development", "local"}:
                secret_key = "dev-ephemeral-session-key-change-in-production"
            else:
                raise RuntimeError("APP_SECRET_KEY must be set in production environments.")

        return cls(
            app_env=app_env,
            secret_key=secret_key,
            db_engine=os.getenv("DB_ENGINE", "mysql").strip().lower(),
            db_host=os.getenv("DB_HOST", "").strip(),
            db_port=int(os.getenv("DB_PORT", "3306")),
            db_name=os.getenv("DB_NAME", "webappdb").strip(),
            db_user=os.getenv("DB_USER", "appadmin").strip(),
            db_password=os.getenv("DB_PASSWORD", ""),
            sqlite_path=os.getenv("SQLITE_PATH", "cloudops.db").strip(),
            db_connect_timeout=int(os.getenv("DB_CONNECT_TIMEOUT", "2")),
            db_read_timeout=int(os.getenv("DB_READ_TIMEOUT", "5")),
            session_cookie_secure=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
            initial_admin_email=os.getenv("INITIAL_ADMIN_EMAIL", "").strip().lower(),
            initial_admin_password=os.getenv("INITIAL_ADMIN_PASSWORD", ""),
            initial_admin_name=os.getenv("INITIAL_ADMIN_NAME", "CloudOps Administrator").strip(),
            auto_init_db=os.getenv("AUTO_INIT_DB", "true").lower() == "true",
        )
