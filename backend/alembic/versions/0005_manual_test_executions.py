"""Manual regression-test execution ledger (developer-only).

Stores one row per *completed* manual test recorded by the tester. Rows are
insert-only from the API so a later code fix cannot rewrite an earlier FAILED
result; a rerun is a new row. The runtime application role has no privileges on
this table, and RLS has no policy, so it is reachable only through the
schema-owner connection used by the developer lab.

Revision ID: 0005_manual_test_executions
Revises: 0004_audit_append_only
"""

from __future__ import annotations

from alembic import op

revision = "0005_manual_test_executions"
down_revision = "0004_audit_append_only"
branch_labels = None
depends_on = None

APP_ROLE = "securerag_app"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS manual_test_executions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            case_id text NOT NULL,
            category text NOT NULL,
            severity text NOT NULL DEFAULT 'HIGH',
            status text NOT NULL,
            tenant_id uuid NULL REFERENCES tenants(id) ON DELETE SET NULL,
            executed_by_user_id uuid NULL,
            executed_by_email text NOT NULL,
            environment text NOT NULL,
            evidence_ref text NULL,
            notes text NULL,
            executed_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_manual_test_status CHECK (
                status IN ('PASS','FAIL','BLOCKED','NEEDS_INVESTIGATION')
            ),
            CONSTRAINT ck_manual_test_severity CHECK (
                severity IN ('CRITICAL','HIGH','MEDIUM','LOW')
            )
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_manual_test_case_time "
        "ON manual_test_executions (case_id, executed_at DESC)"
    )
    op.execute("ALTER TABLE manual_test_executions ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                REVOKE ALL ON manual_test_executions FROM {APP_ROLE};
            END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS manual_test_executions")