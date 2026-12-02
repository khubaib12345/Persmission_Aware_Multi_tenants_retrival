"""Prompt version management endpoints (administrators only)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_context, requires
from app.models.evaluation import PromptVersion
from app.services.prompts import (
    activate_prompt_version,
    create_prompt_version,
    get_prompt_version,
    list_prompt_versions,
    rollback_prompt_version,
    get_active_prompt_version,
)

router = APIRouter(prefix="/prompts", tags=["prompts"])


class PromptVersionResponse(BaseModel):
    id: uuid.UUID
    name: str
    version: str
    template: str
    variables: list[str]
    model_config_json: dict
    is_active: bool
    status: str
    author: str | None
    content_hash: str | None
    notes: str | None
    created_at: datetime
    activated_at: datetime | None
    activated_by: uuid.UUID | None

    model_config = {"from_attributes": True}


class CreatePromptVersionRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=40)
    template: str = Field(min_length=1)
    variables: list[str] = Field(default_factory=list)
    model_config_json: dict = Field(default_factory=dict)
    notes: str | None = None
    author: str | None = None


def _to_response(row: PromptVersion) -> PromptVersionResponse:
    return PromptVersionResponse.model_validate(row)


@router.get("/versions", response_model=list[PromptVersionResponse])
def list_versions(
    name: str | None = None,
    context=Depends(requires("tenant.manage")),
) -> list[PromptVersionResponse]:
    session = context.session
    rows = list_prompt_versions(session, name=name)
    return [_to_response(r) for r in rows]


@router.get("/versions/compare", response_model=dict)
def compare_versions(
    left: uuid.UUID,
    right: uuid.UUID,
    context=Depends(requires("tenant.manage")),
) -> dict:
    session = context.session
    a = get_prompt_version(session, left)
    b = get_prompt_version(session, right)
    if a is None or b is None:
        raise HTTPException(status_code=404, detail="Prompt version not found.")
    return {
        "left": _to_response(a).model_dump(),
        "right": _to_response(b).model_dump(),
        "content_identical": a.template == b.template,
        "hash_left": a.content_hash or hashlib.sha256(a.template.encode()).hexdigest(),
        "hash_right": b.content_hash or hashlib.sha256(b.template.encode()).hexdigest(),
    }



@router.get("/versions/{version_id}", response_model=PromptVersionResponse)
def get_version(
    version_id: uuid.UUID,
    context=Depends(requires("tenant.manage")),
) -> PromptVersionResponse:
    session = context.session
    row = get_prompt_version(session, version_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Prompt version not found.")
    return _to_response(row)


@router.post("/versions", response_model=PromptVersionResponse, status_code=201)
def create_version(
    payload: CreatePromptVersionRequest,
    context=Depends(requires("tenant.manage")),
) -> PromptVersionResponse:
    session = context.session
    try:
        row = create_prompt_version(
            session,
            name=payload.name,
            version=payload.version,
            template=payload.template,
            variables=payload.variables,
            model_config_json=payload.model_config_json,
            notes=payload.notes,
            author=payload.author or str(context.user.id),
        )
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    return _to_response(row)


@router.post("/versions/{version_id}/activate", response_model=PromptVersionResponse)
def activate_version(
    version_id: uuid.UUID,
    context=Depends(requires("tenant.manage")),
) -> PromptVersionResponse:
    session = context.session
    try:
        row = activate_prompt_version(session, version_id, activated_by=context.user.id)
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    return _to_response(row)


@router.post("/versions/{version_id}/rollback", response_model=PromptVersionResponse)
def rollback_version(
    version_id: uuid.UUID,
    context=Depends(requires("tenant.manage")),
) -> PromptVersionResponse:
    session = context.session
    try:
        row = rollback_prompt_version(session, version_id, activated_by=context.user.id)
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    return _to_response(row)


@router.get("/active", response_model=PromptVersionResponse | None)
def active_version(
    name: str = "rag_system",
    context=Depends(requires("tenant.manage")),
) -> PromptVersionResponse | None:
    session = context.session
    row = get_active_prompt_version(session, name)
    return _to_response(row) if row is not None else None
