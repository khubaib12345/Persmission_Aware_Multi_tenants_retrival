"""Central authorization policy service.

The policy engine is the single source of truth for "may this subject access
this document". It is called:

* to build the SQL authorization predicate for vector search,
* to re-verify every candidate document before context assembly,
* to authorize citation/document downloads,
* to power the admin permission simulator.

Deny rules always win. Classification permissions are an additional gate on top
of the document ACL, so removing a role's classification permission immediately
denies access even if the document still lists that role.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import PermissionDenied
from app.models.documents import Document, DocumentAccessPolicy
from app.models.identity import (
    Group,
    GroupMembership,
    Role,
    RolePermission,
    TenantMembership,
    User,
    UserRole,
)

CLASSIFICATION_PERMISSION = {
    "PUBLIC_INTERNAL": "documents.read",
    "INTERNAL": "documents.read",
    "CONFIDENTIAL": "documents.read.confidential",
    "RESTRICTED": "documents.read.restricted",
    "SECRET": "documents.read.secret",
}


@dataclass
class AccessSubject:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    display_name: str
    status: str
    membership_status: str
    department: str | None
    roles: list[str] = field(default_factory=list)
    role_ids: list[uuid.UUID] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    group_ids: list[uuid.UUID] = field(default_factory=list)
    permissions: set[str] = field(default_factory=set)
    permission_version: int = 1
    policy_version: str = "policy-v0"

    @property
    def is_active(self) -> bool:
        return self.status == "ACTIVE" and self.membership_status == "ACTIVE"


@dataclass(frozen=True)
class AccessDecision:
    allowed: bool
    reason: str
    policy_version: str

    def __bool__(self) -> bool:
        return self.allowed


def _digest(parts: list[str]) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def load_subject(session: Session, *, user_id: uuid.UUID, tenant_id: uuid.UUID) -> AccessSubject:
    """Load the verified subject's effective access from trusted server state."""
    user = session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        raise PermissionDenied("Unknown user.")

    membership = session.execute(
        select(TenantMembership).where(
            TenantMembership.user_id == user_id,
            TenantMembership.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise PermissionDenied("You are not a member of this organization.")

    now = datetime.now(tz=UTC)
    role_rows = session.execute(
        select(Role.id, Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(
            UserRole.user_id == user_id,
            UserRole.tenant_id == tenant_id,
            Role.tenant_id == tenant_id,
        )
        .where((UserRole.expires_at.is_(None)) | (UserRole.expires_at > now))
    ).all()
    role_ids = [row.id for row in role_rows]
    role_names = sorted({row.name for row in role_rows})

    permissions: set[str] = set()
    if role_ids:
        permissions = {
            row[0]
            for row in session.execute(
                select(RolePermission.permission_code).where(RolePermission.role_id.in_(role_ids))
            ).all()
        }

    group_rows = session.execute(
        select(Group.id, Group.name)
        .join(GroupMembership, GroupMembership.group_id == Group.id)
        .where(
            GroupMembership.user_id == user_id,
            GroupMembership.tenant_id == tenant_id,
            Group.tenant_id == tenant_id,
        )
        .where((GroupMembership.expires_at.is_(None)) | (GroupMembership.expires_at > now))
    ).all()
    group_names = sorted({row.name for row in group_rows})

    policy_version = f"policy-{_digest([str(tenant_id), str(user_id), str(membership.permission_version), ','.join(role_names), ','.join(group_names), str(user.status), membership.status])}"

    return AccessSubject(
        user_id=user_id,
        tenant_id=tenant_id,
        email=user.email,
        display_name=user.display_name,
        status=user.status,
        membership_status=membership.status,
        department=membership.department,
        roles=role_names,
        role_ids=role_ids,
        groups=group_names,
        group_ids=[row.id for row in group_rows],
        permissions=permissions,
        permission_version=membership.permission_version,
        policy_version=policy_version,
    )


def has_permission(subject: AccessSubject, code: str) -> bool:
    return code in subject.permissions


def require_permission(subject: AccessSubject, code: str) -> None:
    if not subject.is_active:
        raise PermissionDenied("Your account is not active in this organization.")
    if code not in subject.permissions:
        raise PermissionDenied(f"Missing required permission: {code}")


def evaluate_document(
    subject: AccessSubject,
    document: Document,
    policy: DocumentAccessPolicy | None,
) -> AccessDecision:
    """Return the authoritative decision for one document."""
    version = policy.policy_version if policy else "policy-none"

    if not subject.is_active:
        return AccessDecision(False, "subject_inactive", version)
    if document.tenant_id != subject.tenant_id:
        return AccessDecision(False, "cross_tenant", version)
    if document.deleted_at is not None:
        return AccessDecision(False, "document_deleted", version)
    if document.status != "ACTIVE":
        return AccessDecision(False, "document_not_active", version)
    if policy is None:
        return AccessDecision(False, "no_access_policy", version)

    now = datetime.now(tz=UTC)
    if policy.effective_from and policy.effective_from > now:
        return AccessDecision(False, "policy_not_effective", version)
    if policy.expires_at and policy.expires_at <= now:
        return AccessDecision(False, "policy_expired", version)

    # Deny rules take precedence.
    if subject.user_id in set(policy.denied_user_ids or []):
        return AccessDecision(False, "user_explicitly_denied", version)
    if set(subject.roles) & set(policy.denied_roles or []):
        return AccessDecision(False, "role_explicitly_denied", version)

    required_permission = CLASSIFICATION_PERMISSION.get(document.classification)
    if required_permission and required_permission not in subject.permissions:
        return AccessDecision(False, f"missing_classification_permission:{required_permission}", version)

    allowed_roles = set(policy.allowed_roles or [])
    allowed_groups = set(policy.allowed_groups or [])
    allowed_departments = set(policy.allowed_departments or [])
    allowed_users = set(policy.allowed_user_ids or [])

    if policy.requires_explicit_grant:
        if subject.user_id in allowed_users:
            return AccessDecision(True, "explicit_user_grant", version)
        return AccessDecision(False, "explicit_grant_required", version)

    if subject.user_id in allowed_users:
        return AccessDecision(True, "explicit_user_grant", version)
    if set(subject.roles) & allowed_roles:
        return AccessDecision(True, "role_grant", version)
    if set(subject.groups) & allowed_groups:
        return AccessDecision(True, "group_grant", version)
    if subject.department and subject.department in allowed_departments:
        return AccessDecision(True, "department_grant", version)

    return AccessDecision(False, "no_matching_grant", version)


def sql_authorization_predicate(subject: AccessSubject) -> tuple[str, dict[str, object]]:
    """SQL predicate mirroring :func:`evaluate_document`.

    Used inside the vector search query so unauthorized chunks are never
    candidates at all. The policy service re-checks the survivors.
    """
    params: dict[str, object] = {
        "subject_user_id": subject.user_id,
        "subject_roles": subject.roles or [""],
        "subject_groups": subject.groups or [""],
        "subject_department": subject.department or "",
        "subject_active": subject.is_active,
    }
    predicate = """
        :subject_active = true
        AND NOT (:subject_user_id = ANY(p.denied_user_ids))
        AND NOT (p.denied_roles && CAST(:subject_roles AS varchar[]))
        AND (p.effective_from IS NULL OR p.effective_from <= now())
        AND (p.expires_at IS NULL OR p.expires_at > now())
        AND (
            p.requires_explicit_grant = false
            AND (
                :subject_user_id = ANY(p.allowed_user_ids)
                OR p.allowed_roles && CAST(:subject_roles AS varchar[])
                OR p.allowed_groups && CAST(:subject_groups AS varchar[])
                OR (:subject_department <> '' AND :subject_department = ANY(p.allowed_departments))
            )
            OR (:subject_user_id = ANY(p.allowed_user_ids))
        )
        AND (
            d.classification NOT IN ('CONFIDENTIAL','RESTRICTED','SECRET')
            OR (
                (d.classification <> 'CONFIDENTIAL' OR 'documents.read.confidential' = ANY(CAST(:subject_permissions AS varchar[])))
                AND (d.classification <> 'RESTRICTED' OR 'documents.read.restricted' = ANY(CAST(:subject_permissions AS varchar[])))
                AND (d.classification <> 'SECRET' OR 'documents.read.secret' = ANY(CAST(:subject_permissions AS varchar[])))
            )
        )
    """
    params["subject_permissions"] = sorted(subject.permissions) or [""]
    return predicate, params


def bump_permission_version(session: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
    membership = session.execute(
        select(TenantMembership)
        .where(TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if membership is None:
        return 0
    membership.permission_version += 1
    return membership.permission_version
