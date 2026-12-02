"""Conversation management and the secure RAG chat pipeline."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import get_request_id
from app.core.errors import Conflict, NotFound
from app.core.logging import get_logger
from app.models.collaboration import (
    Conversation,
    Message,
    MessageCitation,
    RetrievalEvent,
)
from app.models.documents import Document, DocumentAccessPolicy
from app.services.audit import record_audit, record_audit_committed
from app.services.llm import LLMProvider
from app.services.observability import build_trace_payload, record_chat_trace
from app.services.policy import AccessSubject, evaluate_document
from app.services.prompts import active_prompt, build_messages, _content_hash
from app.services.retrieval import RetrievalOutcome, RetrievedChunk, get_retrieval_service
from app.services.scope import (
    ScopeKind,
    ScopeResult,
    assess_scope,
    organizational_part,
    ABSTENTION_MISSING,
    CLARIFICATION_AMBIGUOUS,
    DENIAL_UNAUTHORIZED,
    DOCUMENT_AMBIGUOUS,
    DOCUMENT_NOT_RESOLVED,
    REFUSAL_OUT_OF_SCOPE,
)

logger = get_logger(__name__)
settings = get_settings()


class ChatService:
    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------
    def create_conversation(
        self, session: Session, *, subject: AccessSubject, title: str | None = None
    ) -> Conversation:
        conversation = Conversation(
            tenant_id=subject.tenant_id,
            user_id=subject.user_id,
            title=(title or "New conversation").strip()[:300] or "New conversation",
        )
        session.add(conversation)
        session.flush()
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="CONVERSATION_CREATED",
            actor_user_id=subject.user_id,
            resource_type="conversation",
            resource_id=conversation.id,
            decision="ALLOW",
        )
        return conversation

    def list_conversations(
        self, session: Session, *, subject: AccessSubject, search: str | None = None, limit: int = 50
    ) -> list[Conversation]:
        statement = select(Conversation).where(
            Conversation.tenant_id == subject.tenant_id,
            Conversation.user_id == subject.user_id,
            Conversation.deleted_at.is_(None),
        )
        if search:
            statement = statement.where(Conversation.title.ilike(f"%{search.strip()[:80]}%"))
        statement = statement.order_by(Conversation.updated_at.desc()).limit(min(limit, 100))
        return list(session.execute(statement).scalars().all())

    def get_conversation(
        self, session: Session, *, subject: AccessSubject, conversation_id: uuid.UUID
    ) -> Conversation:
        conversation = session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.tenant_id == subject.tenant_id,
                Conversation.user_id == subject.user_id,
                Conversation.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if conversation is None:
            # Deliberately does not reveal whether the id exists elsewhere.
            raise NotFound("Conversation not found.")
        return conversation

    def rename(
        self, session: Session, *, subject: AccessSubject, conversation_id: uuid.UUID, title: str
    ) -> Conversation:
        conversation = self.get_conversation(session, subject=subject, conversation_id=conversation_id)
        conversation.title = title.strip()[:300] or conversation.title
        session.flush()
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="CONVERSATION_RENAMED",
            actor_user_id=subject.user_id,
            resource_type="conversation",
            resource_id=conversation.id,
            decision="ALLOW",
        )
        return conversation

    def delete(self, session: Session, *, subject: AccessSubject, conversation_id: uuid.UUID) -> None:
        conversation = self.get_conversation(session, subject=subject, conversation_id=conversation_id)
        conversation.deleted_at = datetime.now(tz=UTC)
        conversation.status = "ARCHIVED"
        session.flush()
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="CONVERSATION_DELETED",
            actor_user_id=subject.user_id,
            resource_type="conversation",
            resource_id=conversation.id,
            decision="ALLOW",
        )

    def list_messages(
        self, session: Session, *, subject: AccessSubject, conversation_id: uuid.UUID
    ) -> list[Message]:
        self.get_conversation(session, subject=subject, conversation_id=conversation_id)
        return list(
            session.execute(
                select(Message)
                .where(Message.conversation_id == conversation_id, Message.tenant_id == subject.tenant_id)
                .order_by(Message.created_at.asc())
            )
            .scalars()
            .all()
        )

    def citations_for_message(
        self, session: Session, *, subject: AccessSubject, message_id: uuid.UUID
    ) -> list[dict[str, Any]]:
        message = session.execute(
            select(Message).where(Message.id == message_id, Message.tenant_id == subject.tenant_id)
        ).scalar_one_or_none()
        if message is None:
            raise NotFound("Message not found.")
        conversation = self.get_conversation(
            session, subject=subject, conversation_id=message.conversation_id
        )
        del conversation

        citations = session.execute(
            select(MessageCitation)
            .where(MessageCitation.message_id == message_id, MessageCitation.tenant_id == subject.tenant_id)
            .order_by(MessageCitation.rank.asc())
        ).scalars().all()

        document_ids = {citation.document_id for citation in citations}
        documents = {
            document.id: document
            for document in session.query(Document)
            .filter(Document.id.in_(document_ids), Document.tenant_id == subject.tenant_id)
            .all()
        } if document_ids else {}
        policies = {
            policy.document_id: policy
            for policy in session.query(DocumentAccessPolicy)
            .filter(DocumentAccessPolicy.document_id.in_(document_ids))
            .all()
        } if document_ids else {}

        results: list[dict[str, Any]] = []
        for citation in citations:
            document = documents.get(citation.document_id)
            decision = (
                evaluate_document(subject, document, policies.get(document.id)) if document else None
            )
            results.append(
                {
                    "id": str(citation.id),
                    "document_id": str(citation.document_id),
                    "chunk_id": str(citation.chunk_id) if citation.chunk_id else None,
                    "document_version": citation.document_version,
                    "title": document.title if document else "Unavailable document",
                    "file_name": document.file_name if document else None,
                    "classification": document.classification if document else None,
                    "similarity": citation.similarity,
                    "quote": citation.quote,
                    "accessible": bool(decision and decision.allowed),
                    "denied_reason": None if (decision and decision.allowed) else (decision.reason if decision else "missing"),
                }
            )
        return results

    # ------------------------------------------------------------------
    # Turn preparation
    # ------------------------------------------------------------------
    def prepare_turn(
        self,
        session: Session,
        *,
        subject: AccessSubject,
        conversation_id: uuid.UUID,
        content: str,
        top_k: int | None = None,
    ) -> dict[str, Any]:
        content = (content or "").strip()
        if not content:
            raise Conflict("Message must not be empty.")
        if len(content) > 8000:
            raise Conflict("Message exceeds the 8000 character limit.")
        request_id = get_request_id()

        conversation = self.get_conversation(session, subject=subject, conversation_id=conversation_id)
        history_rows = list(
            session.execute(
                select(Message)
                .where(
                    Message.conversation_id == conversation.id,
                    Message.tenant_id == subject.tenant_id,
                    Message.status == "COMPLETED",
                )
                .order_by(Message.created_at.asc(), Message.id.asc())
                .limit(10)
            ).scalars().all()
        )
        # Preserve chronological order. Rows with identical timestamps (legacy rows)
        # are stabilized so USER precedes ASSISTANT within the same turn.
        history_rows.sort(key=lambda row: (row.created_at, 0 if row.role == "USER" else 1, row.id))
        history = [
            {"role": row.role.lower(), "content": row.content}
            for row in history_rows
            if row.role in {"USER", "ASSISTANT"}
        ]

        user_message = Message(
            tenant_id=subject.tenant_id,
            conversation_id=conversation.id,
            role="USER",
            content=content,
            status="COMPLETED",
            request_id=request_id,
            created_at=datetime.now(tz=UTC),
        )
        session.add(user_message)
        session.flush()

        from app.models.identity import Tenant

        tenant = session.get(Tenant, subject.tenant_id)
        organization_name = tenant.name if tenant is not None else None

        if not subject.is_active:
            record_audit_committed(
                tenant_id=subject.tenant_id,
                action="REQUEST_RECEIVED",
                actor_user_id=subject.user_id,
                resource_type="conversation",
                resource_id=conversation.id,
                decision="ALLOW",
                policy_version=subject.policy_version,
                metadata={
                    "request_id": request_id,
                    "conversation_id": str(conversation.id),
                    "organization_name": organization_name,
                    "department": subject.department,
                    "roles": subject.roles,
                    "groups": subject.groups,
                    "query_length": len(content),
                },
            )
            record_audit_committed(
                tenant_id=subject.tenant_id,
                action="AUTHORIZATION_COMPLETED",
                actor_user_id=subject.user_id,
                resource_type="conversation",
                resource_id=conversation.id,
                decision="DENY",
                policy_version=subject.policy_version,
                reason="ACCOUNT_SUSPENDED" if subject.status != "ACTIVE" else "MEMBERSHIP_INACTIVE",
                metadata={
                    "request_id": request_id,
                    "account_status": subject.status,
                    "membership_status": subject.membership_status,
                    "authorization_outcome": "DENY",
                    "reason_code": "ACCOUNT_SUSPENDED" if subject.status != "ACTIVE" else "MEMBERSHIP_INACTIVE",
                    "department": subject.department,
                    "roles": subject.roles,
                    "groups": subject.groups,
                },
            )
            from app.core.errors import AppError

            raise AppError("Account is not active.", status_code=403, code="subject_inactive")

        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="REQUEST_RECEIVED",
            actor_user_id=subject.user_id,
            resource_type="conversation",
            resource_id=conversation.id,
            decision="ALLOW",
            policy_version=subject.policy_version,
            metadata={
                "request_id": request_id,
                "conversation_id": str(conversation.id),
                "organization_name": organization_name,
                "department": subject.department,
                "roles": subject.roles,
                "groups": subject.groups,
                "query_length": len(content),
            },
        )
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="AUTHORIZATION_COMPLETED",
            actor_user_id=subject.user_id,
            resource_type="conversation",
            resource_id=conversation.id,
            decision="ALLOW",
            policy_version=subject.policy_version,
            metadata={
                "request_id": request_id,
                "account_status": subject.status,
                "membership_status": subject.membership_status,
                "authorization_outcome": "ALLOW",
                "reason_code": "ALLOWED",
                "department": subject.department,
                "roles": subject.roles,
                "groups": subject.groups,
            },
        )

        scope = assess_scope(content)

        # Fail-closed: out-of-scope and ambiguous questions never reach retrieval
        # or the LLM. A pre-approved deterministic response is returned instead.
        if scope.kind in {ScopeKind.OUT_OF_SCOPE, ScopeKind.AMBIGUOUS}:
            direct = REFUSAL_OUT_OF_SCOPE if scope.kind == ScopeKind.OUT_OF_SCOPE else CLARIFICATION_AMBIGUOUS
            system_prompt = active_prompt(session, "rag_system")
            answer_prompt = active_prompt(session, "rag_answer")
            retrieval = RetrievalOutcome(
                chunks=[],
                retrieval_event_id=uuid.uuid4(),
                candidate_count=0,
                permitted_count=0,
                denied_count=0,
                duration_ms=0,
                embedding_model="",
                policy_version=subject.policy_version,
            )
            assistant_message = Message(
                tenant_id=subject.tenant_id,
                conversation_id=conversation.id,
                role="ASSISTANT",
                content="",
                status="STREAMING",
                prompt_version=f"{system_prompt.version}/{answer_prompt.version}",
                retrieval_event_id=None,
                created_at=datetime.now(tz=UTC),
                request_id=request_id,
            )
            session.add(assistant_message)
            if conversation.title == "New conversation":
                conversation.title = content[:80]
            conversation.last_message_at = datetime.now(tz=UTC)
            conversation.message_count = int(
                session.execute(
                    select(func.count(Message.id)).where(
                        Message.conversation_id == conversation.id, Message.tenant_id == subject.tenant_id
                    )
                ).scalar_one()
            )
            session.flush()

            response_status = (
                "REFUSED_OUT_OF_SCOPE" if scope.kind == ScopeKind.OUT_OF_SCOPE else "CLARIFICATION_REQUIRED"
            )
            record_audit(
                session,
                tenant_id=subject.tenant_id,
                action="RETRIEVAL_COMPLETED",
                actor_user_id=subject.user_id,
                resource_type="conversation",
                resource_id=conversation.id,
                decision="NONE",
                policy_version=subject.policy_version,
                metadata={
                    "request_id": request_id,
                    "candidate_count": 0,
                    "authorized_count": 0,
                    "denied_count": 0,
                    "relevant_count": 0,
                    "duration_ms": 0,
                    "authorized_document_ids": [],
                    "authorized_chunk_ids": [],
                    "exclusion_reason_codes": [],
                },
            )
            record_audit(
                session,
                tenant_id=subject.tenant_id,
                action="CONTEXT_ASSEMBLED",
                actor_user_id=subject.user_id,
                resource_type="conversation",
                resource_id=conversation.id,
                decision="NONE",
                policy_version=subject.policy_version,
                metadata={
                    "request_id": request_id,
                    "context_selected_chunk_ids": [],
                    "source_document_ids": [],
                    "context_size_chars": 0,
                    "context_token_count": 0,
                    "context_sufficient": False,
                    "excluded_chunk_count": 0,
                },
            )
            record_audit(
                session,
                tenant_id=subject.tenant_id,
                action="RESPONSE_DELIVERED",
                actor_user_id=subject.user_id,
                resource_type="message",
                resource_id=assistant_message.id,
                decision="ALLOW",
                policy_version=subject.policy_version,
                metadata={
                    "request_id": request_id,
                    "conversation_id": str(conversation.id),
                    "message_id": str(assistant_message.id),
                    "final_response_status": response_status,
                    "citation_count": 0,
                },
            )

            return {
                "conversation_id": conversation.id,
                "user_message_id": user_message.id,
                "assistant_message_id": assistant_message.id,
                "messages": [],
                "retrieval": retrieval,
                "prompt_version": f"{system_prompt.version}/{answer_prompt.version}",
                "direct_response": direct,
                "scope": scope.kind.value,
                "request_id": request_id,
                "response_status": response_status,
            }

        retrieval_query = organizational_part(content) if scope.kind == ScopeKind.MIXED else content
        try:
            retrieval = get_retrieval_service().search(
                session,
                subject=subject,
                query=retrieval_query,
                top_k=top_k,
                conversation_id=conversation.id,
                request_id=request_id,
            )
        except Exception as exc:
            record_audit_committed(
                tenant_id=subject.tenant_id,
                action="RETRIEVAL_COMPLETED",
                actor_user_id=subject.user_id,
                resource_type="conversation",
                resource_id=conversation.id,
                decision="NONE",
                policy_version=subject.policy_version,
                metadata={
                    "request_id": request_id,
                    "error": getattr(exc, "code", type(exc).__name__),
                    "retrieval_failed": True,
                },
            )
            record_audit_committed(
                tenant_id=subject.tenant_id,
                action="RESPONSE_DELIVERED",
                actor_user_id=subject.user_id,
                resource_type="message",
                resource_id=None,
                decision="NONE",
                policy_version=subject.policy_version,
                metadata={
                    "request_id": request_id,
                    "conversation_id": str(conversation.id),
                    "final_response_status": "RETRIEVAL_FAILED",
                },
            )
            raise

        # Stage C: retrieval completed.
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="RETRIEVAL_COMPLETED",
            actor_user_id=subject.user_id,
            resource_type="conversation",
            resource_id=conversation.id,
            decision="ALLOW",
            policy_version=subject.policy_version,
            metadata={
                "request_id": request_id,
                "candidate_count": retrieval.candidate_count,
                "authorized_count": retrieval.permitted_count,
                "denied_count": retrieval.denied_count,
                "relevant_count": retrieval.relevant_count,
                "duration_ms": retrieval.duration_ms,
                "authorized_document_ids": sorted({str(c.document_id) for c in retrieval.chunks}),
                "authorized_chunk_ids": [str(c.chunk_id) for c in retrieval.chunks],
                "exclusion_reason_codes": retrieval.denied_reasons,
            },
        )

        # Stage D: context assembled.
        context_selected_ids = [str(c.chunk_id) for c in retrieval.chunks] if retrieval.relevant_count > 0 else []
        context_size = sum(len(c.content) for c in retrieval.chunks) if context_selected_ids else 0
        context_tokens = sum(getattr(c, "token_count", 0) for c in retrieval.chunks) if context_selected_ids else 0
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="CONTEXT_ASSEMBLED",
            actor_user_id=subject.user_id,
            resource_type="conversation",
            resource_id=conversation.id,
            decision="ALLOW",
            policy_version=subject.policy_version,
            metadata={
                "request_id": request_id,
                "context_selected_chunk_ids": context_selected_ids,
                "source_document_ids": sorted({str(c.document_id) for c in retrieval.chunks}),
                "context_size_chars": context_size,
                "context_token_count": context_tokens,
                "context_sufficient": bool(retrieval.relevant_count > 0),
                "excluded_chunk_count": max(retrieval.permitted_count - len(context_selected_ids), 0),
            },
        )

        # Fail-closed: no authorized evidence -> abstain or denial, no LLM call.
        direct_response: str | None = None
        if retrieval.named_document_ambiguous:
            direct_response = DOCUMENT_AMBIGUOUS
        elif retrieval.named_document_requested and not retrieval.named_document_resolved:
            direct_response = DOCUMENT_NOT_RESOLVED
        elif retrieval.named_document_resolved and not (
            retrieval.named_document_available and retrieval.named_document_authorized
        ):
            if retrieval.named_document_denied:
                direct_response = DENIAL_UNAUTHORIZED
            else:
                direct_response = ABSTENTION_MISSING
        elif retrieval.permitted_count == 0 or retrieval.relevant_count == 0:
            if retrieval.permitted_count > 0:
                # Authorized chunks exist, but none are topically relevant to the question.
                direct_response = ABSTENTION_MISSING
            elif retrieval.denied_count > 0:
                direct_response = DENIAL_UNAUTHORIZED
            else:
                direct_response = ABSTENTION_MISSING

        # Record explicit authorization denial audit events when a named document or
        # retrieved candidate is denied, so the denial survives and is visible.
        _chat_denied = retrieval.named_document_denied or (
            retrieval.permitted_count == 0 and retrieval.denied_count > 0
        )
        if _chat_denied:
            _denied_doc_ids = list(getattr(retrieval, "denied_document_ids", []) or [])
            _deny_reason = next(iter(retrieval.denied_reasons or {}), "RESOURCE_ACCESS_DENIED")
            if _denied_doc_ids:
                for _did in _denied_doc_ids:
                    record_audit(
                        session,
                        tenant_id=subject.tenant_id,
                        action="DOCUMENT_ACCESS_DENIED",
                        actor_user_id=subject.user_id,
                        resource_type="document",
                        resource_id=_did,
                        decision="DENY",
                        policy_version=subject.policy_version,
                        reason=_deny_reason,
                        metadata={
                            "request_id": request_id,
                            "operation": "chat_retrieval",
                            "conversation_id": str(conversation.id),
                        },
                    )
            else:
                record_audit(
                    session,
                    tenant_id=subject.tenant_id,
                    action="CHAT_RETRIEVAL_DENIED",
                    actor_user_id=subject.user_id,
                    resource_type="conversation",
                    resource_id=conversation.id,
                    decision="DENY",
                    policy_version=subject.policy_version,
                    reason=_deny_reason,
                    metadata={
                        "request_id": request_id,
                        "conversation_id": str(conversation.id),
                    },
                )

        system_prompt = active_prompt(session, "rag_system")
        answer_prompt = active_prompt(session, "rag_answer")
        messages = []
        if direct_response is None:
            llm_question = organizational_part(content) if scope.kind == ScopeKind.MIXED else content
            messages = build_messages(
                system_prompt=system_prompt,
                answer_prompt=answer_prompt,
                question=llm_question,
                chunks=retrieval.chunks,
                history=history,
            )

        assistant_message = Message(
            tenant_id=subject.tenant_id,
            conversation_id=conversation.id,
            role="ASSISTANT",
            content="",
            status="STREAMING",
            prompt_version=f"{system_prompt.version}/{answer_prompt.version}",
            retrieval_event_id=retrieval.retrieval_event_id,
            created_at=datetime.now(tz=UTC),
            request_id=request_id,
        )
        session.add(assistant_message)

        if conversation.title == "New conversation":
            conversation.title = content[:80]
        conversation.last_message_at = datetime.now(tz=UTC)
        # The count query autoflushes, so both the user and assistant messages are
        # already included here; adding one again reported one extra message per turn.
        conversation.message_count = int(
            session.execute(
                select(func.count(Message.id)).where(
                    Message.conversation_id == conversation.id, Message.tenant_id == subject.tenant_id
                )
            ).scalar_one()
        )
        session.flush()

        # Legacy CHAT_REQUEST is superseded by REQUEST_RECEIVED/AUTHORIZATION_COMPLETED/
        # RETRIEVAL_COMPLETED/CONTEXT_ASSEMBLED stages above.

        if direct_response is None:
            response_status = "ANSWERED_WITH_EVIDENCE"
        elif retrieval.named_document_denied or (retrieval.permitted_count == 0 and retrieval.denied_count > 0):
            response_status = "DENIED_UNAUTHORIZED"
        elif retrieval.permitted_count > 0 and retrieval.relevant_count == 0:
            response_status = "CONTEXT_INSUFFICIENT"
        else:
            response_status = "ABSTAINED_MISSING_EVIDENCE"

        return {
            "conversation_id": conversation.id,
            "user_message_id": user_message.id,
            "assistant_message_id": assistant_message.id,
            "messages": messages,
            "retrieval": retrieval,
            "prompt_version": f"{system_prompt.version}/{answer_prompt.version}",
            "direct_response": direct_response,
            "scope": scope.kind.value,
            "request_id": request_id,
            "response_status": response_status,
            "prompt_hash": _content_hash(system_prompt.template),
        }

    # ------------------------------------------------------------------
    # Streaming completion
    # ------------------------------------------------------------------
    async def stream_turn(
        self,
        session: Session,
        *,
        subject: AccessSubject,
        conversation_id: uuid.UUID,
        content: str,
        provider: LLMProvider,
        top_k: int | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield events for one chat turn. Persistence happens before/after tokens."""
        prepared = self.prepare_turn(
            session, subject=subject, conversation_id=conversation_id, content=content, top_k=top_k
        )
        session.commit()
        # COMMIT ends the transaction, which also clears the transaction-scoped
        # RLS context. Re-apply it before any further query in this session.
        from app.db.session import set_tenant_context, set_user_context

        set_tenant_context(session, subject.tenant_id)
        set_user_context(session, subject.user_id)

        retrieval: RetrievalOutcome = prepared["retrieval"]
        direct_response = prepared.get("direct_response")
        citation_payload = [] if direct_response is not None else [
            {
                "index": index,
                "document_id": str(chunk.document_id),
                "chunk_id": str(chunk.chunk_id),
                "title": chunk.document_title,
                "classification": chunk.classification,
                "similarity": round(chunk.similarity, 4),
                "section": chunk.section_title,
            }
            for index, chunk in enumerate(retrieval.chunks, start=1)
        ]
        sufficient = bool(retrieval.relevant_count > 0 and direct_response is None)
        status_label = "answered"
        if direct_response is not None:
            if prepared.get("scope") == "out_of_scope":
                status_label = "refused_out_of_scope"
            elif prepared.get("scope") == "ambiguous" or retrieval.named_document_ambiguous:
                status_label = "clarification"
            elif retrieval.named_document_requested and not retrieval.named_document_resolved:
                status_label = "document_unresolved"
            elif retrieval.denied_count > 0 and retrieval.permitted_count == 0:
                status_label = "denied"
            else:
                status_label = "abstained"
        context_selected = 0 if direct_response is not None else len(retrieval.chunks)
        yield {
            "event": "meta",
            "data": {
                "request_id": prepared.get("request_id"),
                "conversation_id": str(prepared["conversation_id"]),
                "user_message_id": str(prepared["user_message_id"]),
                "assistant_message_id": str(prepared["assistant_message_id"]),
                "provider": provider.name,
                "model": provider.model,
                "is_llm": provider.is_llm,
                "prompt_version": prepared["prompt_version"],
                "retrieval": {
                    "event_id": str(retrieval.retrieval_event_id),
                    "chunk_count": retrieval.permitted_count,
                    "candidate_count": retrieval.candidate_count,
                    "context_selected": context_selected,
                    "denied_count": retrieval.denied_count,
                    "duration_ms": retrieval.duration_ms,
                    "policy_version": retrieval.policy_version,
                    "relevant_count": retrieval.relevant_count,
                    "max_similarity": round(retrieval.max_similarity, 4),
                    "relevance_threshold": retrieval.relevance_threshold,
                    "sufficient": sufficient,
                    "status": status_label,
                    "named_document_requested": retrieval.named_document_requested,
                    "named_document_resolved": retrieval.named_document_resolved,
                    "named_document_available": retrieval.named_document_available,
                    "named_document_authorized": retrieval.named_document_authorized,
                    "named_document_ambiguous": retrieval.named_document_ambiguous,
                    "named_document_id": retrieval.named_document_id,
                    "named_document_title": retrieval.named_document_title,
                },
                "citations": citation_payload,
            },
        }

        parts: list[str] = []
        first_token_ms: int | None = None
        started = datetime.now(tz=UTC)
        error: str | None = None
        finalized = False
        direct = prepared.get("direct_response")
        try:
            if direct is not None:
                first_token_ms = 0
                parts.append(direct)
                yield {"event": "token", "data": {"text": direct}}
            else:
                try:
                    async for token in provider.stream(
                        prepared["messages"],
                        max_tokens=settings.llm_max_output_tokens,
                        temperature=settings.llm_temperature,
                    ):
                        if first_token_ms is None:
                            first_token_ms = int((datetime.now(tz=UTC) - started).total_seconds() * 1000)
                        parts.append(token)
                        yield {"event": "token", "data": {"text": token}}
                except Exception as exc:
                    error = getattr(exc, "code", type(exc).__name__)
                    logger.warning("llm_stream_failed", extra={"extra_fields": {"error": error}})
                if error is None and prepared.get("scope") == "mixed":
                    parts.append("\n\n" + REFUSAL_OUT_OF_SCOPE)
                    yield {"event": "token", "data": {"text": "\n\n" + REFUSAL_OUT_OF_SCOPE}}
        finally:
            # Runs on normal completion and on client disconnect, so a partially
            # streamed answer is never left in STREAMING state indefinitely.
            text = "".join(parts)
            latency_ms = int((datetime.now(tz=UTC) - started).total_seconds() * 1000)
            final_error = error or (None if text else "stream_interrupted")
            if final_error:
                response_status = "GENERATION_FAILED"
            elif direct is not None:
                response_status = prepared.get("response_status", "ABSTAINED_MISSING_EVIDENCE")
            else:
                sufficient = bool(retrieval.relevant_count > 0)
                citation_ids = [str(c.chunk_id) for c in retrieval.chunks]
                abstained_in_text = "couldn't find this information" in text.lower()
                if sufficient and retrieval.chunks and not abstained_in_text:
                    response_status = "ANSWERED_WITH_EVIDENCE"
                elif sufficient and (not retrieval.chunks or "couldn't find this information" in text.lower()):
                    response_status = "CITATION_VALIDATION_FAILED"
                elif retrieval.permitted_count > 0 and retrieval.relevant_count == 0:
                    response_status = "CONTEXT_INSUFFICIENT"
                else:
                    response_status = "ABSTAINED_MISSING_EVIDENCE"
            self.finalize_turn(
                session,
                subject=subject,
                assistant_message_id=prepared["assistant_message_id"],
                retrieval_event_id=retrieval.retrieval_event_id,
                text=text,
                provider=provider,
                latency_ms=latency_ms,
                first_token_ms=first_token_ms,
                citations=[] if direct is not None else retrieval.chunks,
                error=final_error,
                prompt_version=prepared["prompt_version"],
                request_id=prepared.get("request_id"),
                response_status=response_status,
                prompt_hash=prepared.get("prompt_hash"),
                retrieval=retrieval,
            )
            session.commit()
            finalized = True
        if not finalized:  # pragma: no cover - defensive
            return

        if error:
            yield {"event": "error", "data": {"code": error, "message": "Answer generation failed."}}
            return
        yield {
            "event": "done",
            "data": {
                "assistant_message_id": str(prepared["assistant_message_id"]),
                "latency_ms": latency_ms,
                "first_token_ms": first_token_ms,
                "citations": citation_payload,
            },
        }

    def finalize_turn(
        self,
        session: Session,
        *,
        subject: AccessSubject,
        assistant_message_id: uuid.UUID,
        retrieval_event_id: uuid.UUID,
        text: str,
        provider: LLMProvider,
        latency_ms: int,
        first_token_ms: int | None,
        citations: list[RetrievedChunk],
        error: str | None,
        prompt_version: str,
        request_id: str | None = None,
        response_status: str = "ANSWERED_WITH_EVIDENCE",
        prompt_hash: str | None = None,
        retrieval: Any = None,
    ) -> None:
        message = session.execute(
            select(Message).where(
                Message.id == assistant_message_id, Message.tenant_id == subject.tenant_id
            )
        ).scalar_one_or_none()
        if message is None:
            return
        message.content = text
        message.status = "FAILED" if error else "COMPLETED"
        message.provider = provider.name
        message.model = provider.model
        message.latency_ms = latency_ms
        message.error_code = error
        message.prompt_version = prompt_version

        if not error:
            for rank, chunk in enumerate(citations, start=1):
                session.add(
                    MessageCitation(
                        tenant_id=subject.tenant_id,
                        message_id=message.id,
                        document_id=chunk.document_id,
                        chunk_id=chunk.chunk_id,
                        document_version=chunk.document_version,
                        rank=rank,
                        similarity=chunk.similarity,
                        quote=chunk.content[:400],
                    )
                )
        citation_chunk_ids = [str(chunk.chunk_id) for chunk in citations]
        context_chunk_ids = [str(c.chunk_id) for c in (getattr(retrieval, "chunks", []) or [])]
        citation_validation_status = "VALID" if (not error and citation_chunk_ids and set(citation_chunk_ids).issubset(set(context_chunk_ids))) else ("NOT_APPLICABLE" if (not citations) else "INVALID")
        if error:
            citation_validation_status = "NOT_RUN"
        validation_failure_reason = None
        if response_status == "CITATION_VALIDATION_FAILED":
            validation_failure_reason = "generated_answer_not_supported_by_retrieved_evidence"
        if error:
            validation_failure_reason = error

        # Stage E: generation completed.
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="GENERATION_COMPLETED",
            actor_user_id=subject.user_id,
            resource_type="message",
            resource_id=message.id,
            decision="ALLOW" if not error else "NONE",
            policy_version=subject.policy_version,
            metadata={
                "request_id": request_id,
                "retrieval_event_id": str(retrieval_event_id),
                "provider": provider.name,
                "model": provider.model,
                "prompt_version": prompt_version,
                "prompt_hash": prompt_hash,
                "generation_duration_ms": latency_ms,
                "first_token_latency_ms": first_token_ms,
                "token_usage": {},
                "response_outcome": response_status,
            },
        )
        # Stage F: response validated.
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="RESPONSE_VALIDATED",
            actor_user_id=subject.user_id,
            resource_type="message",
            resource_id=message.id,
            decision="ALLOW" if citation_validation_status in {"VALID", "NOT_APPLICABLE"} else "NONE",
            policy_version=subject.policy_version,
            metadata={
                "request_id": request_id,
                "citation_validation_status": citation_validation_status,
                "supported_claim_assessment": "supported" if citation_validation_status == "VALID" else "not_applicable_or_unsupported",
                "response_status": response_status,
                "validation_failure_reason": validation_failure_reason,
                "citation_count": len(citations),
            },
        )
        # Stage G: response delivered.
        record_audit(
            session,
            tenant_id=subject.tenant_id,
            action="RESPONSE_DELIVERED",
            actor_user_id=subject.user_id,
            resource_type="message",
            resource_id=message.id,
            decision="ALLOW" if not error else "NONE",
            policy_version=subject.policy_version,
            metadata={
                "request_id": request_id,
                "conversation_id": str(message.conversation_id),
                "message_id": str(message.id),
                "final_response_status": response_status,
                "citation_count": len(citations),
                "citation_chunk_ids": citation_chunk_ids,
            },
        )
        trace = build_trace_payload(
            request_id=request_id or get_request_id(),
            tenant_id=str(subject.tenant_id),
            user_id=str(subject.user_id),
            provider=provider.name,
            model=provider.model,
            prompt_version=prompt_version,
            retrieval_ms=0,
            generation_ms=latency_ms,
            chunk_ids=[str(chunk.chunk_id) for chunk in citations],
            token_usage={},
            scores=None,
            error=error,
        )
        record_chat_trace(trace)


_service: ChatService | None = None


def get_chat_service() -> ChatService:
    global _service
    if _service is None:
        _service = ChatService()
    return _service
