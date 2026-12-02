"""Developer-testing evidence tables.

Adds two schema-owner-only tables used by the reversible demonstration-data
reset:

* ``demo_reset_batches``    — one row per reset, with actor and summary.
* ``archived_demo_records`` — a JSONB snapshot of every row removed by a reset.

Both tables have row-level security enabled with **no policy**, and all
privileges are revoked from the runtime role. The application role therefore
cannot read or write them at all; restored data is only reachable through the
schema-owner connection used by the reset CLI/endpoint.

Revision ID: 0003_dev_testing_evidence
Revises: 0002_rls_security
"""

from __future__ import annotations

from alembic import op

revision = "0003_dev_testing_evidence"
down_revision = "0002_rls_security"
branch_labels = None
depends_on = None

APP_ROLE = "securerag_app"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS demo_reset_batches (
            id uuid PRIMARY KEY,
            created_at timestamptz NOT NULL DEFAULT now(),
            actor_user_id uuid NULL,
            actor_email text NULL,
            scope jsonb NOT NULL DEFAULT '{}'::jsonb,
            summary jsonb NOT NULL DEFAULT '{}'::jsonb,
            restored_at timestamptz NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS archived_demo_records (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            batch_id uuid NOT NULL REFERENCES demo_reset_batches(id) ON DELETE CASCADE,
            table_name text NOT NULL,
            row_id uuid NOT NULL,
            payload jsonb NOT NULL,
            archived_at timestamptz NOT NULL DEFAULT now(),
            restored boolean NOT NULL DEFAULT false
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_archived_demo_batch "
        "ON archived_demo_records (batch_id, table_name)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_audit_events_origin ON audit_events (origin, created_at)"
    )
    for table in ("demo_reset_batches", "archived_demo_records"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON {table} FROM {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_audit_events_origin")
    op.execute("DROP INDEX IF EXISTS ix_archived_demo_batch")
    op.execute("DROP TABLE IF EXISTS archived_demo_records")
    op.execute("DROP TABLE IF EXISTS demo_reset_batches")
