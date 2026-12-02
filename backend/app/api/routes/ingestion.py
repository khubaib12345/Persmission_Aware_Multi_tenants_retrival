"""Ingestion job monitoring endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import RequestContext, require_tenant, requires
from app.core.errors import NotFound
from app.models.documents import IngestionJob
from app.schemas.api import IngestionJobResponse
from app.services.ingestion import get_ingestion_service

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.get("/jobs", response_model=dict)
def list_jobs(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    document_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("documents.update")),
) -> dict:
    assert context.subject is not None
    base = select(IngestionJob).where(IngestionJob.tenant_id == context.subject.tenant_id)
    if status_filter:
        base = base.where(IngestionJob.status == status_filter.upper())
    if document_id:
        base = base.where(IngestionJob.document_id == document_id)
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(
        base.order_by(IngestionJob.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [IngestionJobResponse.model_validate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/jobs/{job_id}", response_model=IngestionJobResponse)
def get_job(
    job_id: uuid.UUID,
    context: RequestContext = Depends(requires("documents.update")),
) -> IngestionJobResponse:
    assert context.subject is not None
    job = context.session.execute(
        select(IngestionJob).where(
            IngestionJob.id == job_id, IngestionJob.tenant_id == context.subject.tenant_id
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFound("Ingestion job not found.")
    return IngestionJobResponse.model_validate(job)


@router.post("/jobs/{job_id}/retry", response_model=IngestionJobResponse)
def retry_job(
    job_id: uuid.UUID,
    context: RequestContext = Depends(requires("documents.update")),
) -> IngestionJobResponse:
    assert context.subject is not None
    job = get_ingestion_service().retry_job(
        context.session, subject=context.subject, job_id=job_id
    )
    return IngestionJobResponse.model_validate(job)
