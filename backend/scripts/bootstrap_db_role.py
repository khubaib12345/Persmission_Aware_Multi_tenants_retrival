"""PostgreSQL role bootstrap for local development and containers.

The runtime role is deliberately NOT a superuser and does NOT have BYPASSRLS, so
row-level security applies to every API query.
"""

from __future__ import annotations

import sys

from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import ADMIN_ENGINE

APP_ROLE = "securerag_app"
APP_PASSWORD = "securerag_app_password"


def bootstrap() -> None:
    settings = get_settings()
    with ADMIN_ENGINE.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        exists = connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": APP_ROLE}
        ).scalar()
        if not exists:
            # Password is a local development default; production supplies its own role.
            connection.execute(
                text(f"CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE")
            )
        connection.execute(text(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}"))
        connection.execute(
            text(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}"
            )
        )
        connection.execute(text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}"))
        # Audit trail is append-only at the grant level; RLS alone would still
        # allow the role to rewrite rows of its own tenant. Migration 0004 keeps
        # this true for existing databases.
        connection.execute(text(f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM {APP_ROLE}"))
        connection.execute(
            text(
                f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
            )
        )
        connection.execute(
            text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE}")
        )
    print(f"runtime role ready: {APP_ROLE} (database={settings.database_url.split('@')[-1]})")


if __name__ == "__main__":
    try:
        bootstrap()
    except Exception as exc:  # pragma: no cover
        print(f"role bootstrap failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
