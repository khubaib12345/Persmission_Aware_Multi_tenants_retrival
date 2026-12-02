"""Permission-aware retrieval: unauthorized chunks never become candidates."""

from __future__ import annotations

import pytest

from app.db.session import scoped_session
from app.services.policy import load_subject
from app.services.retrieval import RetrievalService
from tests.conftest import IDS, auth_headers

pytestmark = pytest.mark.security


def test_retrieval_never_returns_other_tenant_chunks(seeded) -> None:
    with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["employee_a"]) as session:
        subject = load_subject(session, user_id=IDS["employee_a"], tenant_id=IDS["tenant_a"])
        outcome = RetrievalService().search(
            session, subject=subject, query="Globex onboarding laptop security training", top_k=20
        )
    assert all(chunk.document_id != IDS["globex_doc"] for chunk in outcome.chunks)


def test_restricted_chunk_absent_from_results_and_log(seeded) -> None:
    with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["employee_a"]) as session:
        subject = load_subject(session, user_id=IDS["employee_a"], tenant_id=IDS["tenant_a"])
        outcome = RetrievalService().search(
            session, subject=subject, query="grievance investigation HR restricted", top_k=20
        )
        assert all(chunk.document_id != IDS["hr_doc"] for chunk in outcome.chunks)
        # The retrieval event records identifiers/counts, never chunk text.
        from app.models.collaboration import RetrievalEvent

        event = session.get(RetrievalEvent, outcome.retrieval_event_id)
        serialized = str(event.permitted_document_ids) + str(event.filters)
    assert "grievance" not in serialized.lower()


def test_archived_documents_are_not_retrievable(seeded) -> None:
    with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["admin_a"]) as session:
        subject = load_subject(session, user_id=IDS["admin_a"], tenant_id=IDS["tenant_a"])
        outcome = RetrievalService().search(
            session, subject=subject, query="Archived Vendor Memo superseded vendor guidance", top_k=20
        )
    assert all(chunk.document_id != IDS["archived_doc"] for chunk in outcome.chunks)


def test_api_retrieval_requires_tenant_header(client, seeded) -> None:
    response = client.post(
        "/api/v1/retrieval/search",
        json={"query": "travel"},
        headers={"Authorization": auth_headers("employee_a")["Authorization"]},
    )
    assert response.status_code == 401


def test_retrieval_event_inspection_is_permission_gated(client, seeded) -> None:
    response = client.get(
        "/api/v1/retrieval/events", headers=auth_headers("employee_a", "tenant_a")
    )
    assert response.status_code == 403
    admin = client.get("/api/v1/retrieval/events", headers=auth_headers("admin_a", "tenant_a"))
    assert admin.status_code == 200


def test_retrieval_denies_action_when_tenant_membership_removed(client, seeded) -> None:
    from sqlalchemy import select

    from app.db.session import admin_transaction
    from app.models.identity import TenantMembership

    with admin_transaction() as session:
        membership = session.execute(
            select(TenantMembership).where(
                TenantMembership.tenant_id == IDS["tenant_a"],
                TenantMembership.user_id == IDS["employee_a2"],
            )
        ).scalar_one()
        membership.status = "REMOVED"
        session.flush()
    try:
        response = client.post(
            "/api/v1/retrieval/search",
            json={"query": "finance close"},
            headers=auth_headers("employee_a2", "tenant_a"),
        )
        assert response.status_code == 403
    finally:
        with admin_transaction() as session:
            membership = session.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == IDS["tenant_a"],
                    TenantMembership.user_id == IDS["employee_a2"],
                )
            ).scalar_one()
            membership.status = "ACTIVE"
            membership.permission_version += 1
            session.flush()
