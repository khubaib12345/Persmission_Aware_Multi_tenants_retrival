"""Typed application errors. Internal details never reach API clients."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code: int = 500
    code: str = "internal_error"
    message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.status_code = status_code or self.status_code
        self.details = details or {}
        super().__init__(self.message)

    def to_payload(self, request_id: str | None = None) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
                "request_id": request_id,
            }
        }


class AuthenticationError(AppError):
    status_code = 401
    code = "authentication_required"
    message = "A valid access token is required."


class PermissionDenied(AppError):
    status_code = 403
    code = "permission_denied"
    message = "You do not have permission to perform this action."


class NotFound(AppError):
    status_code = 404
    code = "not_found"
    message = "The requested resource was not found."


class ValidationProblem(AppError):
    status_code = 422
    code = "validation_error"
    message = "The request is invalid."


class Conflict(AppError):
    status_code = 409
    code = "conflict"
    message = "The request conflicts with the current state."


class PayloadTooLarge(AppError):
    status_code = 413
    code = "payload_too_large"
    message = "The uploaded file exceeds the configured limit."


class UnsupportedMediaType(AppError):
    status_code = 415
    code = "unsupported_media_type"
    message = "The uploaded file type is not supported."


class ServiceUnavailable(AppError):
    status_code = 503
    code = "service_unavailable"
    message = "A required service is not configured or unavailable."


class LLMNotConfigured(ServiceUnavailable):
    code = "llm_not_configured"
    message = (
        "No LLM provider is configured. Set LLM_PROVIDER (ollama / openai_compatible) "
        "and restart the backend."
    )


class RateLimited(AppError):
    status_code = 429
    code = "rate_limited"
    message = "Too many requests. Please retry shortly."
