"""Schemas for the developer-only testing API (never registered in production)."""

from __future__ import annotations

import uuid

from typing import Literal

from pydantic import BaseModel, Field


class DevSessionResponse(BaseModel):
    enabled: bool
    environment: str
    auth_mode: str
    tester: dict
    identity_allowlist: list[str]
    tenant_count: int
    warnings: list[str] = Field(default_factory=list)


class DevImpersonateRequest(BaseModel):
    user_id: uuid.UUID
    reason: str = Field(default="manual developer walkthrough", max_length=200)


class DevImpersonateResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    mode: str = "dev"
    user: dict
    memberships: list[dict]
    audit_recorded: bool


class DevPermissionCheckRequest(BaseModel):
    user_id: uuid.UUID
    document_id: uuid.UUID


class DevResetRequest(BaseModel):
    confirm: bool = False
    tenant_ids: list[uuid.UUID] | None = None
    include_application_audit: bool = False


class DevRestoreRequest(BaseModel):
    confirm: bool = False


class DevManualExecutionRequest(BaseModel):
    """A result the tester recorded after actually running a catalog case."""

    case_id: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    category: str = Field(min_length=2, max_length=80)
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"] = "HIGH"
    status: Literal["PASS", "FAIL", "BLOCKED", "NEEDS_INVESTIGATION"]
    evidence_ref: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)
    confirm: bool = False
