"""Versioned API router aggregation."""

from fastapi import APIRouter

from app.api.routes import (
    access,
    audit,
    auth,
    chat,
    dev,
    documents,
    evaluations,
    health,
    ingestion,
    overview,
    prompts,
    retrieval,
    tenants,
    users,
)
from app.core.config import get_settings

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(tenants.router)
api_router.include_router(overview.router)
api_router.include_router(users.router)
api_router.include_router(documents.router)
api_router.include_router(ingestion.router)
api_router.include_router(retrieval.router)
api_router.include_router(chat.router)
api_router.include_router(access.router)
api_router.include_router(audit.router)
api_router.include_router(evaluations.router)
api_router.include_router(prompts.router)
api_router.include_router(health.router)

# The developer testing lab is compiled out of the route table entirely unless it
# is explicitly enabled for a non-production development-auth process.
if get_settings().dev_testing_available:
    api_router.include_router(dev.router)
