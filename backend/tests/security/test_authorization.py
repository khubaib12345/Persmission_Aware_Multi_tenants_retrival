"""Authorization matrix: roles, revocation, suspension, expiry, caches."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.db.session import admin_transaction, scoped_session
from app.models.identity import Role, TenantMembership, User, UserRole
from app.services.policy import evaluate_document, load_subject
from app.services.retrieval import RetrievalService, cache as retrieval_cache
from tests.conftest import IDS, auth_headers, token_for

pytestmark = pytest.mark.security


def test_employee_cannot_read_restricted_hr_document(client, seeded) -> None:
    response = client.get(
        f"/api/v1/documents/{IDS['hr_doc']}",
        headers=auth_headers("employee_a", "tenant_a"),
    )
    assert response.status_code == 404
    assert "Restricted HR" not in response.text


def test_hr_user_can_read_restricted_document(client, seeded) -> None:
    response = client.get(
        f"/api/v1/documents/{IDS['hr_doc']}",
        headers=auth_headers("hr_a", "tenant_a"),
    )
    assert response.status_code == 200
    assert response.json()["can_read"] is True


def test_employee_cannot_read_finance_confidential_document(client, seeded) -> None:
    response = client.get(
        f"/api/v1/documents/{IDS['finance_doc']}",
        headers=auth_headers("employee_a", "tenant_a"),
    )
    assert response.status_code == 404


def test_suspended_user_is_rejected(client, seeded) -> None:
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_for('suspended_a')}"})
    assert response.status_code == 403


def test_suspended_user_token_cannot_retrieve(client, seeded) -> None:
    response = client.post(
        "/api/v1/retrieval/search",
        json={"query": "travel portal", "top_k": 5},
        headers=auth_headers("suspended_a", "tenant_a"),
    )
    assert response.status_code in (401, 403)


def test_permission_revocation_takes_effect_immediately(client, seeded) -> None:
    headers = auth_headers("employee_a", "tenant_a")
    before = client.post(
        "/api/v1/retrieval/search",
        json={"query": "travel portal receipts", "top_k": 10},
        headers=headers,
    )
    assert before.status_code == 200
    assert any(item["document_id"] == str(IDS["public_doc"]) for item in before.json()["results"])

    with admin_transaction() as session:
        employee = session.get(User, IDS["employee_a"])
        membership = session.execute(
            select(TenantMembership).where(
                TenantMembership.tenant_id == IDS["tenant_a"],
                TenantMembership.user_id == employee.id,
            )
        ).scalar_one()
        membership.status = "SUSPENDED"
        membership.permission_version += 1
        session.flush()

    try:
        after = client.post(
            "/api/v1/retrieval/search",
            json={"query": "travel portal receipts", "top_k": 10},
            headers=headers,
        )
        assert after.status_code in (401, 403)
        detail = client.get(f"/api/v1/documents/{IDS['public_doc']}", headers=headers)
        assert detail.status_code in (401, 403, 404)
    finally:
        with admin_transaction() as session:
            membership = session.execute(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == IDS["tenant_a"],
                    TenantMembership.user_id == IDS["employee_a"],
                )
            ).scalar_one()
            membership.status = "ACTIVE"
            membership.permission_version += 1
            session.flush()


def test_group_removal_revokes_retrieval(seeded) -> None:
    """employee_a2 gets FINANCE via group grant; removing it must deny."""
    with admin_transaction() as session:
        from app.models.documents import DocumentAccessPolicy
        from app.models.identity import Group

        group = session.execute(
            select(Group).where(Group.tenant_id == IDS["tenant_a"], Group.name == "FINANCE_TEAM")
        ).scalar_one()
        policy = session.execute(
            select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == IDS["finance_doc"])
        ).scalar_one()
        policy.allowed_groups = ["FINANCE_TEAM"]
        policy.allowed_roles = ["FINANCE", "TENANT_ADMIN"]
        session.flush()

    with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["employee_a2"]) as session:
        subject = load_subject(session, user_id=IDS["employee_a2"], tenant_id=IDS["tenant_a"])
        assert "FINANCE_TEAM" in subject.groups
        outcome = RetrievalService().search(
            session, subject=subject, query="finance close checklist ledger", top_k=10
        )
        assert any(chunk.document_id == IDS["finance_doc"] for chunk in outcome.chunks)

    with admin_transaction() as session:
        from app.models.identity import Group, GroupMembership

        group = session.execute(
            select(Group).where(Group.tenant_id == IDS["tenant_a"], Group.name == "FINANCE_TEAM")
        ).scalar_one()
        membership = session.execute(
            select(GroupMembership).where(
                GroupMembership.group_id == group.id, GroupMembership.user_id == IDS["employee_a2"]
            )
        ).scalar_one()
        session.delete(membership)
        tenant_membership = session.execute(
            select(TenantMembership).where(
                TenantMembership.tenant_id == IDS["tenant_a"],
                TenantMembership.user_id == IDS["employee_a2"],
            )
        ).scalar_one()
        tenant_membership.permission_version += 1
        session.flush()

    with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["employee_a2"]) as session:
        subject = load_subject(session, user_id=IDS["employee_a2"], tenant_id=IDS["tenant_a"])
        assert "FINANCE_TEAM" not in subject.groups
        outcome = RetrievalService().search(
            session, subject=subject, query="finance close checklist ledger", top_k=10
        )
        assert all(chunk.document_id != IDS["finance_doc"] for chunk in outcome.chunks)


def test_expired_role_grant_is_ignored(seeded) -> None:
    with admin_transaction() as session:
        role = session.execute(
            select(Role).where(Role.tenant_id == IDS["tenant_a"], Role.name == "HR")
        ).scalar_one()
        user_role = session.execute(
            select(UserRole).where(
                UserRole.tenant_id == IDS["tenant_a"],
                UserRole.user_id == IDS["hr_a"],
                UserRole.role_id == role.id,
            )
        ).scalar_one()
        user_role.expires_at = datetime.now(tz=UTC) - timedelta(minutes=1)
        session.flush()
    try:
        with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["hr_a"]) as session:
            subject = load_subject(session, user_id=IDS["hr_a"], tenant_id=IDS["tenant_a"])
            assert "HR" not in subject.roles
    finally:
        with admin_transaction() as session:
            user_role = session.execute(
                select(UserRole).where(
                    UserRole.tenant_id == IDS["tenant_a"], UserRole.user_id == IDS["hr_a"]
                )
            ).scalars().first()
            user_role.expires_at = None
            session.flush()


def test_cache_key_includes_policy_version(seeded) -> None:
    from app.services.retrieval import cache_key

    with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["employee_a"]) as session:
        subject = load_subject(session, user_id=IDS["employee_a"], tenant_id=IDS["tenant_a"])
    base = cache_key(
        subject=subject,
        query="travel policy",
        top_k=5,
        threshold=0.1,
        embedding_model="m1",
        index_version="idx1",
    )
    subject.permission_version += 1
    subject.policy_version = subject.policy_version + "-changed"
    changed = cache_key(
        subject=subject,
        query="travel policy",
        top_k=5,
        threshold=0.1,
        embedding_model="m1",
        index_version="idx1",
    )
    assert base != changed
    retrieval_cache.clear()


def test_tenant_admin_without_acl_grant_is_denied(seeded) -> None:
    """Tenant administrators do not automatically read restricted documents."""
    with admin_transaction() as session:
        from app.models.documents import Document, DocumentAccessPolicy

        document = session.get(Document, IDS["hr_doc"])
        policy = session.execute(
            select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == document.id)
        ).scalar_one()
        policy.allowed_roles = ["HR"]  # TENANT_ADMIN removed from the ACL
        session.flush()
    try:
        with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["admin_a"]) as session:
            subject = load_subject(session, user_id=IDS["admin_a"], tenant_id=IDS["tenant_a"])
            from app.models.documents import Document, DocumentAccessPolicy

            document = session.get(Document, IDS["hr_doc"])
            policy = session.execute(
                select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == document.id)
            ).scalar_one()
            decision = evaluate_document(subject, document, policy)
        assert decision.allowed is False
    finally:
        with admin_transaction() as session:
            from app.models.documents import DocumentAccessPolicy

            policy = session.execute(
                select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == IDS["hr_doc"])
            ).scalar_one()
            policy.allowed_roles = ["HR", "TENANT_ADMIN"]
            session.flush()


def test_deny_rule_beats_allow_rule(seeded) -> None:
    with admin_transaction() as session:
        from app.models.documents import Document, DocumentAccessPolicy

        document = session.get(Document, IDS["public_doc"])
        policy = session.execute(
            select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == document.id)
        ).scalar_one()
        policy.denied_user_ids = [IDS["employee_a"]]
        session.flush()
    try:
        with scoped_session(tenant_id=IDS["tenant_a"], user_id=IDS["employee_a"]) as session:
            subject = load_subject(session, user_id=IDS["employee_a"], tenant_id=IDS["tenant_a"])
            from app.models.documents import Document, DocumentAccessPolicy

            document = session.get(Document, IDS["public_doc"])
            policy = session.execute(
                select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == document.id)
            ).scalar_one()
            decision = evaluate_document(subject, document, policy)
        assert decision.allowed is False
        assert decision.reason == "user_explicitly_denied"
    finally:
        with admin_transaction() as session:
            from app.models.documents import DocumentAccessPolicy

            policy = session.execute(
                select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == IDS["public_doc"])
            ).scalar_one()
            policy.denied_user_ids = []
            session.flush()
