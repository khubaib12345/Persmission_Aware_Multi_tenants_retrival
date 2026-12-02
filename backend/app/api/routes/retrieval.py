"""Retrieval search and administrative retrieval inspection."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import RequestContext, require_tenant, requires
from app.core.context import get_request_id
from app.core.errors import NotFound
from app.models.collaboration import RetrievalEvent
from app.schemas.api import (
    RetrievalEventResponse,
    RetrievalRequest,
    RetrievalResponse,
    RetrievalResultItem,
)
from app.services.retrieval import get_retrieval_service

router = APIRouter(prefix="/retrieval", tags=["retrieval"])


@router.post("/search", response_model=RetrievalResponse)
def search(
    payload: RetrievalRequest,
    context: RequestContext = Depends(requires("documents.read")),
) -> RetrievalResponse:
    assert context.subject is not None
    outcome = get_retrieval_service().search(
        context.session,
        subject=context.subject,
        query=payload.query,
        top_k=payload.top_k,
        similarity_threshold=payload.similarity_threshold,
        request_id=get_request_id(),
    )
    return RetrievalResponse(
        event_id=outcome.retrieval_event_id,
        results=[
            RetrievalResultItem(
                chunk_id=chunk.chunk_id,
                document_id=chunk.document_id,
                document_title=chunk.document_title,
                section_title=chunk.section_title,
                classification=chunk.classification,
                similarity=round(chunk.similarity, 4),
                content=chunk.content,
            )
            for chunk in outcome.chunks
        ],
        candidate_count=outcome.candidate_count,
        permitted_count=outcome.permitted_count,
        denied_count=outcome.denied_count,
        duration_ms=outcome.duration_ms,
        embedding_model=outcome.embedding_model,
        policy_version=outcome.policy_version,
    )


@router.get("/events", response_model=dict)
def list_events(
    user_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("retrieval.inspect")),
) -> dict:
    assert context.subject is not None
    base = select(RetrievalEvent).where(RetrievalEvent.tenant_id == context.subject.tenant_id)
    if user_id:
        base = base.where(RetrievalEvent.user_id == user_id)
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(
        base.order_by(RetrievalEvent.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [RetrievalEventResponse.model_validate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/events/{event_id}", response_model=RetrievalEventResponse)
def get_event(
    event_id: uuid.UUID,
    context: RequestContext = Depends(requires("retrieval.inspect")),
) -> RetrievalEventResponse:
    assert context.subject is not None
    event = context.session.execute(
        select(RetrievalEvent).where(
            RetrievalEvent.id == event_id, RetrievalEvent.tenant_id == context.subject.tenant_id
        )
    ).scalar_one_or_none()
    if event is None:
        raise NotFound("Retrieval event not found.")
    return RetrievalEventResponse.model_validate(event)
