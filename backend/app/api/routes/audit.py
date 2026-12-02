"""Audit log and security summary endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, client_ip, require_tenant, requires
from app.core.errors import NotFound
from app.models.collaboration import AuditEvent, RetrievalEvent
from app.models.documents import Document
from app.models.identity import User
from app.schemas.api import AuditEventResponse, SecuritySummary
from app.services.metrics import snapshot as metrics_snapshot

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/events", response_model=dict)
def list_events(
    action: str | None = Query(default=None, max_length=80),
    request_id: str | None = Query(default=None, max_length=80),
    decision: str | None = Query(default=None, max_length=16),
    actor_user_id: uuid.UUID | None = Query(default=None),
    employee_search: str | None = Query(default=None, max_length=120),
    department: str | None = Query(default=None, max_length=120),
    role: str | None = Query(default=None, max_length=80),
    document_id: uuid.UUID | None = Query(default=None),
    document_title: str | None = Query(default=None, max_length=200),
    classification: str | None = Query(default=None, max_length=40),
    reason: str | None = Query(default=None, max_length=120),
    origin: str | None = Query(default=None, max_length=24),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("audit.read")),
) -> dict:
    assert context.subject is not None
    base = select(AuditEvent).where(AuditEvent.tenant_id == context.subject.tenant_id)
    if action:
        base = base.where(AuditEvent.action == action.upper())
    if request_id:
        base = base.where(AuditEvent.request_id == request_id)
    if decision:
        base = base.where(AuditEvent.decision == decision.upper())
    if actor_user_id:
        base = base.where(AuditEvent.actor_user_id == actor_user_id)
    if employee_search:
        pattern = f"%{employee_search.strip()}%"
        matching_users = select(User.id).where(
            User.display_name.ilike(pattern) | User.email.ilike(pattern)
        )
        base = base.where(AuditEvent.actor_user_id.in_(matching_users))
    if department:
        base = base.where(AuditEvent.actor_department == department)
    if role:
        base = base.where(AuditEvent.actor_roles.contains([role]))
    if document_id:
        base = base.where(AuditEvent.resource_id == str(document_id))
    if document_title:
        base = base.where(AuditEvent.resource_title.ilike(f"%{document_title.strip()}%"))
    if classification:
        base = base.where(AuditEvent.resource_classification == classification.upper())
    if reason:
        base = base.where(AuditEvent.reason.ilike(f"%{reason.strip()}%"))
    if origin:
        base = base.where(AuditEvent.origin == origin.upper())
    if since:
        base = base.where(AuditEvent.created_at >= since)
    if until:
        base = base.where(AuditEvent.created_at <= until)

    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(
        base.order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [AuditEventResponse.model_validate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/events/{event_id}", response_model=AuditEventResponse)
def get_event(
    event_id: uuid.UUID,
    context: RequestContext = Depends(requires("audit.read")),
) -> AuditEventResponse:
    assert context.subject is not None
    event = context.session.execute(
        select(AuditEvent).where(
            AuditEvent.id == event_id, AuditEvent.tenant_id == context.subject.tenant_id
        )
    ).scalar_one_or_none()
    if event is None:
        raise NotFound("Audit event not found.")
    return AuditEventResponse.model_validate(event)


@router.get("/events/{event_id}/actor")
def get_event_actor(
    event_id: uuid.UUID,
    context: RequestContext = Depends(requires("audit.read")),
) -> dict:
    assert context.subject is not None
    event = context.session.execute(
        select(AuditEvent).where(
            AuditEvent.id == event_id, AuditEvent.tenant_id == context.subject.tenant_id
        )
    ).scalar_one_or_none()
    if event is None:
        raise NotFound("Audit event not found.")

    historical = {
        "captured": bool(event.actor_display_name or event.actor_email or event.actor_roles or event.actor_groups),
        "display_name": event.actor_display_name,
        "email": event.actor_email,
        "status": event.actor_status,
        "department": event.actor_department,
        "roles": event.actor_roles or [],
        "groups": event.actor_groups or [],
        "membership_status": event.actor_membership_status,
    }

    current = None
    if event.actor_user_id is not None:
        user = context.session.execute(select(User).where(User.id == event.actor_user_id)).scalar_one_or_none()
        if user is not None:
            current = {
                "user_id": str(user.id),
                "display_name": user.display_name,
                "email": user.email,
                "status": user.status,
                "note": "Current profile; may differ from historical snapshot.",
            }
    return {
        "event_id": str(event.id),
        "actor_user_id": str(event.actor_user_id) if event.actor_user_id else None,
        "historical": historical,
        "current": current,
    }


@router.get("/events/{event_id}/resources")
def get_event_resources(
    event_id: uuid.UUID,
    context: RequestContext = Depends(requires("audit.read")),
) -> dict:
    assert context.subject is not None
    event = context.session.execute(
        select(AuditEvent).where(
            AuditEvent.id == event_id, AuditEvent.tenant_id == context.subject.tenant_id
        )
    ).scalar_one_or_none()
    if event is None:
        raise NotFound("Audit event not found.")

    resources: list[dict] = []
    # Direct document resource.
    if event.resource_type == "document" and event.resource_id:
        try:
            doc_id = uuid.UUID(event.resource_id)
        except ValueError:
            doc_id = None
        if doc_id is not None:
            document = context.session.execute(
                select(Document).where(Document.id == doc_id, Document.tenant_id == context.subject.tenant_id)
            ).scalar_one_or_none()
            if document is not None:
                resources.append(
                    {
                        "document_id": str(document.id),
                        "title": document.title,
                        "classification": document.classification,
                        "department": document.department,
                        "status": document.status,
                        "current_version": document.current_version,
                        "file_name": document.file_name,
                        "owner_user_id": str(document.owner_user_id) if document.owner_user_id else None,
                        "chunk_ids": event.resource_chunk_ids or [],
                    }
                )
            else:
                resources.append(
                    {
                        "document_id": str(doc_id),
                        "title": event.resource_title,
                        "classification": event.resource_classification,
                        "status": "UNAVAILABLE",
                        "chunk_ids": event.resource_chunk_ids or [],
                    }
                )

    # Metadata-linked document IDs.
    metadata = event.metadata_json or {}
    candidate_ids: list[str] = []
    for key in ("document_ids", "retrieved_document_ids", "associated_document_ids", "allowed_document_ids"):
        value = metadata.get(key)
        if isinstance(value, list):
            candidate_ids.extend(str(v) for v in value)
    # Retrieval event linkage.
    retrieval_event_id = metadata.get("retrieval_event_id")
    if isinstance(retrieval_event_id, str):
        try:
            from app.models.collaboration import RetrievalEvent

            revent = context.session.execute(
                select(RetrievalEvent).where(
                    RetrievalEvent.id == uuid.UUID(retrieval_event_id),
                    RetrievalEvent.tenant_id == context.subject.tenant_id,
                )
            ).scalar_one_or_none()
            if revent is not None:
                ids = (revent.permitted_document_ids or {}).get("ids", [])
                if isinstance(ids, list):
                    candidate_ids.extend(str(v) for v in ids)
        except ValueError:
            pass

    seen = {r.get("document_id") for r in resources}
    for raw in candidate_ids:
        try:
            doc_id = uuid.UUID(raw)
        except ValueError:
            continue
        if str(doc_id) in seen:
            continue
        document = context.session.execute(
            select(Document).where(Document.id == doc_id, Document.tenant_id == context.subject.tenant_id)
        ).scalar_one_or_none()
        if document is not None:
            resources.append(
                {
                    "document_id": str(document.id),
                    "title": document.title,
                    "classification": document.classification,
                    "department": document.department,
                    "status": document.status,
                    "current_version": document.current_version,
                    "file_name": document.file_name,
                    "owner_user_id": str(document.owner_user_id) if document.owner_user_id else None,
                }
            )
            seen.add(str(doc_id))

    return {
        "event_id": str(event.id),
        "resource_type": event.resource_type,
        "resource_id": event.resource_id,
        "resource_title": event.resource_title,
        "resource_classification": event.resource_classification,
        "chunk_ids": event.resource_chunk_ids or [],
        "resources": resources,
        "associated_source_count": len(resources),
    }


@router.get("/requests/{request_id}")
def get_request_lifecycle(
    request_id: str,
    context: RequestContext = Depends(requires("audit.read")),
) -> dict:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    events = context.session.execute(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == tenant_id, AuditEvent.request_id == request_id)
        .order_by(AuditEvent.created_at.asc())
    ).scalars().all()
    if not events:
        raise NotFound("No audit events found for this request.")
    retrieval_event = context.session.execute(
        select(RetrievalEvent).where(
            RetrievalEvent.tenant_id == tenant_id, RetrievalEvent.request_id == request_id
        )
    ).scalar_one_or_none()
    from app.models.collaboration import Message

    message = context.session.execute(
        select(Message).where(Message.tenant_id == tenant_id, Message.request_id == request_id, Message.role == "ASSISTANT")
    ).scalars().first()
    citations = []
    if message is not None:
        from app.models.collaboration import MessageCitation

        citation_rows = context.session.execute(
            select(MessageCitation).where(
                MessageCitation.tenant_id == tenant_id, MessageCitation.message_id == message.id
            )
        ).scalars().all()
        citations = [str(c.chunk_id) for c in citation_rows if c.chunk_id]
    return {
        "request_id": request_id,
        "tenant_id": str(tenant_id),
        "event_count": len(events),
        "stages": [
            {
                "action": e.action,
                "decision": e.decision,
                "created_at": e.created_at,
                "metadata": e.metadata_json,
            }
            for e in events
        ],
        "retrieval_event": (
            {
                "id": str(retrieval_event.id),
                "candidate_count": retrieval_event.candidate_count,
                "permitted_count": retrieval_event.permitted_count,
                "denied_count": retrieval_event.denied_count,
                "duration_ms": retrieval_event.duration_ms,
                "permitted_document_ids": retrieval_event.permitted_document_ids,
            }
            if retrieval_event is not None
            else None
        ),
        "assistant_message": (
            {
                "id": str(message.id),
                "status": message.status,
                "provider": message.provider,
                "model": message.model,
                "prompt_version": message.prompt_version,
                "latency_ms": message.latency_ms,
                "error_code": message.error_code,
            }
            if message is not None
            else None
        ),
        "citation_chunk_ids": citations,
    }


@router.get("/security-summary", response_model=SecuritySummary)
def security_summary(
    window_hours: int = Query(default=24, ge=1, le=720),
    context: RequestContext = Depends(requires("audit.read")),
) -> SecuritySummary:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    since = datetime.now(tz=UTC) - timedelta(hours=window_hours)

    def count(*criteria) -> int:
        return int(
            context.session.execute(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.tenant_id == tenant_id, AuditEvent.created_at >= since, *criteria)
            ).scalar_one()
        )

    total = count()
    denials = count(AuditEvent.decision == "DENY")
    # Count distinct requests, not lifecycle rows: one attempted cross-tenant
    # access must increment the signal once even if several audit rows share a
    # request ID. Only completed, committed DENY events have reason=cross_tenant.
    cross_tenant = int(
        context.session.execute(
            select(func.count(func.distinct(AuditEvent.request_id)))
            .select_from(AuditEvent)
            .where(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.created_at >= since,
                AuditEvent.decision == "DENY",
                AuditEvent.reason.in_(["cross_tenant", "tenant_membership_invalid"]),
            )
        ).scalar_one()
    )
    auth_failures = count(
        AuditEvent.action.in_(["LOGIN_FAILED", "AUTHENTICATION_FAILED", "TENANT_SWITCH_DENIED"])
    )
    permission_changes = count(
        AuditEvent.action.in_(
            ["ROLES_CHANGED", "DOCUMENT_POLICY_CHANGED", "GROUP_MEMBER_ADDED", "GROUP_MEMBER_REMOVED"]
        )
    )
    suspended = count(AuditEvent.action == "USER_SUSPENDED")

    top_denied = context.session.execute(
        select(AuditEvent.action, func.count())
        .where(
            AuditEvent.tenant_id == tenant_id,
            AuditEvent.created_at >= since,
            AuditEvent.decision == "DENY",
        )
        .group_by(AuditEvent.action)
        .order_by(func.count().desc())
        .limit(5)
    ).all()

    retrieval_row = context.session.execute(
        select(
            func.count(RetrievalEvent.id),
            func.avg(RetrievalEvent.duration_ms),
            func.sum(RetrievalEvent.denied_count),
        ).where(RetrievalEvent.tenant_id == tenant_id, RetrievalEvent.created_at >= since)
    ).one()

    return SecuritySummary(
        window_hours=window_hours,
        total_events=total,
        denials=denials,
        cross_tenant_attempts=cross_tenant,
        auth_failures=auth_failures,
        permission_changes=permission_changes,
        suspended_user_events=suspended,
        top_denied_actions=[{"action": row[0], "count": row[1]} for row in top_denied],
        retrieval={
            "requests": int(retrieval_row[0] or 0),
            "avg_duration_ms": round(float(retrieval_row[1] or 0), 2),
            "denied_candidates": int(retrieval_row[2] or 0),
        },
        metrics=metrics_snapshot(),
    )
