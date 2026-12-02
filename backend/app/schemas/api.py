"""Pydantic request/response contracts for the public API."""

from __future__ import annotations

import uuid
from datetime import datetime
import re
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

_EMAIL_RE = re.compile(r"^[a-z0-9!#$%&'*+/=?^_`{|}~.-]+@[a-z0-9.-]+\.[a-z]{2,}$")


def _validate_email(value: str) -> str:
    """Accept reserved/special-use domains used by the supplied synthetic identities.

    Pydantic's EmailStr rejects ``*.example.test`` because it is a special-use TLD.
    The dataset's 160 identities all use it, so validation here is deliberately
    about shape and length (the address is only ever used for an exact-match
    lookup against trusted identity rows), not public deliverability.
    """
    normalised = value.strip().lower()
    if len(normalised) > 320 or not _EMAIL_RE.match(normalised):
        raise ValueError("value is not a valid email address")
    return normalised


InternalEmail = Annotated[str, AfterValidator(_validate_email)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth -------------------------------------------------------------------
class DevLoginRequest(BaseModel):
    email: InternalEmail


class DevLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    mode: str = "dev"


class TenantSummary(ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    industry: str | None = None
    status: str
    department: str | None = None
    roles: list[str] = Field(default_factory=list)


class UserSummary(ORMModel):
    id: uuid.UUID
    email: str
    display_name: str
    status: str
    external_ref: str | None = None
    is_platform_admin: bool = False
    last_login_at: datetime | None = None


class MeResponse(BaseModel):
    user: UserSummary
    memberships: list[TenantSummary]
    permissions: list[str] = Field(default_factory=list)
    policy_version: str | None = None
    auth_mode: str
    current_tenant: TenantSummary | None = None


class SessionResponse(BaseModel):
    authenticated: bool
    auth_mode: str
    subject: str
    issued_at: int | None = None
    expires_at: int | None = None
    tenant_id: uuid.UUID | None = None


# --- Tenants ----------------------------------------------------------------
class TenantCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,118}$")
    industry: str | None = Field(default=None, max_length=120)
    region: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    admin_email: InternalEmail | None = None


class TenantDetail(ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    industry: str | None
    region: str | None
    status: str
    description: str | None
    settings: dict[str, Any]
    created_at: datetime


class TenantUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    industry: str | None = Field(default=None, max_length=120)
    region: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    settings: dict[str, Any] | None = None


# --- Users / roles / groups -------------------------------------------------
class UserCreate(BaseModel):
    email: InternalEmail
    display_name: str = Field(min_length=1, max_length=200)
    department: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=160)
    role_names: list[str] = Field(default_factory=list)
    group_names: list[str] = Field(default_factory=list)


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    department: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=160)


class UserDetail(UserSummary):
    tenant_id: uuid.UUID | None = None
    department: str | None = None
    title: str | None = None
    membership_status: str | None = None
    roles: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    permission_version: int | None = None


class RoleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80, pattern=r"^[A-Z][A-Z0-9_]*$")
    description: str | None = Field(default=None, max_length=500)
    permission_codes: list[str] = Field(default_factory=list)


class RoleUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=500)
    permission_codes: list[str] | None = None


