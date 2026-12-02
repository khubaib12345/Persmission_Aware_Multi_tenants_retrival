"""Add immutable prompt-versioning metadata to prompt_versions.

Revision ID: 0006_prompt_versioning
Revises: 0005_manual_test_executions
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0006_prompt_versioning"
down_revision = "0005_manual_test_executions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "prompt_versions",
        sa.Column("status", sa.String(length=24), nullable=False, server_default="CANDIDATE"),
    )
    op.add_column(
        "prompt_versions",
        sa.Column("author", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "prompt_versions",
        sa.Column("content_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "prompt_versions",
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "prompt_versions",
        sa.Column("activated_by", sa.UUID(as_uuid=True), nullable=True),
    )
    op.create_check_constraint(
        "prompt_version_status_valid",
        "prompt_versions",
        "status IN ('ACTIVE','CANDIDATE','ARCHIVED')",
    )


def downgrade() -> None:
    op.drop_constraint("prompt_version_status_valid", "prompt_versions", type_="check")
    op.drop_column("prompt_versions", "activated_by")
    op.drop_column("prompt_versions", "activated_at")
    op.drop_column("prompt_versions", "content_hash")
    op.drop_column("prompt_versions", "author")
    op.drop_column("prompt_versions", "status")
