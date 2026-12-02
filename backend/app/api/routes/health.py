"""Integration and dependency health, without exposing secrets."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import RequestContext, require_tenant, requires
from app.core.config import get_settings
from app.db.session import ENGINE
from app.services.embeddings import embedding_health
from app.services.llm import llm_health
from app.services.observability import langfuse_health
from app.services.retrieval import cache as retrieval_cache
from app.services.storage import get_storage
from sqlalchemy import text

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/integrations")
async def integrations(
    context: RequestContext = Depends(requires("audit.read")),
) -> dict:
    settings = get_settings()
    database: dict[str, object]
    try:
        with ENGINE.connect() as connection:
            version = connection.execute(text("SHOW server_version")).scalar_one()
            vector_version = connection.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ).scalar_one_or_none()
            runtime_role = connection.execute(text("SELECT current_user")).scalar_one()
            rls_tables = connection.execute(
                text(
                    """
                    SELECT count(*) FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relrowsecurity = true
                    """
                )
            ).scalar_one()
        database = {
            "status": "up",
            "server_version": version,
            "pgvector_version": vector_version,
            "runtime_role": runtime_role,
            "tables_with_rls": int(rls_tables),
        }
    except Exception as exc:
        database = {"status": "down", "error": type(exc).__name__}

    try:
        storage = get_storage().health()
    except Exception as exc:
        storage = {"status": "down", "error": type(exc).__name__}

    llm = await llm_health()
    embeddings = embedding_health()
    langfuse = langfuse_health()

    warnings: list[str] = []
    if embeddings.get("degraded"):
        warnings.append(
            "Embedding provider is a deterministic fallback; retrieval quality is lexical, not semantic. "
            "Install sentence-transformers and reindex to use MiniLM."
        )
    if llm.get("status") in {"not_configured", "down"}:
        warnings.append("No LLM provider is available; chat returns HTTP 503 with setup guidance.")
    if embeddings.get("degraded"):
        warnings.append("Reindex is required after switching embedding providers.")
    return {
        "auth": {
            "mode": settings.auth_mode,
            "dev_auth_enabled": settings.allow_dev_auth,
            "oidc_issuer_configured": bool(settings.oidc_issuer),
        },
        "database": database,
        "embeddings": embeddings,
        "llm": llm,
        "storage": storage,
        "langfuse": langfuse,
        "redis": {
            "status": "not_configured",
            "detail": "No Redis dependency is required for the current synchronous pipeline.",
        },
        "retrieval_cache": {
            "enabled": settings.retrieval_cache_ttl_seconds > 0,
            "ttl_seconds": settings.retrieval_cache_ttl_seconds,
            "scope": "cache keys include tenant, user, policy version and index version",
        },
        "warnings": warnings,
    }
