"""Evaluation datasets, runs and results."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import RequestContext, require_tenant, requires
from app.core.errors import NotFound, PermissionDenied, ValidationProblem
from app.db.session import admin_transaction
from app.models.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationResult,
    EvaluationRun,
)
from app.schemas.api import (
    EvaluationCaseCreate,
    EvaluationCaseResponse,
    EvaluationDatasetCreate,
    EvaluationDatasetResponse,
    EvaluationResultResponse,
    EvaluationRunCreate,
    EvaluationRunResponse,
)
from app.services.audit import record_audit
from app.services.evaluation import RetrievalEvaluator, SecuritySuiteRunner

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


def _dataset_visible(dataset: EvaluationDataset, tenant_id: uuid.UUID) -> bool:
    return dataset.tenant_id in (None, tenant_id)


@router.get("/datasets", response_model=list[EvaluationDatasetResponse])
def list_datasets(
    context: RequestContext = Depends(requires("evaluations.read")),
) -> list[EvaluationDatasetResponse]:
    assert context.subject is not None
    rows = context.session.execute(
        select(EvaluationDataset)
        .where(
            or_(
                EvaluationDataset.tenant_id.is_(None),
                EvaluationDataset.tenant_id == context.subject.tenant_id,
            )
        )
        .order_by(EvaluationDataset.created_at.desc())
    ).scalars().all()
    result = []
    for dataset in rows:
        count = context.session.execute(
            select(func.count())
            .select_from(EvaluationCase)
            .where(EvaluationCase.dataset_id == dataset.id)
        ).scalar_one()
        item = EvaluationDatasetResponse.model_validate(dataset)
        item.case_count = int(count)
        result.append(item)
    return result


@router.post("/datasets", response_model=EvaluationDatasetResponse, status_code=status.HTTP_201_CREATED)
def create_dataset(
    payload: EvaluationDatasetCreate,
    context: RequestContext = Depends(requires("evaluations.run")),
) -> EvaluationDatasetResponse:
    assert context.subject is not None
    if payload.kind == "GOLDEN" and "tenant.manage" not in context.subject.permissions:
        raise PermissionDenied("Only tenant administrators can create GOLDEN datasets.")
    dataset = EvaluationDataset(
        tenant_id=context.subject.tenant_id,
        name=payload.name,
        kind=payload.kind,
        description=payload.description,
        provenance={"created_by_user_id": str(context.user.id), "human_reviewed": False},
        created_by=context.user.id,
    )
    context.session.add(dataset)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=context.subject.tenant_id,
        action="EVALUATION_DATASET_CREATED",
        actor_user_id=context.user.id,
        resource_type="evaluation_dataset",
        resource_id=dataset.id,
        decision="ALLOW",
        metadata={"kind": payload.kind},
    )
    response = EvaluationDatasetResponse.model_validate(dataset)
    response.case_count = 0
    return response


@router.get("/datasets/{dataset_id}", response_model=dict)
def get_dataset(
    dataset_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("evaluations.read")),
) -> dict:
    assert context.subject is not None
    dataset = context.session.execute(
        select(EvaluationDataset).where(EvaluationDataset.id == dataset_id)
    ).scalar_one_or_none()
    if dataset is None or not _dataset_visible(dataset, context.subject.tenant_id):
        raise NotFound("Evaluation dataset not found.")
    base = select(EvaluationCase).where(EvaluationCase.dataset_id == dataset.id)
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    cases = context.session.execute(
        base.order_by(EvaluationCase.case_ref.asc()).limit(limit).offset(offset)
    ).scalars().all()
    response = EvaluationDatasetResponse.model_validate(dataset)
    response.case_count = int(total)
    return {
        "dataset": response,
        "items": [EvaluationCaseResponse.model_validate(case) for case in cases],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/datasets/{dataset_id}/cases", response_model=EvaluationCaseResponse, status_code=201)
def add_case(
    dataset_id: uuid.UUID,
    payload: EvaluationCaseCreate,
    context: RequestContext = Depends(requires("evaluations.run")),
) -> EvaluationCaseResponse:
    assert context.subject is not None
    dataset = context.session.execute(
        select(EvaluationDataset).where(EvaluationDataset.id == dataset_id)
    ).scalar_one_or_none()
    if dataset is None or dataset.tenant_id != context.subject.tenant_id:
        raise NotFound("Evaluation dataset not found.")
    if payload.validation_status == "APPROVED" and not payload.reference_answer:
        raise ValidationProblem("Approved cases require a reference answer.")
    case = EvaluationCase(
        dataset_id=dataset.id,
        case_ref=payload.case_ref,
        question=payload.question,
        reference_answer=payload.reference_answer,
        expected_document_ids=payload.expected_document_ids,
        expected_decision=payload.expected_decision,
        actor_external_ref=payload.actor_external_ref,
        tenant_slug=payload.tenant_slug,
        scenario=payload.scenario,
        validation_status=payload.validation_status,
        provenance={
            "added_by_user_id": str(context.user.id),
            "human_reviewed": payload.validation_status == "APPROVED",
        },
    )
    context.session.add(case)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=context.subject.tenant_id,
        action="EVALUATION_CASE_CREATED",
        actor_user_id=context.user.id,
        resource_type="evaluation_case",
        resource_id=case.id,
        decision="ALLOW",
        metadata={"dataset_id": str(dataset.id), "validation_status": payload.validation_status},
    )
    return EvaluationCaseResponse.model_validate(case)


@router.post("/runs", response_model=EvaluationRunResponse, status_code=status.HTTP_201_CREATED)
def create_run(
    payload: EvaluationRunCreate,
    context: RequestContext = Depends(requires("evaluations.run")),
) -> EvaluationRunResponse:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    dataset = context.session.execute(
        select(EvaluationDataset).where(EvaluationDataset.id == payload.dataset_id)
    ).scalar_one_or_none()
    if dataset is None or not _dataset_visible(dataset, tenant_id):
        raise NotFound("Evaluation dataset not found.")

    run_type = payload.run_type or ("SECURITY" if dataset.kind == "SECURITY" else "RETRIEVAL")
    # Evaluation runs read across the tenant's whole corpus under the schema-owner
    # connection; the caller's permission was verified above.
    with admin_transaction() as admin:
        dataset_admin = admin.execute(
            select(EvaluationDataset).where(EvaluationDataset.id == dataset.id)
        ).scalar_one()
        if run_type == "SECURITY":
            run = SecuritySuiteRunner().run(
                admin,
                tenant_id=tenant_id,
                dataset=dataset_admin,
                actor_user_id=context.user.id,
                limit=payload.limit,
            )
        else:
            run = RetrievalEvaluator().run(
                admin,
                tenant_id=tenant_id,
                dataset=dataset_admin,
                actor_user_id=context.user.id,
                top_k=payload.top_k,
                limit=payload.limit,
            )
        record_audit(
            admin,
            tenant_id=tenant_id,
            action="EVALUATION_RUN_COMPLETED",
            actor_user_id=context.user.id,
            resource_type="evaluation_run",
            resource_id=run.id,
            decision="ALLOW",
            metadata={
                "run_type": run_type,
                "gate_status": run.gate_status,
                "dataset_id": str(dataset.id),
            },
        )
        response = EvaluationRunResponse.model_validate(run)
    return response


@router.get("/runs", response_model=dict)
def list_runs(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("evaluations.read")),
) -> dict:
    assert context.subject is not None
    base = select(EvaluationRun).where(EvaluationRun.tenant_id == context.subject.tenant_id)
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(
        base.order_by(EvaluationRun.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    # Attribute each run to the identity that executed it, so seeded history and
    # the developer's own experiments are never presented as the same thing.
    from app.models.identity import User

    items = []
    for row in rows:
        item = EvaluationRunResponse.model_validate(row).model_dump(mode="json")
        executor = None
        if row.created_by is not None:
            executor = context.session.execute(
                select(User.email).where(User.id == row.created_by)
            ).scalar_one_or_none()
        item["executed_by_email"] = executor
        item["evidence_kind"] = "EXECUTED" if row.created_by else "UNATTRIBUTED"
        items.append(item)
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/runs/{run_id}", response_model=EvaluationRunResponse)
def get_run(
    run_id: uuid.UUID,
    context: RequestContext = Depends(requires("evaluations.read")),
) -> EvaluationRunResponse:
    assert context.subject is not None
    run = context.session.execute(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id, EvaluationRun.tenant_id == context.subject.tenant_id
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFound("Evaluation run not found.")
    return EvaluationRunResponse.model_validate(run)


@router.get("/runs/{run_id}/results", response_model=dict)
def get_results(
    run_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("evaluations.read")),
) -> dict:
    assert context.subject is not None
    run = context.session.execute(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id, EvaluationRun.tenant_id == context.subject.tenant_id
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFound("Evaluation run not found.")
    base = select(EvaluationResult).where(EvaluationResult.run_id == run.id)
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(
        base.order_by(EvaluationResult.case_ref.asc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [EvaluationResultResponse.model_validate(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
