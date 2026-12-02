"""Operator CLI for schema initialization and user provisioning over SSM."""

from __future__ import annotations

import argparse
import sys

from app.config import Config
from app.db import Database
from app.security import hash_password


def main() -> int:
    parser = argparse.ArgumentParser(description="CloudOps Platform Operator CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Apply idempotent 7-table schema and seed baseline SLA policies")

    user_cmd = sub.add_parser("create-user", help="Create an Admin, Engineer, or Viewer account")
    user_cmd.add_argument("--name", required=True, help="Full display name")
    user_cmd.add_argument("--email", required=True, help="Unique email address")
    user_cmd.add_argument("--password", required=True, help="Password (min 8 chars)")
    user_cmd.add_argument("--role", choices=["ADMIN", "ENGINEER", "VIEWER"], default="ENGINEER")

    args = parser.parse_args()
    cfg = Config.from_env()
    database = Database(cfg)

    if args.command == "init-db":
        database.init_schema()
        print(f"Database schema initialized successfully ({cfg.db_engine}).")
        return 0

    if args.command == "create-user":
        if len(args.password) < 8:
            print("Error: password must be at least 8 characters.", file=sys.stderr)
            return 1
        with database.transaction() as db:
            db.execute(
                """
                INSERT INTO users (full_name, email, password_hash, role, is_active)
                VALUES (%s, %s, %s, %s, 1)
                """,
                (args.name.strip(), args.email.strip().lower(), hash_password(args.password), args.role),
            )
        print(f"Created user {args.email.strip().lower()} with role {args.role}.")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
