"""Row-level security, auth helper functions, append-only audit, vector index.

Revision ID: 0002_rls_security
Revises: 3430a30bb6ff
"""

from __future__ import annotations

from alembic import op

revision = "0002_rls_security"
down_revision = "3430a30bb6ff"
branch_labels = None
depends_on = None

APP_ROLE = "securerag_app"

# Tables carrying tenant_id directly: a single tenant_isolation policy covers them.
TENANT_TABLES = [
    "documents",
    "document_versions",
    "document_storage_objects",
    "document_access_policies",
    "document_chunks",
    "ingestion_jobs",
    "roles",
    "user_roles",
    "groups",
    "group_memberships",
    "permission_change_history",
    "conversations",
    "messages",
    "message_citations",
    "audit_events",
    "retrieval_events",
    "authorization_decisions",
    "evaluation_runs",
]


def upgrade() -> None:
    # ------------------------------------------------------------------
    # Helper functions. SECURITY DEFINER is used only for identity lookups
    # that cannot be expressed without recursive RLS evaluation.
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_user_id() RETURNS uuid
        LANGUAGE sql STABLE AS $$
            SELECT nullif(current_setting('app.user_id', true), '')::uuid
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_tenant_id() RETURNS uuid
        LANGUAGE sql STABLE AS $$
            SELECT nullif(current_setting('app.tenant_id', true), '')::uuid
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_is_platform_admin(uid uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT coalesce((SELECT is_platform_admin FROM users WHERE id = uid), false)
        $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_is_tenant_admin(tid uuid, uid uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT EXISTS (
                SELECT 1
                FROM tenant_memberships m
                JOIN user_roles ur ON ur.user_id = m.user_id AND ur.tenant_id = m.tenant_id
                JOIN roles r ON r.id = ur.role_id AND r.tenant_id = ur.tenant_id
                WHERE m.user_id = uid AND m.tenant_id = tid
                  AND m.status = 'ACTIVE' AND r.name = 'TENANT_ADMIN'
                  AND (ur.expires_at IS NULL OR ur.expires_at > now())
            )
        $$;
        """
    )
    # Login lookup happens before any tenant context exists, so RLS cannot apply.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_auth_lookup_user(lookup_email text)
        RETURNS TABLE (id uuid, email text, display_name text, status text, subject text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT u.id, u.email, u.display_name, u.status, u.subject
            FROM users u
            WHERE lower(u.email) = lower(lookup_email)
            LIMIT 1
        $$;
        """
    )

    # ------------------------------------------------------------------
    # RLS on every table that carries tenant_id.
    # ------------------------------------------------------------------
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (tenant_id = app_current_tenant_id())
            WITH CHECK (tenant_id = app_current_tenant_id())
            """
        )

    # ------------------------------------------------------------------
    # Membership: readable for the current tenant, or for the user's own
    # membership rows so tenant switching works before context is chosen.
    # ------------------------------------------------------------------
    op.execute("ALTER TABLE tenant_memberships ENABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_membership_read ON tenant_memberships")
    op.execute(
        """
        CREATE POLICY tenant_membership_read ON tenant_memberships
        FOR SELECT
        USING (
            tenant_id = app_current_tenant_id()
            OR user_id = app_current_user_id()
        )
        """
    )
    op.execute("DROP POLICY IF EXISTS tenant_membership_write ON tenant_memberships")
    op.execute(
        """
        CREATE POLICY tenant_membership_write ON tenant_memberships
        FOR ALL
        USING (
            tenant_id = app_current_tenant_id()
            OR user_id = app_current_user_id()
        )
        WITH CHECK (
            tenant_id = app_current_tenant_id()
            OR app_is_platform_admin(app_current_user_id())
        )
        """
    )

    # ------------------------------------------------------------------
    # Users: self, members of the current tenant, platform admins.
    # ------------------------------------------------------------------
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS users_read ON users")
    op.execute(
        """
        CREATE POLICY users_read ON users
        FOR SELECT
        USING (
            id = app_current_user_id()
            OR app_is_platform_admin(app_current_user_id())
            OR EXISTS (
                SELECT 1 FROM tenant_memberships m
                WHERE m.user_id = users.id AND m.tenant_id = app_current_tenant_id()
            )
        )
        """
    )
    op.execute("DROP POLICY IF EXISTS users_write ON users")
    op.execute(
        """
        CREATE POLICY users_write ON users
        FOR ALL
        USING (
            id = app_current_user_id()
            OR app_is_platform_admin(app_current_user_id())
            OR app_is_tenant_admin(app_current_tenant_id(), app_current_user_id())
        )
        WITH CHECK (
            id = app_current_user_id()
            OR app_is_platform_admin(app_current_user_id())
            OR app_is_tenant_admin(app_current_tenant_id(), app_current_user_id())
        )
        """
    )

    # ------------------------------------------------------------------
    # Tenants: own tenant, any tenant the user belongs to, or platform admin.
    # ------------------------------------------------------------------
    op.execute("ALTER TABLE tenants ENABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenants_read ON tenants")
    op.execute(
        """
        CREATE POLICY tenants_read ON tenants
        FOR SELECT
        USING (
            id = app_current_tenant_id()
            OR app_is_platform_admin(app_current_user_id())
            OR EXISTS (
                SELECT 1 FROM tenant_memberships m
                WHERE m.tenant_id = tenants.id AND m.user_id = app_current_user_id()
            )
        )
        """
    )
    op.execute("DROP POLICY IF EXISTS tenants_write ON tenants")
    op.execute(
        """
        CREATE POLICY tenants_write ON tenants
        FOR ALL
        USING (
            id = app_current_tenant_id()
            OR app_is_platform_admin(app_current_user_id())
        )
        WITH CHECK (app_is_platform_admin(app_current_user_id()))
        """
    )

    # ------------------------------------------------------------------
    # Evaluation datasets are global (tenant_id NULL) or tenant scoped.
    # ------------------------------------------------------------------
    op.execute("ALTER TABLE evaluation_datasets ENABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON evaluation_datasets")
    op.execute(
        """
        CREATE POLICY tenant_isolation ON evaluation_datasets
        FOR ALL
        USING (tenant_id IS NULL OR tenant_id = app_current_tenant_id())
        WITH CHECK (tenant_id IS NULL OR tenant_id = app_current_tenant_id())
        """
    )

    # ------------------------------------------------------------------
    # Indexes for retrieval and administration.
    # ------------------------------------------------------------------
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_chunks_embedding_hnsw
        ON document_chunks USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_audit_events_tenant_corr ON audit_events (tenant_id, correlation_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_chunks_tenant_version ON document_chunks (tenant_id, document_version)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_documents_tenant_title ON documents (tenant_id, title)"
    )

    # ------------------------------------------------------------------
    # Audit integrity: append-only for the runtime role.
    # ------------------------------------------------------------------
    op.execute(f"GRANT SELECT, INSERT ON audit_events TO {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE ON audit_events FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON permission_change_history TO {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE ON permission_change_history FROM {APP_ROLE}")
    for function in (
        "app_current_user_id",
        "app_current_tenant_id",
        "app_is_platform_admin",
        "app_is_tenant_admin",
        "app_auth_lookup_user",
    ):
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO {APP_ROLE}")


def downgrade() -> None:
    for table in TENANT_TABLES + ["tenant_memberships", "users", "tenants", "evaluation_datasets"]:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"DROP POLICY IF EXISTS tenant_membership_read ON {table}")
        op.execute(f"DROP POLICY IF EXISTS tenant_membership_write ON {table}")
        op.execute(f"DROP POLICY IF EXISTS users_read ON {table}")
        op.execute(f"DROP POLICY IF EXISTS users_write ON {table}")
        op.execute(f"DROP POLICY IF EXISTS tenants_read ON {table}")
        op.execute(f"DROP POLICY IF EXISTS tenants_write ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_hnsw")
    op.execute("DROP FUNCTION IF EXISTS app_auth_lookup_user(text)")
    op.execute("DROP FUNCTION IF EXISTS app_is_tenant_admin(uuid, uuid)")
    op.execute("DROP FUNCTION IF EXISTS app_is_platform_admin(uuid)")
    op.execute("DROP FUNCTION IF EXISTS app_current_tenant_id()")
    op.execute("DROP FUNCTION IF EXISTS app_current_user_id()")
