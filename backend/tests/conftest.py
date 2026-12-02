"""Integration test harness.

Runs against a real PostgreSQL + pgvector database with the restricted runtime
role, real migrations, real RLS and the real policy engine. Nothing security
critical is mocked.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

TEST_DB = "securerag_test"
ADMIN_URL = f"postgresql+psycopg://securerag:securerag_dev_password@localhost:55432/{TEST_DB}"
RUNTIME_URL = (
    f"postgresql+psycopg://securerag_app:securerag_app_password@localhost:55432/{TEST_DB}"
)

os.environ["DATABASE_URL"] = RUNTIME_URL
os.environ["DATABASE_ADMIN_URL"] = ADMIN_URL
os.environ["EMBEDDING_PROVIDER"] = "hashing"
os.environ["LLM_PROVIDER"] = "extractive"
os.environ["ENVIRONMENT"] = "test"
os.environ["RETRIEVAL_CACHE_TTL_SECONDS"] = "0"
os.environ["LOG_JSON"] = "false"
os.environ["RATE_LIMIT_PER_MINUTE"] = "10000"

import psycopg  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _recreate_database() -> None:
    admin_dsn = "host=localhost port=55432 user=securerag password=securerag_dev_password dbname=postgres"
    with psycopg.connect(admin_dsn, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                (TEST_DB,),
            )
            cursor.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}"')
            cursor.execute(f'CREATE DATABASE "{TEST_DB}"')


def _migrate() -> None:
    with psycopg.connect(
        "host=localhost port=55432 user=securerag password=securerag_dev_password dbname=" + TEST_DB,
        autocommit=True,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", ADMIN_URL)
    command.upgrade(config, "head")


def _grant_runtime_role() -> None:
    with psycopg.connect(
        "host=localhost port=55432 user=securerag password=securerag_dev_password dbname=" + TEST_DB,
        autocommit=True,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cursor.execute(
                "GRANT USAGE ON SCHEMA public TO securerag_app"
            )
            cursor.execute(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO securerag_app"
            )
            cursor.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO securerag_app")
            cursor.execute("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO securerag_app")
            cursor.execute("REVOKE UPDATE, DELETE ON audit_events FROM securerag_app")
            cursor.execute(
                "REVOKE UPDATE, DELETE ON permission_change_history FROM securerag_app"
            )


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    _recreate_database()
    _migrate()
    _grant_runtime_role()


# Imported after environment variables are set.
from app.core.security import issue_dev_token  # noqa: E402
from app.db.session import admin_transaction  # noqa: E402
from app.main import app  # noqa: E402
from app.models.documents import (  # noqa: E402
    Document,
    DocumentAccessPolicy,
    DocumentChunk,
    DocumentStorageObject,
    DocumentVersion,
    IngestionJob,
)
from app.models.identity import (  # noqa: E402
    Group,
    GroupMembership,
    Tenant,
    TenantMembership,
    User,
    UserRole,
)
from app.services.embeddings import get_embedding_provider  # noqa: E402
from app.services.policy import bump_permission_version  # noqa: E402
from app.services.provisioning import (  # noqa: E402
    assign_role,
    ensure_permissions,
    ensure_tenant_roles,
    ensure_membership,
)

TENANT_A = uuid.uuid4()
TENANT_B = uuid.uuid4()
IDS: dict[str, uuid.UUID] = {}


def _chunk(session, document, index: int, content: str) -> None:
    provider = get_embedding_provider()
    policy = session.query(DocumentAccessPolicy).filter_by(document_id=document.id).one()
    session.add(
        DocumentChunk(
            tenant_id=document.tenant_id,
            document_id=document.id,
            access_policy_id=policy.id,
            document_version=1,
            chunk_index=index,
            content=content,
            content_hash=uuid.uuid4().hex,
            token_count=len(content.split()),
            department=document.department,
            classification=document.classification,
            source_file=document.file_name,
            embedding=provider.embed_query(content),
            embedding_model=provider.name,
            embedding_dimension=provider.dimension,
        )
    )


def _create_document(
    session,
    *,
    tenant_id: uuid.UUID,
    title: str,
    classification: str,
    department: str,
    allowed_roles: list[str],
    owner_id: uuid.UUID,
    content: str,
    status_value: str = "ACTIVE",
):
    document = Document(
        tenant_id=tenant_id,
        title=title,
        document_type="POLICY",
        department=department,
        classification=classification,
        owner_user_id=owner_id,
        status=status_value,
        index_status="INDEXED",
        current_version=1,
        file_name=f"{title.lower().replace(' ', '_')}.md",
        mime_type="text/markdown",
        size_bytes=len(content),
        checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
    )
    session.add(document)
    session.flush()
    session.add(
        DocumentStorageObject(
            tenant_id=tenant_id,
            document_id=document.id,
            version=1,
            bucket="local",
            object_key=f"tenant/{tenant_id}/{document.id}/v1/doc.md",
            content_type="text/markdown",
            size_bytes=len(content),
            checksum_sha256=document.checksum_sha256,
        )
    )
    session.add(
        DocumentVersion(
            tenant_id=tenant_id,
            document_id=document.id,
            version=1,
            checksum_sha256=document.checksum_sha256,
            size_bytes=len(content),
            created_by=owner_id,
        )
    )
    session.add(
        DocumentAccessPolicy(
            tenant_id=tenant_id,
            document_id=document.id,
            version=1,
            classification=classification,
            allowed_roles=allowed_roles,
            allowed_groups=[],
            allowed_departments=[],
            allowed_user_ids=[],
            denied_user_ids=[],
            policy_version=f"policy-doc-{document.id.hex[:8]}-v1",
        )
    )
    session.add(
        IngestionJob(
            tenant_id=tenant_id,
            document_id=document.id,
            status="SUCCEEDED",
            stage="completed",
            chunk_count=2,
            finished_at=datetime.now(tz=UTC),
        )
    )
    session.flush()
    _chunk(session, document, 0, content)
    _chunk(session, document, 1, content + "\n\nAdditional control detail and review cadence.")
    document.chunk_count = 2
    return document


@pytest.fixture(scope="session")
def seeded(database) -> dict[str, object]:
    with admin_transaction() as session:
        ensure_permissions(session)
        tenant_a = Tenant(slug="acme", name="Acme Industries", status="ACTIVE")
        tenant_b = Tenant(slug="globex", name="Globex Corporation", status="ACTIVE")
        session.add_all([tenant_a, tenant_b])
        session.flush()
        IDS["tenant_a"] = tenant_a.id
        IDS["tenant_b"] = tenant_b.id
        roles_a = ensure_tenant_roles(session, tenant_a.id)
        roles_b = ensure_tenant_roles(session, tenant_b.id)

        def make_user(key: str, tenant, email: str, status="ACTIVE") -> User:
            user = User(email=email, display_name=key.replace("_", " ").title(), status=status)
            session.add(user)
            session.flush()
            ensure_membership(session, tenant_id=tenant.id, user=user, department="Operations")
            IDS[key] = user.id
            return user

        admin_a = make_user("admin_a", tenant_a, "admin.a@acme.test")
        employee_a = make_user("employee_a", tenant_a, "employee.a@acme.test")
        hr_a = make_user("hr_a", tenant_a, "hr.a@acme.test")
        suspended_a = make_user("suspended_a", tenant_a, "suspended.a@acme.test", status="SUSPENDED")
        employee_b = make_user("employee_b", tenant_b, "employee.b@globex.test")
        employee_a2 = make_user("employee_a2", tenant_a, "employee.a2@acme.test")

        assign_role(session, tenant_id=tenant_a.id, user_id=admin_a.id, role=roles_a["TENANT_ADMIN"])
        assign_role(session, tenant_id=tenant_a.id, user_id=employee_a.id, role=roles_a["EMPLOYEE"])
        assign_role(session, tenant_id=tenant_a.id, user_id=employee_a2.id, role=roles_a["EMPLOYEE"])
        assign_role(session, tenant_id=tenant_a.id, user_id=hr_a.id, role=roles_a["HR"])
        assign_role(session, tenant_id=tenant_a.id, user_id=suspended_a.id, role=roles_a["EMPLOYEE"])
        assign_role(session, tenant_id=tenant_b.id, user_id=employee_b.id, role=roles_b["EMPLOYEE"])

        group = Group(tenant_id=tenant_a.id, name="FINANCE_TEAM")
        session.add(group)
        session.flush()
        session.add(
            GroupMembership(tenant_id=tenant_a.id, group_id=group.id, user_id=employee_a2.id)
        )
        IDS["group_finance"] = group.id

        all_roles = sorted(roles_a)
        public_doc = _create_document(
            session,
            tenant_id=tenant_a.id,
            title="Travel Policy",
            classification="INTERNAL",
            department="Operations",
            allowed_roles=all_roles,
            owner_id=admin_a.id,
            content=(
                "Travel Policy. Employees must book travel through the approved portal. "
                "Receipts are required within fourteen days of return. "
                "International travel needs manager approval before booking."
            ),
        )
        hr_doc = _create_document(
            session,
            tenant_id=tenant_a.id,
            title="Restricted HR Investigation Notes",
            classification="RESTRICTED",
            department="People",
            allowed_roles=["HR", "TENANT_ADMIN"],
            owner_id=hr_a.id,
            content=(
                "Restricted HR Investigation Notes. The investigation concerns a grievance "
                "raised in the People team and is limited to HR and the tenant administrator."
            ),
        )
        finance_doc = _create_document(
            session,
            tenant_id=tenant_a.id,
            title="Finance Close Checklist",
            classification="CONFIDENTIAL",
            department="Finance",
            allowed_roles=["FINANCE", "TENANT_ADMIN", "EXECUTIVE"],
            owner_id=admin_a.id,
            content=(
                "Finance Close Checklist. Controllers reconcile the general ledger before the "
                "close deadline and confirm variance explanations are documented."
            ),
        )
        globex_doc = _create_document(
            session,
            tenant_id=tenant_b.id,
            title="Globex Onboarding Handbook",
            classification="INTERNAL",
            department="Operations",
            allowed_roles=sorted(roles_b),
            owner_id=employee_b.id,
            content=(
                "Globex Onboarding Handbook. New starters complete security training in week one "
                "and receive a laptop from the approved hardware catalogue."
            ),
        )
        archived_doc = _create_document(
            session,
            tenant_id=tenant_a.id,
            title="Archived Vendor Memo",
            classification="INTERNAL",
            department="Operations",
            allowed_roles=all_roles,
            owner_id=admin_a.id,
            content="Archived Vendor Memo. Superseded vendor guidance retained for records only.",
            status_value="ARCHIVED",
        )
        IDS.update(
            {
                "public_doc": public_doc.id,
                "hr_doc": hr_doc.id,
                "finance_doc": finance_doc.id,
                "globex_doc": globex_doc.id,
                "archived_doc": archived_doc.id,
            }
        )
        return {
            "tenant_a": str(tenant_a.id),
            "tenant_b": str(tenant_b.id),
            "users": {
                "admin_a": str(admin_a.id),
                "employee_a": str(employee_a.id),
                "employee_a2": str(employee_a2.id),
                "hr_a": str(hr_a.id),
                "suspended_a": str(suspended_a.id),
                "employee_b": str(employee_b.id),
            },
        }


@pytest.fixture(scope="session")
def client(seeded) -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def token_for(key: str) -> str:
    from app.core.config import get_settings

    settings = get_settings()
    token, _ttl = issue_dev_token(
        user_id=IDS[key],
        email=f"{key.replace('_', '.')}@acme.test",
        ttl_seconds=3600,
    )
    assert settings.auth_mode == "dev"
    return token


def auth_headers(key: str, tenant_key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token_for(key)}"}
    if tenant_key:
        headers["X-Tenant-Id"] = str(IDS[tenant_key])
    return headers


@pytest.fixture()
def admin_headers() -> dict[str, str]:
    return auth_headers("admin_a", "tenant_a")


@pytest.fixture()
def employee_headers() -> dict[str, str]:
    return auth_headers("employee_a", "tenant_a")


@pytest.fixture()
def tenant_ids() -> dict[str, uuid.UUID]:
    return {"tenant_a": IDS["tenant_a"], "tenant_b": IDS["tenant_b"]}


@pytest.fixture()
def doc_ids() -> dict[str, uuid.UUID]:
    return {
        "public": IDS["public_doc"],
        "hr": IDS["hr_doc"],
        "finance": IDS["finance_doc"],
        "globex": IDS["globex_doc"],
        "archived": IDS["archived_doc"],
    }
