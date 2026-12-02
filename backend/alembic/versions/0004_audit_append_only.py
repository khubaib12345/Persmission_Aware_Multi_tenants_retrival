"""Make audit_events append-only for the runtime application role.

Discovered during the developer-testing verification: ``securerag_app`` held
UPDATE and DELETE grants on ``audit_events``. Row-level security only limits the
rows to the current tenant, so the application role could rewrite its own
tenant's audit trail. The API never exposes such a route, but the database grant
is the boundary that matters for tamper resistance.

Revision ID: 0004_audit_append_only
Revises: 0003_dev_testing_evidence
"""

from __future__ import annotations

from alembic import op

revision = "0004_audit_append_only"
down_revision = "0003_dev_testing_evidence"
branch_labels = None
depends_on = None

APP_ROLE = "securerag_app"


def upgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM {APP_ROLE};
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                GRANT UPDATE, DELETE ON audit_events TO {APP_ROLE};
            END IF;
        END $$;
        """
    )
