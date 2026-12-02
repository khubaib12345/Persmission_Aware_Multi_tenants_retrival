"""Permission-filtered vector retrieval.

Security-critical invariants
----------------------------
1. Every query is scoped to the tenant from the verified membership, and RLS
   applies again at the database layer.
2. The ACL/classification predicate is part of the SQL ``WHERE`` clause: an
   unauthorized chunk is never a candidate, so it cannot be scored, cached,
   logged as content, or placed in a prompt.
3. Surviving candidates are re-checked by the policy service before context
   assembly (defence in depth against policy drift between query and recheck).
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.models.collaboration import RetrievalEvent
from app.models.documents import Document, DocumentAccessPolicy, DocumentChunk
from app.services.embeddings import get_embedding_provider
from app.services.policy import AccessSubject, evaluate_document, sql_authorization_predicate

logger = get_logger(__name__)


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    content: str
    chunk_index: int
    section_title: str | None
    document_title: str
    classification: str
    department: str
    file_name: str
    document_version: int
    similarity: float
    token_count: int = 0


@dataclass
class RetrievalOutcome:
    chunks: list[RetrievedChunk]
    retrieval_event_id: uuid.UUID
    candidate_count: int
    permitted_count: int
    denied_count: int
    denied_reasons: dict[str, int] = field(default_factory=dict)
    duration_ms: int = 0
    cache_hit: bool = False
    embedding_model: str = ""
    policy_version: str = ""
    named_document_resolved: bool = False
    named_document_available: bool = False
    named_document_authorized: bool = False
    named_document_denied: bool = False
    named_document_requested: bool = False
    named_document_ambiguous: bool = False
    named_document_id: str | None = None
    named_document_title: str | None = None
    denied_document_ids: list[str] = field(default_factory=list)
    max_similarity: float = 0.0
    relevant_count: int = 0
    relevance_threshold: float = 0.0


class _ScopedCache:
    """In-process TTL cache keyed by the full security context.

    Disabled by default (RETRIEVAL_CACHE_TTL_SECONDS=0). When enabled, keys
    include tenant, user, policy version and index version so a revoked
    permission can never hit an entry produced under broader authority.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, RetrievalOutcome]] = {}

    def get(self, key: str) -> RetrievalOutcome | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at < time.time():
                self._store.pop(key, None)
                return None
            return value

    def put(self, key: str, value: RetrievalOutcome, ttl: int) -> None:
        with self._lock:
            self._store[key] = (time.time() + ttl, value)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


cache = _ScopedCache()