class RoleResponse(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    is_system: bool
    permissions: list[str] = Field(default_factory=list)


class PermissionResponse(ORMModel):
    code: str
    description: str
    category: str


class UserRolesUpdate(BaseModel):
    role_names: list[str] = Field(default_factory=list)


class UserGroupsUpdate(BaseModel):
    group_names: list[str] = Field(default_factory=list)


class GroupCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class GroupResponse(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    external_ref: str | None
    member_count: int = 0


class GroupMemberAdd(BaseModel):
    user_id: uuid.UUID
    expires_at: datetime | None = None


# --- Documents --------------------------------------------------------------
class DocumentSummary(ORMModel):
    id: uuid.UUID
    title: str
    document_type: str
    department: str
    classification: str
    status: str
    index_status: str
    file_name: str
    mime_type: str
    size_bytes: int
    chunk_count: int
    current_version: int
    owner_user_id: uuid.UUID | None = None
    external_ref: str | None = None
    created_at: datetime
    updated_at: datetime
    can_read: bool = True


class DocumentDetail(DocumentSummary):
    checksum_sha256: str
    metadata_json: dict[str, Any]
    access_policy: dict[str, Any] | None = None
    ingestion_job: dict[str, Any] | None = None


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=400)
    department: str | None = Field(default=None, max_length=120)
    document_type: str | None = Field(default=None, max_length=60)


class AccessPolicyPayload(BaseModel):
    classification: Literal["PUBLIC_INTERNAL", "INTERNAL", "CONFIDENTIAL", "RESTRICTED", "SECRET"]
    allowed_roles: list[str] = Field(default_factory=list)
    allowed_groups: list[str] = Field(default_factory=list)
    allowed_departments: list[str] = Field(default_factory=list)
    allowed_user_ids: list[uuid.UUID] = Field(default_factory=list)
    denied_user_ids: list[uuid.UUID] = Field(default_factory=list)
    denied_roles: list[str] = Field(default_factory=list)
    requires_explicit_grant: bool = False
    expires_at: datetime | None = None


class AccessPolicyResponse(AccessPolicyPayload):
    document_id: uuid.UUID
    version: int
    policy_version: str
    updated_at: datetime


class ChunkResponse(BaseModel):
    id: uuid.UUID
    chunk_index: int
    section_title: str | None
    token_count: int
    classification: str
    content: str
    has_embedding: bool
    embedding_model: str | None


class VersionResponse(ORMModel):
    id: uuid.UUID
    version: int
    checksum_sha256: str
    size_bytes: int
    change_note: str | None
    created_at: datetime


class IngestionJobResponse(ORMModel):
    id: uuid.UUID
    document_id: uuid.UUID
    status: str
    stage: str
    attempts: int
    chunk_count: int
    error_code: str | None
    error_message: str | None
    metrics: dict[str, Any]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AuthorizationCheckRequest(BaseModel):
    user_id: uuid.UUID
    document_id: uuid.UUID
    context: str = Field(default="SIMULATION", max_length=40)


class AuthorizationCheckResponse(BaseModel):
    allowed: bool
    reason: str
    policy_version: str
    document_id: uuid.UUID
    user_id: uuid.UUID
    effective_roles: list[str]
    effective_groups: list[str]
    department: str | None


# --- Retrieval --------------------------------------------------------------
class RetrievalRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int | None = Field(default=None, ge=1, le=50)
    similarity_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class RetrievalResultItem(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    section_title: str | None
    classification: str
    similarity: float
    content: str


class RetrievalResponse(BaseModel):
    event_id: uuid.UUID
    results: list[RetrievalResultItem]
    candidate_count: int
    permitted_count: int
    denied_count: int
    duration_ms: int
    embedding_model: str
    policy_version: str


class RetrievalEventResponse(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID
    request_id: str
    query_text: str
    policy_version: str
    embedding_model: str
    top_k: int
    candidate_count: int
    permitted_count: int
    denied_count: int
    permitted_document_ids: dict[str, Any]
    denied_document_ids: dict[str, Any]
    filters: dict[str, Any]
    duration_ms: int
    similarity_threshold: float
    cache_hit: bool
    created_at: datetime


# --- Chat -------------------------------------------------------------------
class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=300)


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=300)


class ConversationResponse(ORMModel):
    id: uuid.UUID
    title: str
    status: str
    message_count: int
    created_at: datetime
    updated_at: datetime
    last_message_at: datetime | None


class MessageResponse(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    status: str
    provider: str | None
    model: str | None
    prompt_version: str | None
    latency_ms: int | None
    error_code: str | None
    created_at: datetime


class ConversationDetail(ConversationResponse):
    messages: list[MessageResponse] = Field(default_factory=list)


class ChatMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    top_k: int | None = Field(default=None, ge=1, le=20)


class CitationResponse(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    chunk_id: uuid.UUID | None
    title: str
    file_name: str | None
    classification: str | None
    document_version: int
    similarity: float | None
    quote: str | None
    accessible: bool
    denied_reason: str | None


# --- Audit ------------------------------------------------------------------
class AuditEventResponse(ORMModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    actor_user_id: uuid.UUID | None
    request_id: str
    correlation_id: str
    action: str
    resource_type: str | None
    resource_id: str | None
    decision: str
    policy_version: str | None
    reason: str | None
    origin: str
    ip_address: str | None
    user_agent: str | None
    actor_display_name: str | None = None
    actor_email: str | None = None
    actor_status: str | None = None
    actor_department: str | None = None
    actor_roles: list[str] = Field(default_factory=list)
    actor_groups: list[str] = Field(default_factory=list)
    actor_membership_status: str | None = None
    resource_title: str | None = None
    resource_classification: str | None = None
    resource_version: int | None = None
    resource_chunk_ids: list[str] = Field(default_factory=list)
    metadata_json: dict[str, Any]
    created_at: datetime


class SecuritySummary(BaseModel):
    window_hours: int
    total_events: int
    denials: int
    cross_tenant_attempts: int
    auth_failures: int
    permission_changes: int
    suspended_user_events: int
    top_denied_actions: list[dict[str, Any]]
    retrieval: dict[str, Any]
    metrics: dict[str, Any]


# --- Evaluation -------------------------------------------------------------
class EvaluationDatasetCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    kind: Literal["SECURITY", "SILVER", "GOLDEN"] = "SILVER"
    description: str | None = Field(default=None, max_length=1000)


class EvaluationDatasetResponse(ORMModel):
    id: uuid.UUID
    tenant_id: uuid.UUID | None
    name: str
    kind: str
    version: int
    description: str | None
    provenance: dict[str, Any]
    created_at: datetime
    case_count: int = 0


class EvaluationCaseCreate(BaseModel):
    case_ref: str = Field(min_length=1, max_length=80)
    question: str = Field(min_length=3, max_length=4000)
    reference_answer: str | None = Field(default=None, max_length=8000)
    expected_document_ids: list[str] = Field(default_factory=list)
    expected_decision: Literal["ALLOW", "DENY"] | None = None
    actor_external_ref: str | None = None
    tenant_slug: str | None = None
    scenario: str | None = None
    validation_status: Literal["UNAPPROVED", "APPROVED", "REJECTED"] = "UNAPPROVED"


class EvaluationCaseResponse(ORMModel):
    id: uuid.UUID
    case_ref: str
    question: str
    reference_answer: str | None
    expected_document_ids: list[str]
    expected_decision: str | None
    scenario: str | None
    validation_status: str
    provenance: dict[str, Any]


class EvaluationRunCreate(BaseModel):
    dataset_id: uuid.UUID
    run_type: Literal["RETRIEVAL", "SECURITY"] | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    limit: int | None = Field(default=None, ge=1, le=2000)


class EvaluationRunResponse(ORMModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    tenant_id: uuid.UUID
    status: str
    run_type: str
    config: dict[str, Any]
    metrics: dict[str, Any]
    gate_status: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class EvaluationResultResponse(ORMModel):
    id: uuid.UUID
    case_ref: str
    passed: bool
    metrics: dict[str, Any]
    details: dict[str, Any]
    latency_ms: int | None


# --- Health -----------------------------------------------------------------
class HealthResponse(BaseModel):
    status: str
    app: str
    environment: str
    version: str
    timestamp: datetime


class Paginated(BaseModel):
    items: list[Any]
    total: int
    limit: int
    offset: int
