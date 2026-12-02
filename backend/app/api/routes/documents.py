"""Document management, access policies, chunks and safe downloads."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import Response as FileResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, client_ip, require_tenant, requires
from app.core.errors import NotFound, PermissionDenied, ValidationProblem
from app.core.logging import get_logger
from app.models.documents import (
    Document,
    DocumentAccessPolicy,
    DocumentChunk,
    DocumentStorageObject,
    DocumentVersion,
    IngestionJob,
)
from app.models.identity import PermissionChange, Role, TenantMembership, User
from app.schemas.api import (
    AccessPolicyPayload,
    AccessPolicyResponse,
    AuthorizationCheckRequest,
    AuthorizationCheckResponse,
    ChunkResponse,
    DocumentDetail,
    DocumentSummary,
    DocumentUpdate,
    IngestionJobResponse,
    VersionResponse,
)
from app.services.audit import record_audit, record_denial_committed
from app.services.ingestion import UploadPayload, get_ingestion_service
from app.services.policy import (
    AccessSubject,
    evaluate_document,
    load_subject,
    require_permission,
    sql_authorization_predicate,
)
from app.services.storage import get_storage

router = APIRouter(tags=["documents"])
logger = get_logger(__name__)

SORT_COLUMNS = {
    "created_at": "d.created_at",
    "title": "d.title",
    "classification": "d.classification",
    "updated_at": "d.updated_at",
}


def _authz_predicate(subject: AccessSubject) -> tuple[str, dict[str, Any]]:
    return sql_authorization_predicate(subject)


def _document_or_404(session: Session, tenant_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    document = session.execute(
        select(Document).where(
            Document.id == document_id,
            Document.tenant_id == tenant_id,
            Document.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if document is None:
        raise NotFound("Document not found.")
    return document


def _policy(session: Session, document_id: uuid.UUID) -> DocumentAccessPolicy | None:
    return session.execute(
        select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == document_id)
    ).scalar_one_or_none()


def _document_owner_tenant(session: Session, document_id: uuid.UUID) -> uuid.UUID | None:
    """Return only the owning tenant for a document ID, bypassing RLS safely.

    The restricted runtime role cannot see foreign documents, so an ordinary
    lookup cannot distinguish a foreign ID from a nonexistent one. The database
    helper returns a tenant identifier only; it never exposes a title, content,
    classification, or any other metadata to the application or the caller.
    """
    try:
        return session.execute(
            text("SELECT app_document_tenant_id(:document_id)"),
            {"document_id": document_id},
        ).scalar_one_or_none()
    except SQLAlchemyError:
        logger.exception(
            "cross_tenant_lookup_failed",
            extra={"extra_fields": {"document_id": str(document_id)}},
        )
        return None


def _require_document_access(
    context: RequestContext, document_id: uuid.UUID, *, need: str = "read"
) -> tuple[Document, DocumentAccessPolicy]:
    assert context.subject is not None
    # Detect cross-tenant access attempts without disclosing foreign data.
    owner_tenant_id = _document_owner_tenant(context.session, document_id)
    if owner_tenant_id is not None and owner_tenant_id != context.subject.tenant_id:
        # A deterministic fingerprint lets the requesting tenant correlate repeat
        # attempts without storing or displaying the foreign document identifier.
        fingerprint = hashlib.sha256(f"document:{document_id}".encode("utf-8")).hexdigest()[:32]
        record_denial_committed(
            tenant_id=context.subject.tenant_id,
            action="DOCUMENT_ACCESS_DENIED",
            actor_user_id=context.user.id,
            resource_type="document",
            resource_id=f"redacted:{fingerprint}",
            policy_version=context.subject.policy_version,
            reason="cross_tenant",
            metadata={
                "operation": need,
                "cross_tenant": True,
                "resource_fingerprint": fingerprint,
                "resource_reference": "redacted:foreign-document",
            },
            ip_address=client_ip(context.request),
        )
        raise NotFound("Document not found.")
    document = _document_or_404(context.session, context.subject.tenant_id, document_id)
    policy = _policy(context.session, document.id)
    decision = evaluate_document(context.subject, document, policy)
    if not decision.allowed:
        # Separate committed transaction: the NotFound below rolls the request
        # transaction back, which previously discarded this evidence.
        record_denial_committed(
            tenant_id=context.subject.tenant_id,
            action="DOCUMENT_ACCESS_DENIED",
            actor_user_id=context.user.id,
            resource_type="document",
            resource_id=document.id,
            policy_version=decision.policy_version,
            reason=decision.reason,
            metadata={"operation": need},
            ip_address=client_ip(context.request),
        )
        # Do not confirm existence of a document outside the caller's authority.
        raise NotFound("Document not found.")
    record_audit(
        context.session,
        tenant_id=context.subject.tenant_id,
        action="DOCUMENT_ACCESSED",
        actor_user_id=context.user.id,
        resource_type="document",
        resource_id=document.id,
        decision="ALLOW",
        policy_version=decision.policy_version,
        reason=decision.reason,
        metadata={"operation": need},
        ip_address=client_ip(context.request),
    )
    return document, policy


# ---------------------------------------------------------------------------
# Upload & listing
# ---------------------------------------------------------------------------
@router.post("/documents/upload", response_model=DocumentDetail, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    department: str = Form(...),
    classification: str = Form(...),
    document_type: str = Form(default="POLICY"),
    allowed_roles: list[str] = Form(default=[]),
    allowed_groups: list[str] = Form(default=[]),
    allowed_departments: list[str] = Form(default=[]),
    requires_explicit_grant: bool = Form(default=False),
    expires_at: str | None = Form(default=None),
    authorize_user_ids: list[str] = Form(default=[]),
    context: RequestContext = Depends(requires("documents.upload")),
) -> DocumentDetail:
    assert context.subject is not None
    data = await file.read()
    if not data:
        raise ValidationProblem("The uploaded file is empty.")
    parsed_expiry: datetime | None = None
    if expires_at:
        try:
            parsed_expiry = datetime.fromisoformat(expires_at)
            if parsed_expiry.tzinfo is None:
                parsed_expiry = parsed_expiry.replace(tzinfo=UTC)
        except ValueError as exc:
            raise ValidationProblem("expires_at must be an ISO-8601 timestamp.") from exc

    allowed_user_ids: list[uuid.UUID] = []
    for raw in authorize_user_ids:
        try:
            allowed_user_ids.append(uuid.UUID(raw))
        except ValueError as exc:
            raise ValidationProblem(f"Invalid user id in access policy: {raw}") from exc

    document, job = get_ingestion_service().upload_and_ingest(
        context.session,
        subject=context.subject,
        payload=UploadPayload(filename=file.filename or "document", data=data, content_type=file.content_type),
        title=title,
        department=department,
        classification=classification,
        document_type=document_type,
        allowed_roles=allowed_roles,
        allowed_groups=allowed_groups,
        allowed_departments=allowed_departments,
        allowed_user_ids=allowed_user_ids,
        requires_explicit_grant=requires_explicit_grant,
        expires_at=parsed_expiry,
        ip_address=client_ip(context.request),
    )
    policy = _policy(context.session, document.id)
    return _detail(context, document, policy, job)


@router.get("/documents", response_model=dict)
def list_documents(
    search: str | None = Query(default=None, max_length=200),
    classification: str | None = Query(default=None, max_length=40),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    index_status: str | None = Query(default=None, max_length=32),
    department: str | None = Query(default=None, max_length=120),
    sort: str = Query(default="created_at", max_length=32),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    include_all: bool = Query(default=False),
    context: RequestContext = Depends(requires("documents.read")),
) -> dict:
    assert context.subject is not None
    subject = context.subject
    authz_sql, authz_params = _authz_predicate(subject)
    column_sql = SORT_COLUMNS.get(sort, "d.created_at")
    direction = "DESC" if order == "desc" else "ASC"

    where_clauses = [
        "d.tenant_id = :tenant_id",
        "d.deleted_at IS NULL",
    ]
    params: dict[str, Any] = {"tenant_id": subject.tenant_id, **authz_params, "limit": limit, "offset": offset}
    if search:
        where_clauses.append("(d.title ILIKE :search OR d.file_name ILIKE :search)")
        params["search"] = f"%{search.strip()}%"
    if classification:
        where_clauses.append("d.classification = :classification")
        params["classification"] = classification.upper()
    if status_filter:
        where_clauses.append("d.status = :status")
        params["status"] = status_filter.upper()
    if index_status:
        where_clauses.append("d.index_status = :index_status")
        params["index_status"] = index_status.upper()
    if department:
        where_clauses.append("d.department = :department")
        params["department"] = department

    # ``include_all`` is only honoured for administrators who manage access.
    include_all = include_all and "documents.manage_access" in subject.permissions
    if not include_all:
        where_clauses.append(f"({authz_sql})")

    where_sql = " AND ".join(where_clauses)
    try:
        total = context.session.execute(
            text(
                f"""
                SELECT count(*) FROM documents d
                JOIN document_access_policies p ON p.document_id = d.id AND p.tenant_id = d.tenant_id
                WHERE {where_sql}
                """
            ),
            params,
        ).scalar_one()
        rows = context.session.execute(
            text(
                f"""
                SELECT d.id, d.title, d.document_type, d.department, d.classification, d.status,
                       d.index_status, d.file_name, d.mime_type, d.size_bytes, d.chunk_count,
                       d.current_version, d.owner_user_id, d.external_ref, d.created_at, d.updated_at
                FROM documents d
                JOIN document_access_policies p ON p.document_id = d.id AND p.tenant_id = d.tenant_id
                WHERE {where_sql}
                ORDER BY {column_sql} {direction}
                LIMIT :limit OFFSET :offset
                """
            ),
            params,
        ).mappings().all()
    except Exception as exc:
        raise ValidationProblem(f"Invalid document list query: {type(exc).__name__}") from exc

    items = []
    for row in rows:
        item = DocumentSummary(
            id=row["id"],
            title=row["title"],
            document_type=row["document_type"],
            department=row["department"],
            classification=row["classification"],
            status=row["status"],
            index_status=row["index_status"],
            file_name=row["file_name"],
            mime_type=row["mime_type"],
            size_bytes=row["size_bytes"],
            chunk_count=row["chunk_count"],
            current_version=row["current_version"],
            owner_user_id=row["owner_user_id"],
            external_ref=row["external_ref"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            can_read=True,
        )
        items.append(item)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(
    document_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> DocumentDetail:
    document, policy = _require_document_access(context, document_id)
    job = context.session.execute(
        select(IngestionJob)
        .where(IngestionJob.document_id == document.id, IngestionJob.tenant_id == document.tenant_id)
        .order_by(IngestionJob.created_at.desc())
    ).scalars().first()
    return _detail(context, document, policy, job)


@router.get("/documents/{document_id}/content")
def download_document(
    document_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> FileResponse:
    """Authorized download used by citation links. Access is re-checked here."""
    document, _policy_obj = _require_document_access(context, document_id, need="download")
    storage_object = context.session.execute(
        select(DocumentStorageObject)
        .where(
            DocumentStorageObject.document_id == document.id,
            DocumentStorageObject.version == document.current_version,
        )
        .order_by(DocumentStorageObject.created_at.desc())
    ).scalars().first()
    if storage_object is None:
        raise NotFound("Stored file not found.")
    try:
        data = get_storage().get(storage_object.object_key)
    except FileNotFoundError as exc:
        raise NotFound("Stored file not found in object storage.") from exc
    record_audit(
        context.session,
        tenant_id=document.tenant_id,
        action="DOCUMENT_DOWNLOADED",
        actor_user_id=context.user.id,
        resource_type="document",
        resource_id=document.id,
        decision="ALLOW",
        ip_address=client_ip(context.request),
    )
    filename = document.file_name.replace('"', "")
    return FileResponse(
        content=data,
        media_type=document.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.patch("/documents/{document_id}", response_model=DocumentDetail)
def update_document(
    document_id: uuid.UUID,
    payload: DocumentUpdate,
    context: RequestContext = Depends(requires("documents.update")),
) -> DocumentDetail:
    assert context.subject is not None
    document, policy = _require_document_access(context, document_id)
    changes = payload.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(document, key, value)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=document.tenant_id,
        action="DOCUMENT_UPDATED",
        actor_user_id=context.user.id,
        resource_type="document",
        resource_id=document.id,
        decision="ALLOW",
        metadata={"fields": sorted(changes.keys())},
    )
    return _detail(context, document, policy, None)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_document(
    document_id: uuid.UUID,
    context: RequestContext = Depends(requires("documents.delete")),
):
    assert context.subject is not None
    document, policy = _require_document_access(context, document_id)
    document.deleted_at = datetime.now(tz=UTC)
    document.status = "ARCHIVED"
    context.session.flush()
    from app.services.retrieval import cache as retrieval_cache

    retrieval_cache.clear()
    record_audit(
        context.session,
        tenant_id=document.tenant_id,
        action="DOCUMENT_ARCHIVED",
        actor_user_id=context.user.id,
        resource_type="document",
        resource_id=document.id,
        decision="ALLOW",
        policy_version=policy.policy_version,
    )
    return None


# ---------------------------------------------------------------------------
# Chunks / versions / reindex
# ---------------------------------------------------------------------------
@router.get("/documents/{document_id}/chunks", response_model=dict)
def list_chunks(
    document_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(require_tenant),
) -> dict:
    document, _policy_obj = _require_document_access(context, document_id)
    assert context.subject is not None
    base = select(DocumentChunk).where(
        DocumentChunk.document_id == document.id,
        DocumentChunk.tenant_id == context.subject.tenant_id,
    )
    total = context.session.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = context.session.execute(
        base.order_by(DocumentChunk.chunk_index.asc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [
            ChunkResponse(
                id=row.id,
                chunk_index=row.chunk_index,
                section_title=row.section_title,
                token_count=row.token_count,
                classification=row.classification,
                content=row.content,
                has_embedding=row.embedding is not None,
                embedding_model=row.embedding_model,
            )
            for row in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/documents/{document_id}/versions", response_model=list[VersionResponse])
def list_versions(
    document_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> list[VersionResponse]:
    document, _policy_obj = _require_document_access(context, document_id)
    rows = context.session.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document.id)
        .order_by(DocumentVersion.version.desc())
    ).scalars().all()
    return [VersionResponse.model_validate(row) for row in rows]


@router.post("/documents/{document_id}/reindex", response_model=IngestionJobResponse)
def reindex_document(
    document_id: uuid.UUID,
    context: RequestContext = Depends(requires("documents.update")),
) -> IngestionJobResponse:
    _require_document_access(context, document_id)
    assert context.subject is not None
    job = get_ingestion_service().reindex(
        context.session, subject=context.subject, document_id=document_id
    )
    return IngestionJobResponse.model_validate(job)


# ---------------------------------------------------------------------------
# Access policies & authorization simulation
# ---------------------------------------------------------------------------
@router.get("/documents/{document_id}/access-policy", response_model=AccessPolicyResponse)
def get_access_policy(
    document_id: uuid.UUID,
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> AccessPolicyResponse:
    assert context.subject is not None
    document = _document_or_404(context.session, context.subject.tenant_id, document_id)
    policy = _policy(context.session, document.id)
    if policy is None:
        raise NotFound("Access policy not found.")
    return _policy_response(policy)


@router.put("/documents/{document_id}/access-policy", response_model=AccessPolicyResponse)
def put_access_policy(
    document_id: uuid.UUID,
    payload: AccessPolicyPayload,
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> AccessPolicyResponse:
    assert context.subject is not None
    document = _document_or_404(context.session, context.subject.tenant_id, document_id)
    policy = _policy(context.session, document.id)
    if policy is None:
        raise NotFound("Access policy not found.")
    if policy.classification != payload.classification:
        raise ValidationProblem("Classification cannot be changed through the access-policy endpoint.")

    valid_roles = {
        row[0]
        for row in context.session.execute(
            select(Role.name).where(Role.tenant_id == document.tenant_id)
        ).all()
    }
    unknown = set(payload.allowed_roles) - valid_roles
    if unknown:
        raise ValidationProblem(f"Unknown roles: {', '.join(sorted(unknown))}")
    if payload.requires_explicit_grant and not (payload.allowed_user_ids or payload.allowed_groups):
        raise ValidationProblem("Explicit-grant policies require at least one user or group.")

    before = {
        "allowed_roles": policy.allowed_roles,
        "allowed_groups": policy.allowed_groups,
        "allowed_departments": policy.allowed_departments,
        "allowed_user_ids": [str(item) for item in policy.allowed_user_ids],
        "denied_user_ids": [str(item) for item in policy.denied_user_ids],
        "denied_roles": policy.denied_roles,
        "requires_explicit_grant": policy.requires_explicit_grant,
        "policy_version": policy.policy_version,
    }
    policy.allowed_roles = sorted(set(payload.allowed_roles))
    policy.allowed_groups = sorted(set(payload.allowed_groups))
    policy.allowed_departments = sorted(set(payload.allowed_departments))
    policy.allowed_user_ids = sorted(set(payload.allowed_user_ids))
    policy.denied_user_ids = sorted(set(payload.denied_user_ids))
    policy.denied_roles = sorted(set(payload.denied_roles))
    policy.requires_explicit_grant = payload.requires_explicit_grant
    policy.expires_at = payload.expires_at
    policy.version += 1
    policy.policy_version = f"policy-doc-{document.id.hex[:8]}-v{policy.version}"
    policy.updated_by = context.user.id
    document.updated_at = datetime.now(tz=UTC)
    context.session.flush()

    from app.services.retrieval import cache as retrieval_cache

    retrieval_cache.clear()
    record_audit(
        context.session,
        tenant_id=document.tenant_id,
        action="DOCUMENT_POLICY_CHANGED",
        actor_user_id=context.user.id,
        resource_type="document",
        resource_id=document.id,
        decision="ALLOW",
        policy_version=policy.policy_version,
        metadata={"policy_version": policy.policy_version},
    )
    context.session.add(
        PermissionChange(
            tenant_id=document.tenant_id,
            actor_user_id=context.user.id,
            target_user_id=None,
            change_type="DOCUMENT_POLICY_CHANGED",
            resource_type="document",
            resource_id=str(document.id),
            before_state=before,
            after_state={
                "allowed_roles": policy.allowed_roles,
                "allowed_groups": policy.allowed_groups,
                "allowed_departments": policy.allowed_departments,
                "allowed_user_ids": [str(item) for item in policy.allowed_user_ids],
                "denied_user_ids": [str(item) for item in policy.denied_user_ids],
                "denied_roles": policy.denied_roles,
                "requires_explicit_grant": policy.requires_explicit_grant,
                "policy_version": policy.policy_version,
            },
            reason="Document access policy updated",
        )
    )
    return _policy_response(policy)


@router.get("/documents/{document_id}/access-history", response_model=dict)
def access_history(
    document_id: uuid.UUID,
    limit: int = Query(default=25, ge=1, le=100),
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> dict:
    assert context.subject is not None
    document = _document_or_404(context.session, context.subject.tenant_id, document_id)
    rows = context.session.execute(
        select(PermissionChange)
        .where(
            PermissionChange.tenant_id == document.tenant_id,
            PermissionChange.resource_id == str(document.id),
        )
        .order_by(PermissionChange.created_at.desc())
        .limit(limit)
    ).scalars().all()
    return {
        "document_id": str(document.id),
        "items": [
            {
                "id": str(row.id),
                "change_type": row.change_type,
                "actor_user_id": str(row.actor_user_id) if row.actor_user_id else None,
                "before_state": row.before_state,
                "after_state": row.after_state,
                "reason": row.reason,
                "created_at": row.created_at,
            }
            for row in rows
        ],
    }


@router.post("/authorization/check", response_model=AuthorizationCheckResponse)
def authorization_check(
    payload: AuthorizationCheckRequest,
    context: RequestContext = Depends(requires("documents.manage_access")),
) -> AuthorizationCheckResponse:
    """Permission simulator: runs the real policy engine, never frontend logic."""
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    membership = context.session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.user_id == payload.user_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFound("Target user is not a member of this organization.")
    target_user = context.session.execute(
        select(User).where(User.id == payload.user_id)
    ).scalar_one_or_none()
    if target_user is None:
        raise NotFound("Target user not found.")
    document = _document_or_404(context.session, tenant_id, payload.document_id)
    try:
        target_subject = load_subject(context.session, user_id=payload.user_id, tenant_id=tenant_id)
    except PermissionDenied as exc:
        raise NotFound("Target user is not active in this organization.") from exc
    decision = evaluate_document(target_subject, document, _policy(context.session, document.id))
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="AUTHORIZATION_SIMULATED",
        actor_user_id=context.user.id,
        resource_type="document",
        resource_id=document.id,
        decision="ALLOW" if decision.allowed else "DENY",
        policy_version=decision.policy_version,
        reason=decision.reason,
        metadata={"target_user_id": str(payload.user_id), "context": payload.context},
    )
    return AuthorizationCheckResponse(
        allowed=decision.allowed,
        reason=decision.reason,
        policy_version=decision.policy_version,
        document_id=document.id,
        user_id=payload.user_id,
        effective_roles=target_subject.roles,
        effective_groups=target_subject.groups,
        department=target_subject.department,
    )


# ---------------------------------------------------------------------------
def _policy_response(policy: DocumentAccessPolicy) -> AccessPolicyResponse:
    return AccessPolicyResponse(
        document_id=policy.document_id,
        version=policy.version,
        policy_version=policy.policy_version,
        classification=policy.classification,
        allowed_roles=policy.allowed_roles,
        allowed_groups=policy.allowed_groups,
        allowed_departments=policy.allowed_departments,
        allowed_user_ids=policy.allowed_user_ids,
        denied_user_ids=policy.denied_user_ids,
        denied_roles=policy.denied_roles,
        requires_explicit_grant=policy.requires_explicit_grant,
        expires_at=policy.expires_at,
        updated_at=policy.updated_at,
    )


def _detail(
    context: RequestContext,
    document: Document,
    policy: DocumentAccessPolicy | None,
    job: IngestionJob | None,
) -> DocumentDetail:
    assert context.subject is not None
    decision = evaluate_document(context.subject, document, policy)
    return DocumentDetail(
        id=document.id,
        title=document.title,
        document_type=document.document_type,
        department=document.department,
        classification=document.classification,
        status=document.status,
        index_status=document.index_status,
        file_name=document.file_name,
        mime_type=document.mime_type,
        size_bytes=document.size_bytes,
        chunk_count=document.chunk_count,
        current_version=document.current_version,
        owner_user_id=document.owner_user_id,
        external_ref=document.external_ref,
        created_at=document.created_at,
        updated_at=document.updated_at,
        checksum_sha256=document.checksum_sha256,
        metadata_json=document.metadata_json,
        can_read=decision.allowed,
        access_policy=(
            {
                "policy_version": policy.policy_version,
                "classification": policy.classification,
                "allowed_roles": policy.allowed_roles,
                "allowed_groups": policy.allowed_groups,
                "allowed_departments": policy.allowed_departments,
                "allowed_user_count": len(policy.allowed_user_ids),
                "denied_user_count": len(policy.denied_user_ids),
                "requires_explicit_grant": policy.requires_explicit_grant,
                "expires_at": policy.expires_at.isoformat() if policy.expires_at else None,
            }
            if policy
            else None
        ),
        ingestion_job=(
            {
                "id": str(job.id),
                "status": job.status,
                "stage": job.stage,
                "error_code": job.error_code,
                "error_message": job.error_message,
                "chunk_count": job.chunk_count,
            }
            if job
            else None
        ),
    )
