"""Audit logging.

Audit records never contain document text, prompts, tokens or credentials.
They are written inside the caller's transaction so a rolled-back operation
leaves no false "success" record.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import get_correlation_id, get_request_id
from app.core.logging import get_logger
from app.models.collaboration import AuditEvent
from app.models.documents import Document, DocumentAccessPolicy
from app.models.identity import Group, GroupMembership, Role, RolePermission, Tenant, TenantMembership, User, UserRole

logger = get_logger(__name__)

MAX_METADATA_KEYS = 24
FORBIDDEN_METADATA_KEYS = {
    "content",
    "text",
    "chunk_text",
    "prompt",
    "answer",
    "body",
    "token",
    "password",
    "secret",
    "authorization",
    "api_key",
}


def _sanitize(metadata: dict[str, Any] | None) -> dict[str, Any]:
    if not metadata:
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in list(metadata.items())[:MAX_METADATA_KEYS]:
        if str(key).lower() in FORBIDDEN_METADATA_KEYS:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            cleaned[str(key)] = value[:200] if isinstance(value, str) else value
        elif isinstance(value, uuid.UUID):
            cleaned[str(key)] = str(value)
        elif isinstance(value, (list, tuple)):
            cleaned[str(key)] = [str(item)[:80] for item in list(value)[:20]]
        else:
            cleaned[str(key)] = str(value)[:200]
    return cleaned


def record_audit_committed(
    *,
    tenant_id: uuid.UUID,
    action: str,
    actor_user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    decision: str = "NONE",
    policy_version: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
    request_id: str | None = None,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    origin: str = "APPLICATION",
    actor_display_name: str | None = None,
    actor_email: str | None = None,
    actor_status: str | None = None,
    actor_department: str | None = None,
    actor_roles: list[str] | None = None,
    actor_groups: list[str] | None = None,
    actor_membership_status: str | None = None,
    resource_title: str | None = None,
    resource_classification: str | None = None,
    resource_version: int | None = None,
    resource_chunk_ids: list[str] | None = None,
) -> None:
    """Write an audit row in its own transaction, even if the request later fails."""
    from app.db.session import SessionLocal, set_tenant_context, set_user_context

    with SessionLocal() as session:
        set_tenant_context(session, tenant_id)
        set_user_context(session, actor_user_id)
        record_audit(
            session,
            tenant_id=tenant_id,
            action=action,
            actor_user_id=actor_user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            decision=decision,
            policy_version=policy_version,
            reason=reason,
            metadata=metadata,
            request_id=request_id,
            correlation_id=correlation_id,
            ip_address=ip_address,
            user_agent=user_agent,
            origin=origin,
            actor_display_name=actor_display_name,
            actor_email=actor_email,
            actor_status=actor_status,
            actor_department=actor_department,
            actor_roles=actor_roles,
            actor_groups=actor_groups,
            actor_membership_status=actor_membership_status,
            resource_title=resource_title,
            resource_classification=resource_classification,
            resource_version=resource_version,
            resource_chunk_ids=resource_chunk_ids,
        )
        session.commit()


def record_denial_committed(
    *,
    tenant_id: uuid.UUID,
    action: str,
    actor_user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    policy_version: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
    request_id: str | None = None,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    origin: str = "APPLICATION",
    actor_display_name: str | None = None,
    actor_email: str | None = None,
    actor_status: str | None = None,
    actor_department: str | None = None,
    actor_roles: list[str] | None = None,
    actor_groups: list[str] | None = None,
    actor_membership_status: str | None = None,
    resource_title: str | None = None,
    resource_classification: str | None = None,
    resource_version: int | None = None,
    resource_chunk_ids: list[str] | None = None,
) -> None:
    """Write a DENY audit row in its own transaction, then let the caller raise.

    Routes audit the denial and immediately raise 404/403, which rolls the
    request transaction back — the row would vanish with it. A separate
    session (same runtime role, same tenant context) commits the evidence while
    the HTTP response still hides the resource.
    """
    from app.core.context import get_correlation_id, get_request_id
    from app.db.session import SessionLocal, set_tenant_context, set_user_context

    if request_id is None:
        request_id = get_request_id()
    if correlation_id is None:
        correlation_id = get_correlation_id()

    with SessionLocal() as session:
        set_tenant_context(session, tenant_id)
        set_user_context(session, actor_user_id)
        record_audit(
            session,
            tenant_id=tenant_id,
            action=action,
            actor_user_id=actor_user_id,
            resource_type=resource_type,
            resource_id=resource_id,
            decision="DENY",
            policy_version=policy_version,
            reason=reason,
            metadata=metadata,
            request_id=request_id,
            correlation_id=correlation_id,
            ip_address=ip_address,
            user_agent=user_agent,
            origin=origin,
            actor_display_name=actor_display_name,
            actor_email=actor_email,
            actor_status=actor_status,
            actor_department=actor_department,
            actor_roles=actor_roles,
            actor_groups=actor_groups,
            actor_membership_status=actor_membership_status,
            resource_title=resource_title,
            resource_classification=resource_classification,
            resource_version=resource_version,
            resource_chunk_ids=resource_chunk_ids,
        )
        session.commit()


def _snapshot_actor(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    user = session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is not None:
        result["actor_display_name"] = user.display_name
        result["actor_email"] = user.email
        result["actor_status"] = user.status
    membership = session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == user_id
        )
    ).scalar_one_or_none()
    if membership is not None:
        result["actor_department"] = membership.department
        result["actor_membership_status"] = membership.status
    now = datetime.now(tz=UTC)
    role_rows = session.execute(
        select(Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.tenant_id == tenant_id,
            UserRole.user_id == user_id,
            Role.tenant_id == tenant_id,
        )
        .where((UserRole.expires_at.is_(None)) | (UserRole.expires_at > now))
    ).all()
    result["actor_roles"] = sorted({row[0] for row in role_rows})
    group_rows = session.execute(
        select(Group.name)
        .join(GroupMembership, GroupMembership.group_id == Group.id)
        .where(
            GroupMembership.tenant_id == tenant_id,
            GroupMembership.user_id == user_id,
            Group.tenant_id == tenant_id,
        )
        .where((GroupMembership.expires_at.is_(None)) | (GroupMembership.expires_at > now))
    ).all()
    result["actor_groups"] = sorted({row[0] for row in group_rows})
    return result


def _snapshot_document(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    document = session.execute(
        select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if document is None:
        return result
    result["resource_title"] = document.title
    result["resource_classification"] = document.classification
    result["resource_version"] = document.current_version
    return result


def record_audit(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    action: str,
    actor_user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    decision: str = "NONE",
    policy_version: str | None = None,
    reason: str | None = None,
    metadata: dict[str, Any] | None = None,
    request_id: str | None = None,
    correlation_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    origin: str = "APPLICATION",
    actor_display_name: str | None = None,
    actor_email: str | None = None,
    actor_status: str | None = None,
    actor_department: str | None = None,
    actor_roles: list[str] | None = None,
    actor_groups: list[str] | None = None,
    actor_membership_status: str | None = None,
    resource_title: str | None = None,
    resource_classification: str | None = None,
    resource_version: int | None = None,
    resource_chunk_ids: list[str] | None = None,
) -> AuditEvent:
    # Auto-snapshot historical identity attributes when not explicitly supplied.
    if actor_user_id is not None and (
        actor_display_name is None
        and actor_email is None
        and actor_status is None
        and actor_department is None
        and actor_roles is None
        and actor_groups is None
        and actor_membership_status is None
    ):
        snap = _snapshot_actor(session, tenant_id=tenant_id, user_id=actor_user_id)
        actor_display_name = snap.get("actor_display_name")
        actor_email = snap.get("actor_email")
        actor_status = snap.get("actor_status")
        actor_department = snap.get("actor_department")
        actor_roles = snap.get("actor_roles")
        actor_groups = snap.get("actor_groups")
        actor_membership_status = snap.get("actor_membership_status")

    # Auto-snapshot document attributes for document resources.
    parsed_resource_id = None
    try:
        parsed_resource_id = uuid.UUID(str(resource_id)) if resource_id is not None else None
    except (ValueError, AttributeError):
        parsed_resource_id = None
    if resource_type == "document" and parsed_resource_id is not None and (
        resource_title is None and resource_classification is None and resource_version is None
    ):
        snap = _snapshot_document(session, tenant_id=tenant_id, document_id=parsed_resource_id)
        resource_title = snap.get("resource_title")
        resource_classification = snap.get("resource_classification")
        resource_version = snap.get("resource_version")

    event = AuditEvent(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        request_id=request_id or get_request_id(),
        correlation_id=correlation_id or get_correlation_id(),
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        decision=decision,
        policy_version=policy_version,
        reason=(reason or "")[:300] or None,
        origin=origin,
        ip_address=(ip_address or "")[:64] or None,
        user_agent=(user_agent or "")[:300] or None,
        actor_display_name=actor_display_name,
        actor_email=actor_email,
        actor_status=actor_status,
        actor_department=actor_department,
        actor_roles=actor_roles or [],
        actor_groups=actor_groups or [],
        actor_membership_status=actor_membership_status,
        resource_title=resource_title,
        resource_classification=resource_classification,
        resource_version=resource_version,
        resource_chunk_ids=resource_chunk_ids or [],
        metadata_json=_sanitize(metadata),
    )
    session.add(event)
    session.flush()
    logger.info(
        "audit_event",
        extra={
            "extra_fields": {
                "action": action,
                "tenant_id": str(tenant_id),
                "user_id": str(actor_user_id) if actor_user_id else None,
                "decision": decision,
                "resource_type": resource_type,
                "request_id": event.request_id,
            }
        },
    )
    return event
