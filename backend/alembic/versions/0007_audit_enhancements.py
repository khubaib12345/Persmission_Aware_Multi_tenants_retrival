"""Add historical identity/document snapshots to audit events.

Revision ID: 0007_audit_enhancements
Revises: 0006_prompt_versioning
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_audit_enhancements"
down_revision = "0006_prompt_versioning"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("audit_events", sa.Column("actor_display_name", sa.String(length=200), nullable=True))
    op.add_column("audit_events", sa.Column("actor_email", sa.String(length=320), nullable=True))
    op.add_column("audit_events", sa.Column("actor_status", sa.String(length=32), nullable=True))
    op.add_column("audit_events", sa.Column("actor_department", sa.String(length=120), nullable=True))
    op.add_column("audit_events", sa.Column("actor_roles", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("audit_events", sa.Column("actor_groups", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.add_column("audit_events", sa.Column("actor_membership_status", sa.String(length=32), nullable=True))
    op.add_column("audit_events", sa.Column("resource_title", sa.String(length=400), nullable=True))
    op.add_column("audit_events", sa.Column("resource_classification", sa.String(length=40), nullable=True))
    op.add_column("audit_events", sa.Column("resource_version", sa.Integer(), nullable=True))
    op.add_column("audit_events", sa.Column("resource_chunk_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")))


def downgrade() -> None:
    for col in ["resource_chunk_ids", "resource_version", "resource_classification", "resource_title", "actor_membership_status", "actor_groups", "actor_roles", "actor_department", "actor_status", "actor_email", "actor_display_name"]:
        op.drop_column("audit_events", col)