def cache_key(
    *,
    subject: AccessSubject,
    query: str,
    top_k: int,
    threshold: float,
    embedding_model: str,
    index_version: str,
) -> str:
    material = "|".join(
        [
            str(subject.tenant_id),
            str(subject.user_id),
            subject.policy_version,
            embedding_model,
            index_version,
            str(top_k),
            f"{threshold:.6f}",
            query.strip().lower(),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _index_version(session: Session, tenant_id: uuid.UUID) -> str:
    rows = session.execute(
        text(
            """
            SELECT coalesce(max(updated_at)::text, '') FROM documents
            WHERE tenant_id = :tenant_id
            """
        ),
        {"tenant_id": tenant_id},
    ).scalar_one()
    chunks = session.execute(
        text("SELECT coalesce(max(created_at)::text, '') FROM document_chunks WHERE tenant_id = :tenant_id"),
        {"tenant_id": tenant_id},
    ).scalar_one()
    return hashlib.sha256(f"{rows}|{chunks}".encode()).hexdigest()[:16]



_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


def _normalize_reference(value: str) -> str:
    """Normalize a title/reference for exact comparison.

    Case, quotation marks, unicode dashes, hyphens, punctuation and repeated
    whitespace are irrelevant; alphanumeric content (including distinguishing
    numbers such as 01 versus 11) is preserved.
    """
    lowered = (value or "").casefold()
    lowered = re.sub(r"[\u2010-\u2015\u2212]", " ", lowered)
    lowered = re.sub(r"[^\w]+", " ", lowered, flags=re.UNICODE)
    return " ".join(lowered.split())


def _document_aliases(document: Document) -> set[str]:
    aliases: set[str] = set()
    values = [document.title, document.external_ref or ""]
    # Library titles are often prefixed with the organization name. Accept the
    # suffix after a dash as an alias, but never a partial generic phrase.
    for part in re.split(r"[\u2013\u2014]", document.title or ""):
        values.append(part)
    for value in values:
        normalized = _normalize_reference(value)
        if len(normalized) >= 8:
            aliases.add(normalized)
    return aliases


def _named_document_terms(query: str) -> list[str]:
    """Extract explicit document references from a question."""
    terms: list[str] = []
    for match in re.finditer(r'"([^"]{8,}?)"', query):
        terms.append(match.group(1).strip())
    for match in re.finditer(r"'([^']{8,}?)'", query):
        terms.append(match.group(1).strip())
    for match in re.finditer(r"\bdoc(?:ument)?[_\s-]*0*(\d{1,6})\b", query, re.IGNORECASE):
        terms.append(match.group(0).strip())
    for match in _UUID_RE.finditer(query):
        terms.append(match.group(0).strip())
    # De-duplicate while preserving order.
    seen: set[str] = set()
    result: list[str] = []
    for term in terms:
        key = _normalize_reference(term)
        if key and key not in seen:
            seen.add(key)
            result.append(term)
    return result


def _resolve_named_documents(
    session: Session, tenant_id: uuid.UUID, query: str
) -> tuple[list[Document], bool, bool]:
    """Resolve explicitly named documents by normalized exact title/reference.

    Returns ``(documents, requested, ambiguous)``. ``requested`` is true when the
    question contains a quoted title, a document reference, or an exact known
    title phrase. No fuzzy similarity is used: if no exact alias matches, the
    caller must ask for clarification rather than substitute another document.
    """
    terms = _named_document_terms(query)
    documents = (
        session.query(Document)
        .filter(Document.tenant_id == tenant_id, Document.deleted_at.is_(None))
        .all()
    )
    aliases_by_doc = {doc.id: _document_aliases(doc) for doc in documents}

    if terms:
        exact_ids: set[uuid.UUID] = set()
        matches: dict[uuid.UUID, Document] = {}
        for term in terms:
            normalized = _normalize_reference(term)
            if not normalized:
                continue
            exact_for_term = [
                doc for doc in documents if normalized in aliases_by_doc[doc.id]
            ]
            if exact_for_term:
                exact_ids.update(doc.id for doc in exact_for_term)
                continue
            for doc in documents:
                if len(normalized) >= 15 and any(
                    normalized in alias for alias in aliases_by_doc[doc.id]
                ):
                    matches[doc.id] = doc
        if exact_ids:
            exact_matches = [doc for doc in documents if doc.id in exact_ids]
            return exact_matches, True, len(exact_matches) > 1
        resolved = list(matches.values())
        return resolved, True, len(resolved) > 1

    # No quotes/reference: recognize a known tenant title occurring verbatim in
    # the question. Longest alias wins, so "Policy 01" cannot match "Policy 11".
    normalized_query = f" {_normalize_reference(query)} "
    best_length = 0
    phrase_matches: list[Document] = []
    for doc in documents:
        for alias in aliases_by_doc[doc.id]:
            if len(alias) < 8:
                continue
            if f" {alias} " not in normalized_query:
                continue
            if len(alias) > best_length:
                best_length = len(alias)
                phrase_matches = [doc]
            elif len(alias) == best_length and all(item.id != doc.id for item in phrase_matches):
                phrase_matches.append(doc)
    if phrase_matches:
        return phrase_matches, True, len(phrase_matches) > 1
    return [], False, False


class RetrievalService:
    def __init__(self) -> None:
        self.settings = get_settings()

    def search(
        self,
        session: Session,
        *,
        subject: AccessSubject,
        query: str,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
        conversation_id: uuid.UUID | None = None,
        request_id: str | None = None,
    ) -> RetrievalOutcome:
        started = time.perf_counter()
        if not subject.is_active:
            raise AppError("Account is not active.", status_code=403, code="subject_inactive")

        query = (query or "").strip()
        if not query:
            raise AppError("Query must not be empty.", status_code=422, code="empty_query")

        top_k = min(top_k or self.settings.retrieval_top_k, self.settings.max_retrieval_top_k)
        threshold = (
            self.settings.retrieval_min_similarity if similarity_threshold is None else similarity_threshold
        )
        relevance_threshold = self.settings.retrieval_relevance_threshold
        provider = get_embedding_provider()
        index_version = _index_version(session, subject.tenant_id)
        key = cache_key(
            subject=subject,
            query=query,
            top_k=top_k,
            threshold=threshold,
            embedding_model=provider.name,
            index_version=index_version,
        )
        use_cache = self.settings.retrieval_cache_ttl_seconds > 0
        if use_cache:
            cached = cache.get(key)
            if cached is not None:
                cached.cache_hit = True
                return cached

        query_vector = provider.embed_query(query)
        if len(query_vector) != provider.dimension:
            raise AppError("Embedding dimension mismatch.", code="embedding_dimension_mismatch")

        # Exact document matching: when the user explicitly names a document, resolve
        # it within the tenant and (if authorized) retrieve its chunks directly.
        resolved_docs, named_requested, named_ambiguous = _resolve_named_documents(
            session, subject.tenant_id, query
        )
        named_resolved = bool(resolved_docs) and not named_ambiguous
        named_available = False
        named_authorized = False
        named_denied = False
        named_document_id = str(resolved_docs[0].id) if named_resolved else None
        named_document_title = resolved_docs[0].title if named_resolved else None
        forced_chunks: list[RetrievedChunk] = []
        denied_resolved_ids: list[str] = []
        denied_reasons: dict[str, int] = {}
        if named_resolved:
            for doc in resolved_docs:
                if doc.status != "ACTIVE" or doc.deleted_at is not None or doc.index_status != "INDEXED":
                    continue
                policy = (
                    session.query(DocumentAccessPolicy)
                    .filter(DocumentAccessPolicy.document_id == doc.id)
                    .first()
                )
                decision = evaluate_document(subject, doc, policy)
                if not decision.allowed:
                    named_denied = True
                    denied_resolved_ids.append(str(doc.id))
                    denied_reasons[decision.reason] = denied_reasons.get(decision.reason, 0) + 1
                    continue
                named_authorized = True
                named_available = True
                for chunk in (
                    session.query(DocumentChunk)
                    .filter(
                        DocumentChunk.document_id == doc.id,
                        DocumentChunk.document_version == doc.current_version,
                        DocumentChunk.tenant_id == subject.tenant_id,
                    )
                    .all()
                ):
                    similarity = 1.0
                    embedding = getattr(chunk, "embedding", None)
                    if embedding is not None:
                        similarity = _cosine(query_vector, list(embedding))
                    forced_chunks.append(
                        RetrievedChunk(
                            chunk_id=chunk.id,
                            document_id=doc.id,
                            content=chunk.content,
                            chunk_index=chunk.chunk_index,
                            section_title=chunk.section_title,
                            document_title=doc.title,
                            classification=doc.classification,
                            department=doc.department,
                            file_name=doc.file_name,
                            document_version=chunk.document_version,
                            similarity=similarity,
                            token_count=chunk.token_count,
                        )
                    )

        authz_sql, authz_params = sql_authorization_predicate(subject)
        candidate_limit = max(top_k * max(1, self.settings.retrieval_candidate_multiplier), top_k)

        sql = f"""
            SELECT c.id AS chunk_id,
                   c.document_id AS document_id,
                   c.content AS content,
                   c.chunk_index AS chunk_index,
                   c.section_title AS section_title,
                   c.token_count AS token_count,
                   c.document_version AS document_version,
                   d.title AS document_title,
                   d.classification AS classification,
                   d.department AS department,
                   d.file_name AS file_name,
                   1 - (c.embedding <=> CAST(:query_embedding AS vector)) AS similarity
            FROM document_chunks c
            JOIN documents d
              ON d.id = c.document_id AND d.tenant_id = c.tenant_id
            JOIN document_access_policies p
              ON p.document_id = d.id AND p.tenant_id = d.tenant_id
            WHERE c.tenant_id = :tenant_id
              AND d.tenant_id = :tenant_id
              AND c.document_version = d.current_version
              AND d.status = 'ACTIVE'
              AND d.deleted_at IS NULL
              AND d.index_status = 'INDEXED'
              AND c.embedding IS NOT NULL
              AND c.embedding_model = :embedding_model
              AND ({authz_sql})
            ORDER BY c.embedding <=> CAST(:query_embedding AS vector)
            LIMIT :candidate_limit
        """

        params: dict[str, Any] = {
            "tenant_id": subject.tenant_id,
            "embedding_model": provider.name,
            "query_embedding": str(query_vector),
            "candidate_limit": candidate_limit,
            **authz_params,
        }

        if named_requested:
            # An explicit document request is fail-closed: never fall back to a
            # vector search that could silently substitute a different document.
            rows = []
            candidates = []
            permissions = list(forced_chunks[:top_k])
            denied_document_ids = list(denied_resolved_ids)
            if not denied_reasons:
                denied_reasons = {}
        else:
            try:
                rows = session.execute(text(sql), params).mappings().all()
            except SQLAlchemyError as exc:
                logger.error("retrieval_query_failed", extra={"extra_fields": {"error": type(exc).__name__}})
                raise AppError("Retrieval is temporarily unavailable.", code="retrieval_failed") from exc

            candidates = [dict(row) for row in rows if float(row["similarity"]) >= threshold]

            # Defence in depth: reload policy state and re-evaluate each candidate.
            permissions = []
            denied_reasons = {}
            denied_document_ids = []
            if candidates:
                document_ids = {row["document_id"] for row in candidates}
                documents = {
                    doc.id: doc
                    for doc in session.query(Document).filter(Document.id.in_(document_ids)).all()
                }
                policies = {
                    policy.document_id: policy
                    for policy in session.query(DocumentAccessPolicy)
                    .filter(DocumentAccessPolicy.document_id.in_(document_ids))
                    .all()
                }
                for row in candidates:
                    document = documents.get(row["document_id"])
                    if document is None:
                        denied_reasons["document_missing"] = denied_reasons.get("document_missing", 0) + 1
                        continue
                    decision = evaluate_document(subject, document, policies.get(document.id))
                    if not decision.allowed:
                        denied_reasons[decision.reason] = denied_reasons.get(decision.reason, 0) + 1
                        denied_document_ids.append(str(document.id))
                        continue
                    permissions.append(
                        RetrievedChunk(
                            chunk_id=row["chunk_id"],
                            document_id=row["document_id"],
                            content=row["content"],
                            chunk_index=row["chunk_index"],
                            section_title=row["section_title"],
                            document_title=row["document_title"],
                            classification=row["classification"],
                            department=row["department"],
                            file_name=row["file_name"],
                            document_version=row["document_version"],
                            similarity=float(row["similarity"]),
                            token_count=int(row.get("token_count") or 0),
                        )
                    )
                    if len(permissions) >= top_k:
                        break

        max_similarity = max((chunk.similarity for chunk in permissions), default=0.0)
        relevant_count = sum(1 for chunk in permissions if chunk.similarity >= relevance_threshold)
        candidate_count = len(forced_chunks) if forced_chunks else len(candidates)
        duration_ms = int((time.perf_counter() - started) * 1000)
        event = RetrievalEvent(
            tenant_id=subject.tenant_id,
            user_id=subject.user_id,
            request_id=request_id or "req_unknown",
            query_text=query[:4000],
            query_hash=hashlib.sha256(query.encode("utf-8")).hexdigest(),
            conversation_id=conversation_id,
            policy_version=subject.policy_version,
            embedding_model=provider.name,
            top_k=top_k,
            candidate_count=candidate_count,
            permitted_count=len(permissions),
            denied_count=len(denied_document_ids),
            permitted_document_ids={"ids": sorted({str(chunk.document_id) for chunk in permissions})},
            denied_document_ids={"ids": sorted(set(denied_document_ids))},
            filters={
                "tenant_id": str(subject.tenant_id),
                "roles": subject.roles,
                "groups": subject.groups,
                "department": subject.department,
                "classifications": sorted({chunk.classification for chunk in permissions}),
                "denied_reasons": denied_reasons,
                "embedding_model": provider.name,
                "index_version": index_version,
                "relevance_threshold": relevance_threshold,
            },
            duration_ms=duration_ms,
            similarity_threshold=threshold,
        )
        session.add(event)
        session.flush()

        outcome = RetrievalOutcome(
            chunks=permissions,
            retrieval_event_id=event.id,
            candidate_count=candidate_count,
            permitted_count=len(permissions),
            denied_count=len(denied_document_ids),
            denied_reasons=denied_reasons,
            duration_ms=duration_ms,
            embedding_model=provider.name,
            policy_version=subject.policy_version,
            named_document_resolved=named_resolved,
            named_document_available=named_available,
            named_document_authorized=named_authorized,
            named_document_denied=named_denied,
            named_document_requested=named_requested,
            named_document_ambiguous=named_ambiguous,
            named_document_id=named_document_id,
            named_document_title=named_document_title,
            denied_document_ids=denied_document_ids,
            max_similarity=max_similarity,
            relevant_count=relevant_count,
            relevance_threshold=relevance_threshold,
        )
        if use_cache:
            cache.put(key, outcome, self.settings.retrieval_cache_ttl_seconds)
        return outcome


_service: RetrievalService | None = None


def get_retrieval_service() -> RetrievalService:
    global _service
    if _service is None:
        _service = RetrievalService()
    return _service
