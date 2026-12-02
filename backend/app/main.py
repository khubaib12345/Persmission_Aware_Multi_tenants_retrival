"""FastAPI application entrypoint."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.context import new_request_id, set_request_context
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.db.session import ENGINE, assert_runtime_role_is_restricted, admin_transaction
from app.services.prompts import ensure_default_prompts
from app.services.metrics import record_request

logger = get_logger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings.validate_runtime()
    try:
        assert_runtime_role_is_restricted()
    except Exception as exc:
        # Fail closed: a superuser runtime role would bypass RLS.
        logger.error("startup_failed", extra={"extra_fields": {"reason": str(exc)[:200]}})
        raise
    # Idempotently install default prompt versions (admin role; prompt_versions has no RLS).
    try:
        with admin_transaction() as session:
            ensure_default_prompts(session)
            session.commit()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("prompt_seed_failed", extra={"extra_fields": {"reason": str(exc)[:200]}})

    logger.info(
        "application_started",
        extra={"extra_fields": {"environment": settings.environment, "auth_mode": settings.auth_mode}},
    )
    if settings.dev_testing_available:
        logger.warning(
            "dev_testing_enabled",
            extra={
                "extra_fields": {
                    "identities": sorted(settings.dev_testing_identity_emails),
                    "note": "developer testing API is mounted at /api/v1/dev",
                }
            },
        )
    yield
    logger.info("application_stopped")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("x-request-id") or new_request_id()
        correlation_id = request.headers.get("x-correlation-id") or request_id
        set_request_context(request_id, correlation_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration = (time.perf_counter() - started) * 1000
            record_request(
                method=request.method, path=request.url.path, status_code=500, duration_ms=duration
            )
            raise
        duration = (time.perf_counter() - started) * 1000
        record_request(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration,
        )
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Correlation-Id"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = response.headers.get("Cache-Control", "no-store")
        return response


app = FastAPI(
    title="SecureRAG Enterprise API",
    version="1.0.0",
    description=(
        "Permission-aware multi-tenant RAG platform. Authorization is enforced in SQL and in the "
        "policy service before any content reaches an LLM."
    ),
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,  # Bearer tokens only; no ambient cookie auth
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Tenant-Id", "X-Request-Id", "X-Correlation-Id"],
    expose_headers=["X-Request-Id", "X-Correlation-Id"],
)
app.add_middleware(RequestContextMiddleware)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or request.headers.get("x-request-id")
    headers = {"X-Request-Id": request_id} if request_id else None
    if exc.status_code >= 500:
        logger.error(
            "application_error",
            extra={"extra_fields": {"code": exc.code, "detail": str(exc)[:300]}},
        )
    return JSONResponse(
        status_code=exc.status_code, content=exc.to_payload(request_id), headers=headers
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {"loc": list(error.get("loc", [])), "msg": error.get("msg", "invalid"), "type": error.get("type")}
        for error in exc.errors()[:10]
    ]
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "The request is invalid.",
                "details": {"issues": errors},
                "request_id": getattr(request.state, "request_id", None),
            }
        },
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled_exception", extra={"extra_fields": {"path": request.url.path}})
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "code": "internal_error",
                "message": "An unexpected error occurred.",
                "details": {},
                "request_id": getattr(request.state, "request_id", None),
            }
        },
    )


@app.get("/api/v1/health", tags=["health"])
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
        "version": "1.0.0",
        # Non-sensitive: lets the sign-in screen state honestly whether
        # production (OIDC) authentication is actually configured here.
        "auth": {
            "mode": settings.auth_mode,
            "development_login_enabled": settings.allow_dev_auth and settings.auth_mode == "dev",
            "oidc_configured": bool(settings.oidc_issuer),
        },
        "timestamp": datetime.now(tz=UTC).isoformat(),
    }


@app.get("/api/v1/health/ready", tags=["health"])
async def readiness() -> JSONResponse:
    checks: dict[str, object] = {}
    ok = True
    try:
        with ENGINE.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["database"] = "up"
    except Exception as exc:
        checks["database"] = f"down:{type(exc).__name__}"
        ok = False
    status_code = 200 if ok else 503
    return JSONResponse(status_code=status_code, content={"status": "ready" if ok else "not_ready", "checks": checks})


app.include_router(api_router, prefix=settings.api_prefix)
