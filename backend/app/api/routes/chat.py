"""Conversations and streaming RAG chat."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse

from app.api.deps import RequestContext, rate_limit, require_tenant, requires
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.db.session import scoped_session
from app.schemas.api import (
    ChatMessageRequest,
    CitationResponse,
    ConversationCreate,
    ConversationDetail,
    ConversationRename,
    ConversationResponse,
    MessageResponse,
)
from app.services.chat import get_chat_service
from app.services.llm import LLMNotConfigured, get_llm_provider

router = APIRouter(prefix="/chat", tags=["chat"])
logger = get_logger(__name__)
settings = get_settings()


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/conversations", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: ConversationCreate,
    context: RequestContext = Depends(requires("documents.read")),
) -> ConversationResponse:
    assert context.subject is not None
    conversation = get_chat_service().create_conversation(
        context.session, subject=context.subject, title=payload.title
    )
    return ConversationResponse.model_validate(conversation)


@router.get("/conversations", response_model=list[ConversationResponse])
def list_conversations(
    search: str | None = Query(default=None, max_length=100),
    context: RequestContext = Depends(requires("documents.read")),
) -> list[ConversationResponse]:
    assert context.subject is not None
    rows = get_chat_service().list_conversations(context.session, subject=context.subject, search=search)
    return [ConversationResponse.model_validate(row) for row in rows]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> ConversationDetail:
    assert context.subject is not None
    service = get_chat_service()
    conversation = service.get_conversation(
        context.session, subject=context.subject, conversation_id=conversation_id
    )
    messages = service.list_messages(
        context.session, subject=context.subject, conversation_id=conversation_id
    )
    detail = ConversationDetail.model_validate(conversation)
    detail.messages = [MessageResponse.model_validate(message) for message in messages]
    return detail


@router.patch("/conversations/{conversation_id}", response_model=ConversationResponse)
def rename_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationRename,
    context: RequestContext = Depends(require_tenant),
) -> ConversationResponse:
    assert context.subject is not None
    conversation = get_chat_service().rename(
        context.session, subject=context.subject, conversation_id=conversation_id, title=payload.title
    )
    return ConversationResponse.model_validate(conversation)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
):
    assert context.subject is not None
    get_chat_service().delete(
        context.session, subject=context.subject, conversation_id=conversation_id
    )
    return None


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageResponse])
def list_messages(
    conversation_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> list[MessageResponse]:
    assert context.subject is not None
    rows = get_chat_service().list_messages(
        context.session, subject=context.subject, conversation_id=conversation_id
    )
    return [MessageResponse.model_validate(row) for row in rows]


@router.post(
    "/conversations/{conversation_id}/messages",
    dependencies=[Depends(rate_limit("chat", settings.chat_rate_limit_per_minute))],
)
async def send_message(
    conversation_id: uuid.UUID,
    payload: ChatMessageRequest,
    context: RequestContext = Depends(requires("documents.read")),
):
    """Stream an answer over Server-Sent Events.

    The LLM is resolved before streaming starts so an unconfigured deployment
    returns HTTP 503 with guidance instead of a half-open stream.
    """
    assert context.subject is not None
    provider = await get_llm_provider()
    service = get_chat_service()
    # Fail fast (and before streaming) if the conversation is not this user's.
    service.get_conversation(
        context.session, subject=context.subject, conversation_id=conversation_id
    )

    subject = context.subject
    tenant_id = subject.tenant_id
    user_id = subject.user_id

    async def event_stream() -> AsyncIterator[str]:
        yield ": connected\n\n"
        try:
            with scoped_session(tenant_id=tenant_id, user_id=user_id) as session:
                async for event in service.stream_turn(
                    session,
                    subject=subject,
                    conversation_id=conversation_id,
                    content=payload.content,
                    provider=provider,
                    top_k=payload.top_k,
                ):
                    yield _sse(event["event"], event["data"])
        except AppError as exc:
            yield _sse("error", {"code": exc.code, "message": exc.message})
        except Exception as exc:  # pragma: no cover - stream guard
            logger.exception("chat_stream_failed")
            yield _sse(
                "error",
                {"code": "stream_failed", "message": f"Streaming failed ({type(exc).__name__})."},
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/messages/{message_id}/citations", response_model=list[CitationResponse])
def message_citations(
    message_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> list[CitationResponse]:
    assert context.subject is not None
    rows = get_chat_service().citations_for_message(
        context.session, subject=context.subject, message_id=message_id
    )
    return [CitationResponse(**row) for row in rows]
