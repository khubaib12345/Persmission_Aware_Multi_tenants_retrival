"""Document access inventory and effective permission endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, client_ip, require_tenant, requires
from app.core.errors import NotFound, PermissionDenied
from app.models.documents import Document, DocumentAccessPolicy
from app.models.identity import Group, GroupMembership, Role, Tenant, TenantMembership, User, UserRole
from app.schemas.api import DocumentSummary
from app.services.audit import record_audit
from app.services.policy import AccessSubject, evaluate_document, load_subject

router = APIRouter(prefix="/access", tags=["access"])


def _tenant_id(context: RequestContext) -> uuid.UUID:
    assert context.subject is not None
    return context.subject.tenant_id


def _doc_policy(session: Session, document_id: uuid.UUID) -> DocumentAccessPolicy | None:
    return session.execute(
        select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == document_id)
    ).scalar_one_or_none()


def _user_roles(session: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[str]:
    return sorted(
        {
            row[0]
            for row in session.execute(
                select(Role.name)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.tenant_id == tenant_id, UserRole.user_id == user_id)
            ).all()
        }
    )


def _user_groups(session: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[str]:
    return sorted(
        {
            row[0]
            for row in session.execute(
                select(Group.name)
                .join(GroupMembership, GroupMembership.group_id == Group.id)
                .where(GroupMembership.tenant_id == tenant_id, GroupMembership.user_id == user_id)
            ).all()
        }
    )


@router.get("/documents", response_model=dict)
def list_access_documents(
    search: str | None = Query(default=None, max_length=200),
    classification: str | None = Query(default=None, max_length=40),
    department: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> dict:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    base = select(Document).where(Document.tenant_id == tenant_id, Document.deleted_at.is_(None))
    if search:
        base = base.where(Document.title.ilike(f"%{search.strip()}%") | Document.file_name.ilike(f"%{search.strip()}%"))
    if classification:
        base = base.where(Document.classification == classification.upper())
    if department:
        base = base.where(Document.department == department)
    if status_filter:
        base = base.where(Document.status == status_filter.upper())
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(base.order_by(Document.title.asc()).limit(limit).offset(offset)).scalars().all()
    return {
        "items": [DocumentSummary.model_validate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/documents/{document_id}/users", response_model=dict)
def document_users(
    document_id: uuid.UUID,
    decision_filter: str | None = Query(default=None, alias="decision", max_length=16),
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> dict:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    document = context.session.execute(
        select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id, Document.deleted_at.is_(None))
    ).scalar_one_or_none()
    if document is None:
        raise NotFound("Document not found.")
    policy = _doc_policy(context.session, document.id)

    # Candidate users in this tenant.
    base = (
        select(User, TenantMembership)
        .join(TenantMembership, TenantMembership.user_id == User.id)
        .where(TenantMembership.tenant_id == tenant_id)
    )
    if search:
        pattern = f"%{search.strip()}%"
        base = base.where(User.email.ilike(pattern) | User.display_name.ilike(pattern))
    total_users = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(base.order_by(User.display_name.asc()).limit(limit).offset(offset)).all()

    items = []
    for user, membership in rows:
        try:
            subject = load_subject(context.session, user_id=user.id, tenant_id=tenant_id)
        except Exception:
            continue
        decision = evaluate_document(subject, document, policy)
        access_status = "ALLOW" if decision.allowed else "DENY"
        if decision_filter and access_status != decision_filter.upper():
            continue
        items.append(
            {
                "user_id": str(user.id),
                "display_name": user.display_name,
                "email": user.email,
                "department": membership.department,
                "roles": subject.roles,
                "groups": subject.groups,
                "account_status": user.status,
                "membership_status": membership.status,
                "access_status": access_status,
                "reason": decision.reason,
                "policy_version": decision.policy_version,
                "evaluated_at": datetime.now(tz=UTC).isoformat(),
            }
        )

    return {
        "document": {
            "id": str(document.id),
            "title": document.title,
            "tenant_id": str(document.tenant_id),
            "department": document.department,
            "classification": document.classification,
            "owner_user_id": str(document.owner_user_id) if document.owner_user_id else None,
            "current_version": document.current_version,
            "status": document.status,
        },
        "policy": {
            "policy_version": policy.policy_version if policy else None,
            "classification": policy.classification if policy else None,
            "allowed_roles": policy.allowed_roles if policy else [],
            "allowed_groups": policy.allowed_groups if policy else [],
            "allowed_departments": policy.allowed_departments if policy else [],
            "allowed_user_ids": [str(x) for x in (policy.allowed_user_ids if policy else [])],
            "denied_user_ids": [str(x) for x in (policy.denied_user_ids if policy else [])],
            "denied_roles": policy.denied_roles if policy else [],
            "requires_explicit_grant": policy.requires_explicit_grant if policy else False,
            "expires_at": policy.expires_at.isoformat() if policy and policy.expires_at else None,
            "effective_from": policy.effective_from.isoformat() if policy and policy.effective_from else None,
        },
        "items": items,
        "total": total_users,
        "limit": limit,
        "offset": offset,
    }


@router.get("/users/{user_id}/documents", response_model=dict)
def user_documents(
    user_id: uuid.UUID,
    decision_filter: str | None = Query(default=None, alias="decision", max_length=16),
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=25, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> dict:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    target_user = context.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if target_user is None:
        raise NotFound("User not found.")
    _membership = context.session.execute(
        select(TenantMembership).where(TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == user_id)
    ).scalar_one_or_none()
    if _membership is None:
        raise NotFound("User not found in this organization.")
    try:
        subject = load_subject(context.session, user_id=user_id, tenant_id=tenant_id)
    except Exception as exc:
        raise NotFound("Target user is not active in this organization.") from exc

    base = select(Document).where(Document.tenant_id == tenant_id, Document.deleted_at.is_(None))
    if search:
        base = base.where(Document.title.ilike(f"%{search.strip()}%"))
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(base.order_by(Document.title.asc()).limit(limit).offset(offset)).scalars().all()

    items = []
    for document in rows:
        policy = _doc_policy(context.session, document.id)
        decision = evaluate_document(subject, document, policy)
        access_status = "ALLOW" if decision.allowed else "DENY"
        if decision_filter and access_status != decision_filter.upper():
            continue
        items.append(
            {
                "document_id": str(document.id),
                "title": document.title,
                "classification": document.classification,
                "department": document.department,
                "status": document.status,
                "current_version": document.current_version,
                "access_status": access_status,
                "reason": decision.reason,
                "policy_version": decision.policy_version,
            }
        )

    return {
        "user": {
            "user_id": str(target_user.id),
            "display_name": target_user.display_name,
            "email": target_user.email,
            "department": _membership.department,
            "roles": subject.roles,
            "groups": subject.groups,
            "account_status": target_user.status,
            "membership_status": _membership.status,
        },
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/documents/{document_id}/policy", response_model=dict)
def document_policy(
    document_id: uuid.UUID,
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> dict:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    document = context.session.execute(
        select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id, Document.deleted_at.is_(None))
    ).scalar_one_or_none()
    if document is None:
        raise NotFound("Document not found.")
    policy = _doc_policy(context.session, document.id)
    if policy is None:
        raise NotFound("Access policy not found.")
    return {
        "document_id": str(document.id),
        "title": document.title,
        "tenant_id": str(document.tenant_id),
        "department": document.department,
        "classification": document.classification,
        "owner_user_id": str(document.owner_user_id) if document.owner_user_id else None,
        "current_version": document.current_version,
        "status": document.status,
        "policy": {
            "policy_version": policy.policy_version,
            "classification": policy.classification,
            "allowed_roles": policy.allowed_roles,
            "allowed_groups": policy.allowed_groups,
            "allowed_departments": policy.allowed_departments,
            "allowed_user_ids": [str(x) for x in policy.allowed_user_ids],
            "denied_user_ids": [str(x) for x in policy.denied_user_ids],
            "denied_roles": policy.denied_roles,
            "requires_explicit_grant": policy.requires_explicit_grant,
            "effective_from": policy.effective_from.isoformat() if policy.effective_from else None,
            "expires_at": policy.expires_at.isoformat() if policy.expires_at else None,
        },
    }
