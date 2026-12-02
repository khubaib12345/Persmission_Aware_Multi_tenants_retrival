"""Document ingestion: store → parse → chunk → embed → index.

The pipeline is idempotent per (document, version): re-running replaces that
version's chunks rather than appending duplicates. A document only becomes
retrievable after its ACL exists and every chunk carries access metadata.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound, ValidationProblem
from app.core.logging import get_logger
from app.models.collaboration import AuditEvent  # noqa: F401 - ensures metadata is loaded
from app.models.documents import (
    Document,
    DocumentAccessPolicy,
    DocumentChunk,
    DocumentStorageObject,
    DocumentVersion,
    IngestionJob,
)
from app.services.audit import record_audit
from app.services.chunking import chunk_text, estimate_tokens
from app.services.embeddings import get_embedding_provider
from app.services.parsing import parse_document, sanitize_filename, strip_markdown_front_matter
from app.services.policy import AccessSubject, require_permission
from app.services.storage import build_object_key, get_storage

logger = get_logger(__name__)


@dataclass
class UploadPayload:
    filename: str
    data: bytes
    content_type: str | None = None


def _checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _mime(filename: str) -> str:
    from app.services.parsing import MIME_BY_EXTENSION, detect_extension

    return MIME_BY_EXTENSION[detect_extension(filename)]


class IngestionService:
    def __init__(self) -> None:
        self.settings = get_settings()

    # ------------------------------------------------------------------
    # Upload + ingest
    # ------------------------------------------------------------------
    def upload_and_ingest(
        self,
        session: Session,
        *,
        subject: AccessSubject,
        payload: UploadPayload,
        title: str | None,
        department: str,
        classification: str,
        document_type: str = "POLICY",
        allowed_roles: list[str] | None = None,
        allowed_groups: list[str] | None = None,
        allowed_departments: list[str] | None = None,
        allowed_user_ids: list[uuid.UUID] | None = None,
        denied_user_ids: list[uuid.UUID] | None = None,
        requires_explicit_grant: bool = False,
        expires_at: datetime | None = None,
        ip_address: str | None = None,
    ) -> tuple[Document, IngestionJob]:
        require_permission(subject, "documents.upload")
        if len(payload.data) > self.settings.max_upload_bytes:
            raise AppError(
                f"File exceeds the {self.settings.max_upload_bytes} byte upload limit.",
                code="payload_too_large",
                status_code=413,
            )
        if classification not in {"PUBLIC_INTERNAL", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "SECRET"}:
            raise ValidationProblem("Unknown classification.")
        if requires_explicit_grant and not (allowed_user_ids or allowed_groups):
            raise ValidationProblem(
                "Explicit-grant policies require at least one allowed user or group."
            )

        filename = sanitize_filename(payload.filename)
        mime_type = _mime(filename)
        checksum = _checksum(payload.data)

        duplicate = session.execute(
            select(Document).where(
                Document.tenant_id == subject.tenant_id,
                Document.checksum_sha256 == checksum,
                Document.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise Conflict(
                "An identical file already exists in this organization.",
                details={"document_id": str(duplicate.id)},
            )

        document = Document(
            tenant_id=subject.tenant_id,
            title=(title or filename.rsplit(".", 1)[0])[:400],
            document_type=document_type,
            department=department,
            classification=classification,
            owner_user_id=subject.user_id,
            status="PENDING",
            index_status="PENDING",
            current_version=1,
            file_name=filename,
            mime_type=mime_type,
            size_bytes=len(payload.data),
            checksum_sha256=checksum,
        )
        session.add(document)
        session.flush()

        storage = get_storage()
        object_key = build_object_key(
            tenant_id=subject.tenant_id,
            document_id=document.id,
            version=1,
            filename=filename,
        )
        storage.put(object_key, payload.data, mime_type)
        session.add(
            DocumentStorageObject(
                tenant_id=subject.tenant_id,
                document_id=document.id,
                version=1,
                bucket=storage.bucket,
                object_key=object_key,
                content_type=mime_type,
                size_bytes=len(payload.data),
                checksum_sha256=checksum,
            )
        )
        session.add(
            DocumentVersion(
                tenant_id=subject.tenant_id,
                document_id=document.id,
                version=1,
                checksum_sha256=checksum,
                size_bytes=len(payload.data),
                created_by=subject.user_id,
                change_note="Initial upload",
            )
        )

        policy = DocumentAccessPolicy(
            tenant_id=subject.tenant_id,
            document_id=document.id,
            version=1,
            classification=classification,
            allowed_roles=sorted(set(allowed_roles or subject.roles)),
            allowed_groups=sorted(set(allowed_groups or [])),
            allowed_departments=sorted(set(allowed_departments or [])),
            allowed_user_ids=sorted(set(allowed_user_ids or [])),
            denied_user_ids=sorted(set(denied_user_ids or [])),
            policy_version=f"policy-doc-{document.id.hex[:8]}-v1",
            requires_explicit_grant=requires_explicit_grant,
            expires_at=expires_at,
            updated_by=subject.user_id,
        )
        session.add(policy)
        session.flush()

        job = IngestionJob(
            tenant_id=subject.tenant_id,
            document_id=document.id,
            requested_by=subject.user_id,
            status="QUEUED",
            stage="queued",
        )
        session.add(job)
        session.flush()

        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="DOCUMENT_UPLOAD",
            actor_user_id=subject.user_id,
            resource_type="document",
            resource_id=document.id,
            decision="ALLOW",
            policy_version=policy.policy_version,
            metadata={
                "classification": classification,
                "department": department,
                "size_bytes": len(payload.data),
                "mime_type": mime_type,
            },
            ip_address=ip_address,
        )

        self._process(session, document=document, job=job, data=payload.data, filename=filename, actor=subject.user_id)
        return document, job

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    def _process(
        self,
        session: Session,
        *,
        document: Document,
        job: IngestionJob,
        data: bytes,
        filename: str,
        actor: uuid.UUID | None,
    ) -> None:
        settings = self.settings
        job.status = "RUNNING"
        job.stage = "parsing"
        job.started_at = datetime.now(tz=UTC)
        job.attempts += 1
        document.index_status = "PROCESSING"
        session.flush()

        started = time.perf_counter()
        try:
            parsed = parse_document(filename, data)
            job.stage = "chunking"
            session.flush()

            text = parsed.text
            if filename.lower().endswith((".md", ".markdown")):
                _meta, text = strip_markdown_front_matter(text)

            chunks = chunk_text(
                text,
                chunk_size_tokens=settings.chunk_size_tokens,
                overlap_tokens=settings.chunk_overlap_tokens,
            )
            if not chunks:
                raise ValidationProblem("No text could be chunked from the document.")

            job.stage = "embedding"
            session.flush()
            provider = get_embedding_provider()
            embeddings = provider.embed_documents(
                [chunk.content for chunk in chunks]
            )
            if len(embeddings) != len(chunks):
                raise AppError("Embedding batch size mismatch.", code="embedding_batch_mismatch")
            for vector in embeddings:
                if len(vector) != provider.dimension:
                    raise AppError(
                        "Embedding dimension does not match the configured pgvector column.",
                        code="embedding_dimension_mismatch",
                    )

            job.stage = "indexing"
            session.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.document_id == document.id,
                    DocumentChunk.document_version == document.current_version,
                )
            )
            policy_id = session.execute(
                select(DocumentAccessPolicy.id).where(
                    DocumentAccessPolicy.document_id == document.id
                )
            ).scalar_one_or_none()

            for chunk, vector in zip(chunks, embeddings, strict=True):
                session.add(
                    DocumentChunk(
                        tenant_id=document.tenant_id,
                        document_id=document.id,
                        access_policy_id=policy_id,
                        document_version=document.current_version,
                        chunk_index=chunk.index,
                        content=chunk.content,
                        content_hash=chunk.content_hash,
                        token_count=chunk.token_count,
                        section_title=chunk.section_title,
                        department=document.department,
                        classification=document.classification,
                        source_file=document.file_name,
                        embedding=vector,
                        embedding_model=provider.name,
                        embedding_dimension=provider.dimension,
                    )
                )

            document.chunk_count = len(chunks)
            document.index_status = "INDEXED"
            document.status = "ACTIVE"
            job.status = "SUCCEEDED"
            job.stage = "completed"
            job.chunk_count = len(chunks)
            job.finished_at = datetime.now(tz=UTC)
            job.error_code = None
            job.error_message = None
            job.metrics = {
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "page_count": parsed.page_count,
                "embedding_model": provider.name,
                "chunk_size_tokens": settings.chunk_size_tokens,
                "overlap_tokens": settings.chunk_overlap_tokens,
                "warnings": parsed.warnings,
                "avg_tokens_per_chunk": round(
                    sum(chunk.token_count for chunk in chunks) / len(chunks), 2
                ),
            }
            record_audit(
                session,
                tenant_id=document.tenant_id,
                action="DOCUMENT_INGESTED",
                actor_user_id=actor,
                resource_type="document",
                resource_id=document.id,
                decision="ALLOW",
                metadata={
                    "chunk_count": len(chunks),
                    "embedding_model": provider.name,
                    "duration_ms": job.metrics["duration_ms"],
                },
            )
            session.flush()
        except Exception as exc:
            logger.error(
                "ingestion_failed",
                extra={
                    "extra_fields": {
                        "document_id": str(document.id),
                        "error": type(exc).__name__,
                        "detail": str(exc)[:300],
                    }
                },
            )
            document.index_status = "FAILED"
            document.status = "PENDING"
            document.chunk_count = 0
            job.status = "FAILED"
            job.stage = "failed"
            job.finished_at = datetime.now(tz=UTC)
            job.error_code = getattr(exc, "code", type(exc).__name__)
            job.error_message = str(exc)[:500]
            record_audit(
                session,
                tenant_id=document.tenant_id,
                action="DOCUMENT_INGESTION_FAILED",
                actor_user_id=actor,
                resource_type="document",
                resource_id=document.id,
                decision="NONE",
                metadata={"error_code": job.error_code},
            )
            session.flush()
            if isinstance(exc, AppError):
                raise
            raise AppError(
                "Document ingestion failed. The failure is recorded on the ingestion job.",
                code="ingestion_failed",
                status_code=422,
                details={"job_id": str(job.id), "error_code": job.error_code},
            ) from exc

    # ------------------------------------------------------------------
    # Reindex / retry
    # ------------------------------------------------------------------
    def reindex(self, session: Session, *, subject: AccessSubject, document_id: uuid.UUID) -> IngestionJob:
        require_permission(subject, "documents.update")
        document = self._get_document(session, subject, document_id)
        job = IngestionJob(
            tenant_id=subject.tenant_id,
            document_id=document.id,
            requested_by=subject.user_id,
            status="QUEUED",
            stage="queued",
        )
        session.add(job)
        session.flush()
        data = self._load_bytes(session, document)
        self._process(
            session, document=document, job=job, data=data, filename=document.file_name, actor=subject.user_id
        )
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="DOCUMENT_REINDEXED",
            actor_user_id=subject.user_id,
            resource_type="document",
            resource_id=document.id,
            decision="ALLOW",
            metadata={"job_id": str(job.id)},
        )
        return job

    def retry_job(self, session: Session, *, subject: AccessSubject, job_id: uuid.UUID) -> IngestionJob:
        require_permission(subject, "documents.update")
        job = session.execute(
            select(IngestionJob).where(IngestionJob.id == job_id, IngestionJob.tenant_id == subject.tenant_id)
        ).scalar_one_or_none()
        if job is None:
            raise NotFound("Ingestion job not found.")
        if job.status == "RUNNING":
            raise Conflict("Ingestion job is already running.")
        document = self._get_document(session, subject, job.document_id)
        data = self._load_bytes(session, document)
        job.status = "QUEUED"
        job.stage = "queued"
        session.flush()
        self._process(
            session, document=document, job=job, data=data, filename=document.file_name, actor=subject.user_id
        )
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="INGESTION_JOB_RETRIED",
            actor_user_id=subject.user_id,
            resource_type="ingestion_job",
            resource_id=job.id,
            decision="ALLOW",
        )
        return job

    # ------------------------------------------------------------------
    def _get_document(self, session: Session, subject: AccessSubject, document_id: uuid.UUID) -> Document:
        document = session.execute(
            select(Document).where(
                Document.id == document_id,
                Document.tenant_id == subject.tenant_id,
                Document.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if document is None:
            raise NotFound("Document not found.")
        return document

    def _load_bytes(self, session: Session, document: Document) -> bytes:
        storage_object = session.execute(
            select(DocumentStorageObject)
            .where(
                DocumentStorageObject.document_id == document.id,
                DocumentStorageObject.version == document.current_version,
            )
            .order_by(DocumentStorageObject.created_at.desc())
        ).scalars().first()
        if storage_object is None:
            raise NotFound("Stored source file for this document version was not found.")
        try:
            return get_storage().get(storage_object.object_key)
        except FileNotFoundError as exc:
            raise NotFound("Stored source file is missing from object storage.") from exc


def chunk_token_estimate(text: str) -> int:
    return estimate_tokens(text)


_service: IngestionService | None = None


def get_ingestion_service() -> IngestionService:
    global _service
    if _service is None:
        _service = IngestionService()
    return _service
