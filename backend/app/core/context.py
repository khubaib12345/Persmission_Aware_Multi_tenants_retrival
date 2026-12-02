"""Per-request correlation context."""

from __future__ import annotations

import contextvars
import uuid

_request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")
_correlation_id: contextvars.ContextVar[str] = contextvars.ContextVar("correlation_id", default="")


def new_request_id() -> str:
    return f"req_{uuid.uuid4().hex}"


def set_request_context(request_id: str | None = None, correlation_id: str | None = None) -> str:
    rid = request_id or new_request_id()
    _request_id.set(rid)
    if correlation_id:
        _correlation_id.set(correlation_id)
    return rid


def get_request_id() -> str:
    return _request_id.get() or new_request_id()


def get_correlation_id() -> str:
    return _correlation_id.get() or get_request_id()
