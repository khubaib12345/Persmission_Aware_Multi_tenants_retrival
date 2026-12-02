"""Optional Langfuse tracing with data minimisation."""

from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger, redact

logger = get_logger(__name__)

try:  # optional dependency
    from langfuse import Langfuse  # type: ignore
except Exception:  # pragma: no cover
    Langfuse = None  # type: ignore


_client: Any | None = None
_init_error: str | None = None


def _get_client() -> Any | None:
    global _client, _init_error
    settings = get_settings()
    if not settings.langfuse_enabled:
        return None
    if _client is not None:
        return _client
    if Langfuse is None:
        _init_error = "langfuse package is not installed"
        return None
    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        _init_error = "LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY not set"
        return None
    try:
        _client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
        )
        return _client
    except Exception as exc:  # pragma: no cover
        _init_error = f"{type(exc).__name__}"
        logger.warning("langfuse_init_failed: %s", _init_error)
        return None


def build_trace_payload(
    *,
    request_id: str,
    tenant_id: str,
    user_id: str,
    provider: str,
    model: str,
    prompt_version: str,
    retrieval_ms: int,
    generation_ms: int,
    chunk_ids: list[str],
    token_usage: dict[str, Any] | None,
    scores: dict[str, float] | None,
    error: str | None,
) -> dict[str, Any]:
    """Trace metadata deliberately excludes prompts, questions and document text."""
    payload = {
        "request_id": request_id,
        "tenant_ref": tenant_id,
        "user_ref": user_id,
        "provider": provider,
        "model": model,
        "prompt_version": prompt_version,
        "retrieval_duration_ms": retrieval_ms,
        "generation_duration_ms": generation_ms,
        "total_duration_ms": retrieval_ms + generation_ms,
        "chunk_refs": chunk_ids,
        "token_usage": token_usage or {},
        "scores": scores or {},
        "error": error,
        "content_redacted": True,
    }
    return redact(payload)


def record_chat_trace(payload: dict[str, Any]) -> dict[str, Any]:
    client = _get_client()
    if client is None:
        return {"recorded": False, "reason": _init_error or "langfuse disabled"}
    try:
        event = client.create_event(
            name="rag_chat",
            metadata=payload,
            input={"redacted": True},
            output={"redacted": True},
        )
        return {"recorded": True, "event_id": getattr(event, "id", None)}
    except Exception as exc:  # pragma: no cover
        logger.warning("langfuse_trace_failed: %s", type(exc).__name__)
        return {"recorded": False, "reason": type(exc).__name__}


def langfuse_health() -> dict[str, Any]:
    settings = get_settings()
    if not settings.langfuse_enabled:
        return {"status": "disabled", "configured": False}
    client = _get_client()
    if client is None:
        return {"status": "misconfigured", "configured": False, "reason": _init_error}
    return {
        "status": "configured",
        "configured": True,
        "host": settings.langfuse_host,
        "content_redaction": "prompts and document text are never transmitted",
    }
