"""Tenant isolation at the database (RLS) and API layers."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app.db.session import SessionLocal, request_session, set_tenant_context
from tests.conftest import IDS, auth_headers

pytestmark = pytest.mark.security


def test_runtime_role_cannot_bypass_rls() -> None:
    with SessionLocal() as session:
        row = session.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
    assert row[0] is False, "runtime role must not be superuser"
    assert row[1] is False, "runtime role must not have BYPASSRLS"


def test_no_tenant_context_returns_no_tenant_rows(tenant_ids) -> None:
    with SessionLocal() as session:
        documents = session.execute(text("SELECT count(*) FROM documents")).scalar_one()
        chunks = session.execute(text("SELECT count(*) FROM document_chunks")).scalar_one()
        tenants = session.execute(text("SELECT count(*) FROM tenants")).scalar_one()
    assert documents == 0
    assert chunks == 0
    assert tenants == 0


def test_tenant_context_only_exposes_own_tenant(tenant_ids) -> None:
    with request_session() as session:
        set_tenant_context(session, tenant_ids["tenant_a"])
        leaked = session.execute(
            text("SELECT count(*) FROM documents WHERE tenant_id <> current_setting('app.tenant_id')::uuid")
        ).scalar_one()
        visible = session.execute(text("SELECT count(*) FROM documents")).scalar_one()
    assert leaked == 0
    assert visible >= 1


def test_tenant_context_does_not_survive_transaction(tenant_ids) -> None:
    """Pooled connections must not retain another request's tenant context."""
    with request_session() as session:
        set_tenant_context(session, tenant_ids["tenant_a"])
        assert session.execute(text("SELECT count(*) FROM documents")).scalar_one() > 0
    with SessionLocal() as fresh:
        assert fresh.execute(text("SELECT count(*) FROM documents")).scalar_one() == 0
        assert fresh.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar_one() == ""


def test_cross_tenant_document_lookup_returns_nothing(tenant_ids) -> None:
    with request_session() as session:
        set_tenant_context(session, tenant_ids["tenant_b"])
        result = session.execute(
            text("SELECT count(*) FROM documents WHERE id = :id"),
            {"id": IDS["public_doc"]},
        ).scalar_one()
    assert result == 0


def test_api_forged_tenant_header_is_denied(client, seeded) -> None:
    response = client.get(
        "/api/v1/documents",
        headers=auth_headers("employee_a", "tenant_b"),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "permission_denied"


def test_api_cross_tenant_document_id_is_not_found(client, seeded) -> None:
    response = client.get(
        f"/api/v1/documents/{IDS['globex_doc']}",
        headers=auth_headers("employee_a", "tenant_a"),
    )
    assert response.status_code == 404


def test_api_cross_tenant_conversation_is_not_found(client, seeded) -> None:
    created = client.post(
        "/api/v1/chat/conversations",
        json={"title": "Acme private conversation"},
        headers=auth_headers("employee_a", "tenant_a"),
    )
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    response = client.get(
        f"/api/v1/chat/conversations/{conversation_id}",
        headers=auth_headers("employee_b", "tenant_b"),
    )
    assert response.status_code == 404


def test_audit_endpoint_requires_audit_permission(client, seeded) -> None:
    denied = client.get("/api/v1/audit/events", headers=auth_headers("employee_a", "tenant_a"))
    assert denied.status_code == 403
    allowed = client.get("/api/v1/audit/events", headers=auth_headers("admin_a", "tenant_a"))
    assert allowed.status_code == 200
    for item in allowed.json()["items"]:
        assert item["tenant_id"] == str(IDS["tenant_a"])
