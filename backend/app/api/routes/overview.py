"""Tenant overview metrics aggregated server-side (no client-side fabrication)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, require_tenant
from app.models.collaboration import AuditEvent, Conversation, Message, RetrievalEvent
from app.models.documents import Document, DocumentChunk, IngestionJob
from app.models.identity import TenantMembership, User
from app.services.policy import sql_authorization_predicate

router = APIRouter(prefix="/overview", tags=["overview"])


@router.get("", response_model=dict)
def overview(context: RequestContext = Depends(require_tenant)) -> dict:
    assert context.subject is not None
    session: Session = context.session
    tenant_id = context.subject.tenant_id

    authz_sql, authz_params = sql_authorization_predicate(context.subject)
    from sqlalchemy import text

    accessible_documents = session.execute(
        text(
            f"""
            SELECT count(*) FROM documents d
            JOIN document_access_policies p ON p.document_id = d.id AND p.tenant_id = d.tenant_id
            WHERE d.tenant_id = :tenant_id AND d.deleted_at IS NULL AND ({authz_sql})
            """
        ),
        {"tenant_id": tenant_id, **authz_params},
    ).scalar_one()

    total_documents = session.execute(
        select(func.count()).select_from(Document).where(
            Document.tenant_id == tenant_id, Document.deleted_at.is_(None)
        )
    ).scalar_one()
    indexed_documents = session.execute(
        select(func.count()).select_from(Document).where(
            Document.tenant_id == tenant_id,
            Document.deleted_at.is_(None),
            Document.index_status == "INDEXED",
        )
    ).scalar_one()
    failed_ingestions = session.execute(
        select(func.count()).select_from(Document).where(
            Document.tenant_id == tenant_id, Document.index_status == "FAILED"
        )
    ).scalar_one()
    chunks = session.execute(
        select(func.count()).select_from(DocumentChunk).where(DocumentChunk.tenant_id == tenant_id)
    ).scalar_one()
    members = session.execute(
        select(func.count()).select_from(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id, TenantMembership.status == "ACTIVE"
        )
    ).scalar_one()
    suspended = session.execute(
        select(func.count())
        .select_from(User)
        .join(TenantMembership, TenantMembership.user_id == User.id)
        .where(TenantMembership.tenant_id == tenant_id, User.status == "SUSPENDED")
    ).scalar_one()
    conversations = session.execute(
        select(func.count()).select_from(Conversation).where(
            Conversation.tenant_id == tenant_id, Conversation.deleted_at.is_(None)
        )
    ).scalar_one()
    messages = session.execute(
        select(func.count()).select_from(Message).where(
            Message.tenant_id == tenant_id, Message.role == "ASSISTANT"
        )
    ).scalar_one()
    since = datetime.now(tz=UTC) - timedelta(hours=24)
    retrievals = session.execute(
        select(func.count(), func.avg(RetrievalEvent.duration_ms), func.sum(RetrievalEvent.denied_count)).where(
            RetrievalEvent.tenant_id == tenant_id, RetrievalEvent.created_at >= since
        )
    ).one()
    recent_jobs = session.execute(
        select(IngestionJob.status, func.count())
        .where(IngestionJob.tenant_id == tenant_id)
        .group_by(IngestionJob.status)
    ).all()

    security_events = None
    denied_events = None
    seeded_events = None
    live_events = None
    if "audit.read" in context.subject.permissions:
        security_events = session.execute(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.tenant_id == tenant_id, AuditEvent.created_at >= since
            )
        ).scalar_one()
        denied_events = session.execute(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.created_at >= since,
                AuditEvent.decision == "DENY",
            )
        ).scalar_one()
        # Seeded demonstration rows and real runtime events are counted
        # separately so the dashboard never presents them as one number.
        seeded_events = session.execute(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.created_at >= since,
                AuditEvent.origin == "SEEDED",
            )
        ).scalar_one()
        live_events = session.execute(
            select(func.count()).select_from(AuditEvent).where(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.created_at >= since,
                AuditEvent.origin == "APPLICATION",
            )
        ).scalar_one()

    return {
        "tenant_id": str(tenant_id),
        "documents": {
            "total": int(total_documents),
            "accessible": int(accessible_documents),
            "indexed": int(indexed_documents),
            "failed": int(failed_ingestions),
            "chunks": int(chunks),
        },
        "users": {"members": int(members), "suspended": int(suspended)},
        "chat": {"conversations": int(conversations), "assistant_messages": int(messages)},
        "retrieval_24h": {
            "requests": int(retrievals[0] or 0),
            "avg_duration_ms": round(float(retrievals[1] or 0), 1),
            "denied_candidates": int(retrievals[2] or 0),
        },
        "ingestion": {row[0]: int(row[1]) for row in recent_jobs},
        "security_24h": {
            "events": security_events,
            "denied": denied_events,
            "seeded_events": seeded_events,
            "live_events": live_events,
        },
        "generated_at": datetime.now(tz=UTC).isoformat(),
    }
