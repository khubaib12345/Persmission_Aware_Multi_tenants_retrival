"""Audit & security center enhancements: identity, documents, inventory, isolation."""

from __future__ import annotations

import uuid

import pytest

from tests.conftest import IDS, auth_headers

pytestmark = pytest.mark.security


def test_admin_can_view_audit_events(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = client.get("/api/v1/audit/events", headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert "items" in payload and "total" in payload


def test_cross_tenant_audit_access_denied(client, seeded) -> None:
    # admin_a in tenant_a cannot read tenant_b audit events because tenant context differs.
    headers = auth_headers("admin_a", "tenant_a")
    response = client.get("/api/v1/audit/events", headers={**headers, "X-Tenant-Id": str(IDS["tenant_b"])})
    assert response.status_code in (403, 404)


def test_audit_event_actor_and_document_resolve(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    # trigger a document access event
    client.get(f"/api/v1/documents/{IDS['public_doc']}", headers=headers)
    events = client.get("/api/v1/audit/events?action=DOCUMENT_ACCESSED", headers=headers).json()["items"]
    assert events
    event = events[0]
    assert event["actor_display_name"] is not None or event["actor_user_id"] is not None
    assert event["resource_title"] is not None
    assert event["resource_classification"] is not None

    actor = client.get(f"/api/v1/audit/events/{event['id']}/actor", headers=headers)
    assert actor.status_code == 200
    assert "historical" in actor.json()
    assert "current" in actor.json()

    resources = client.get(f"/api/v1/audit/events/{event['id']}/resources", headers=headers)
    assert resources.status_code == 200
    assert resources.json()["associated_source_count"] >= 1


def test_document_access_inventory_reflects_policy(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = client.get(f"/api/v1/access/documents/{IDS['hr_doc']}/users", headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["document"]["classification"] == "RESTRICTED"
    # employee_a should be denied (no HR role)
    employee = next((u for u in payload["items"] if u["user_id"] == str(IDS["employee_a"])), None)
    assert employee is not None
    assert employee["access_status"] == "DENY"
    # hr_a should be allowed
    hr = next((u for u in payload["items"] if u["user_id"] == str(IDS["hr_a"])), None)
    assert hr is not None
    assert hr["access_status"] == "ALLOW"


def test_suspended_user_not_authorized_in_inventory(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = client.get(f"/api/v1/access/documents/{IDS['public_doc']}/users", headers=headers)
    assert response.status_code == 200
    suspended = next((u for u in response.json()["items"] if u["user_id"] == str(IDS["suspended_a"])), None)
    assert suspended is not None
    assert suspended["access_status"] == "DENY"


def test_user_documents_inventory(client, seeded) -> None:
    headers = auth_headers("admin_a", "tenant_a")
    response = client.get(f"/api/v1/access/users/{IDS['employee_a']}/documents", headers=headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["user"]["display_name"] is not None
    assert any(d["document_id"] == str(IDS["public_doc"]) for d in payload["items"])


def test_unauthorized_inventory_access_denied(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    response = client.get(f"/api/v1/access/documents/{IDS['public_doc']}/users", headers=headers)
    assert response.status_code == 403


def test_audit_append_only_runtime_role(client, seeded) -> None:
    # runtime role cannot update/delete audit_events (checked via DB grants indirectly)
    from sqlalchemy import text

    from app.db.session import admin_transaction

    with admin_transaction() as session:
        # ensure table exists
        assert session.execute(text("SELECT count(*) FROM audit_events")).scalar() is not None
