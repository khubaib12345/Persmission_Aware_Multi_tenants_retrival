"""Tenant provisioning: permission catalogue, role templates and bootstrap."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Conflict
from app.models.identity import (
    Group,
    GroupMembership,
    Permission,
    Role,
    RolePermission,
    Tenant,
    TenantMembership,
    User,
    UserRole,
)

PERMISSIONS: list[tuple[str, str, str]] = [
    ("documents.read", "Read documents permitted by the document ACL", "documents"),
    ("documents.read.confidential", "Read CONFIDENTIAL documents", "documents"),
    ("documents.read.restricted", "Read RESTRICTED documents", "documents"),
    ("documents.read.secret", "Read SECRET documents", "documents"),
    ("documents.upload", "Upload documents", "documents"),
    ("documents.update", "Update documents and retry ingestion", "documents"),
    ("documents.delete", "Archive or delete documents", "documents"),
    ("documents.manage_access", "Manage document access policies", "documents"),
    ("users.read", "View users in the organization", "users"),
    ("users.manage", "Create, suspend and activate users", "users"),
    ("roles.manage", "Manage roles, permissions and group membership", "roles"),
    ("audit.read", "View audit and security events", "audit"),
    ("retrieval.inspect", "Inspect retrieval decisions and filters", "retrieval"),
    ("evaluations.read", "View evaluation datasets and runs", "evaluation"),
    ("evaluations.run", "Run evaluation suites", "evaluation"),
    ("tenant.manage", "Manage organization settings and memberships", "tenant"),
]

_BASE = {"documents.read"}

ROLE_TEMPLATES: dict[str, set[str]] = {
    "EMPLOYEE": _BASE | {"documents.read.confidential", "documents.upload"},
    "MANAGER": _BASE
    | {"documents.read.confidential", "documents.read.restricted", "documents.upload", "users.read"},
    "HR": _BASE
    | {"documents.read.confidential", "documents.read.restricted", "documents.upload", "documents.manage_access", "users.read", "users.manage"},
    "FINANCE": _BASE
    | {"documents.read.confidential", "documents.upload", "evaluations.read"},
    "ENGINEERING": _BASE | {"documents.read.confidential", "documents.upload", "retrieval.inspect"},
    "OPERATIONS": _BASE | {"documents.read.confidential", "documents.upload"},
    "COMPLIANCE": _BASE
    | {"documents.read.confidential", "documents.read.restricted", "documents.upload", "documents.manage_access", "audit.read", "retrieval.inspect", "users.read", "evaluations.read", "evaluations.run"},
    "LEGAL": _BASE
    | {"documents.read.confidential", "documents.read.restricted", "documents.upload", "documents.manage_access", "audit.read", "users.read"},
    "EXECUTIVE": _BASE
    | {"documents.read.confidential", "documents.read.restricted", "documents.upload", "audit.read", "retrieval.inspect", "users.read", "evaluations.read", "evaluations.run"},
    "TENANT_ADMIN": {
        "documents.read",
        "documents.read.confidential",
        "documents.read.restricted",
        "documents.upload",
        "documents.update",
        "documents.delete",
        "documents.manage_access",
        "users.read",
        "users.manage",
        "roles.manage",
        "audit.read",
        "retrieval.inspect",
        "evaluations.read",
        "evaluations.run",
        "tenant.manage",
    },
}

ROLE_DESCRIPTIONS = {
    "EMPLOYEE": "Individual contributor with baseline document access.",
    "MANAGER": "Team leader with visibility into restricted team documents.",
    "HR": "People team; manages HR document access and user lifecycle.",
    "FINANCE": "Finance team with access to finance-restricted documents.",
    "ENGINEERING": "Engineering team with retrieval inspection.",
    "OPERATIONS": "Operations team with operational document access.",
    "COMPLIANCE": "Compliance and audit oversight.",
    "LEGAL": "Legal team with restricted document access.",
    "EXECUTIVE": "Executive leadership read access.",
    "TENANT_ADMIN": "Organization administrator. Does not imply access to restricted documents unless the document ACL grants it.",
}


def ensure_permissions(session: Session) -> None:
    existing = {row[0] for row in session.execute(select(Permission.code)).all()}
    for code, description, category in PERMISSIONS:
        if code not in existing:
            session.add(Permission(code=code, description=description, category=category))
    session.flush()


def ensure_tenant_roles(session: Session, tenant_id: uuid.UUID) -> dict[str, Role]:
    roles = {
        role.name: role
        for role in session.execute(select(Role).where(Role.tenant_id == tenant_id)).scalars()
    }
    created: dict[str, Role] = {}
    for name, permission_codes in ROLE_TEMPLATES.items():
        role = roles.get(name)
        if role is None:
            role = Role(
                tenant_id=tenant_id,
                name=name,
                description=ROLE_DESCRIPTIONS.get(name),
                is_system=True,
            )
            session.add(role)
            session.flush()
        current = {
            row[0]
            for row in session.execute(
                select(RolePermission.permission_code).where(RolePermission.role_id == role.id)
            ).all()
        }
        for code in sorted(permission_codes - current):
            session.add(RolePermission(role_id=role.id, permission_code=code))
        session.flush()
        created[name] = role
    return created


def ensure_membership(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    user: User,
    department: str | None,
    title: str | None = None,
) -> TenantMembership:
    membership = session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == user.id
        )
    ).scalar_one_or_none()
    if membership is None:
        membership = TenantMembership(
            tenant_id=tenant_id,
            user_id=user.id,
            department=department,
            title=title,
            status="ACTIVE",
        )
        session.add(membership)
        session.flush()
    return membership


def ensure_group(session: Session, *, tenant_id: uuid.UUID, name: str) -> Group:
    group = session.execute(
        select(Group).where(Group.tenant_id == tenant_id, Group.name == name)
    ).scalar_one_or_none()
    if group is None:
        group = Group(tenant_id=tenant_id, name=name)
        session.add(group)
        session.flush()
    return group


def assign_role(
    session: Session, *, tenant_id: uuid.UUID, user_id: uuid.UUID, role: Role, granted_by: uuid.UUID | None = None
) -> None:
    exists = session.execute(
        select(UserRole).where(
            UserRole.tenant_id == tenant_id,
            UserRole.user_id == user_id,
            UserRole.role_id == role.id,
        )
    ).scalar_one_or_none()
    if exists is None:
        session.add(
            UserRole(tenant_id=tenant_id, user_id=user_id, role_id=role.id, granted_by=granted_by)
        )
        session.flush()


def join_group(session: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, user_id: uuid.UUID) -> None:
    exists = session.execute(
        select(GroupMembership).where(
            GroupMembership.group_id == group_id, GroupMembership.user_id == user_id
        )
    ).scalar_one_or_none()
    if exists is None:
        session.add(GroupMembership(tenant_id=tenant_id, group_id=group_id, user_id=user_id))
        session.flush()


def provision_tenant(
    session: Session,
    *,
    name: str,
    slug: str,
    industry: str | None,
    region: str | None,
    description: str | None,
    admin_user: User,
    settings: dict[str, Any] | None = None,
) -> Tenant:
    existing = session.execute(select(Tenant).where(Tenant.slug == slug)).scalar_one_or_none()
    if existing is not None:
        raise Conflict("A tenant with this slug already exists.")
    tenant = Tenant(
        name=name,
        slug=slug,
        industry=industry,
        region=region,
        description=description,
        status="ACTIVE",
        settings=settings or {},
    )
    session.add(tenant)
    session.flush()
    ensure_permissions(session)
    roles = ensure_tenant_roles(session, tenant.id)
    ensure_membership(session, tenant_id=tenant.id, user=admin_user, department="Administration")
    assign_role(
        session,
        tenant_id=tenant.id,
        user_id=admin_user.id,
        role=roles["TENANT_ADMIN"],
        granted_by=admin_user.id,
    )
    return tenant
