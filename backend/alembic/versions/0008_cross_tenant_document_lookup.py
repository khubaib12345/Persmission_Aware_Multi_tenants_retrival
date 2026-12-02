"""Tenant lookup helper for audited cross-tenant document attempts.

Revision ID: 0008_cross_tenant_lookup
Revises: 0007_audit_enhancements

The application role is subject to row-level security. When an explicit
document ID belongs to another tenant, the ordinary lookup correctly returns
nothing, which prevents the API from distinguishing a foreign ID from a
nonexistent one. This SECURITY DEFINER helper lets the server resolve only the
owning tenant ID (never title, content, or metadata) so the denial can be
audited under the requesting tenant. It exposes no rows and is executable only
by the restricted application role.
"""

from __future__ import annotations

from alembic import op

revision = "0008_cross_tenant_lookup"
down_revision = "0007_audit_enhancements"
branch_labels = None
depends_on = None

APP_ROLE = "securerag_app"
FUNCTION = "app_document_tenant_id(uuid)"


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_document_tenant_id(p_document_id uuid)
        RETURNS uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT tenant_id
            FROM documents
            WHERE id = p_document_id AND deleted_at IS NULL
        $$;
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION}")
