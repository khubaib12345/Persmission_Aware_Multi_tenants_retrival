"""User, role and group administration."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, client_ip, require_tenant, requires
from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationProblem
from app.models.identity import (
    Group,
    GroupMembership,
    Permission,
    PermissionChange,
    Role,
    RolePermission,
    TenantMembership,
    User,
    UserRole,
)
from app.schemas.api import (
    GroupCreate,
    GroupMemberAdd,
    GroupResponse,
    PermissionResponse,
    RoleCreate,
    RoleResponse,
    RoleUpdate,
    UserCreate,
    UserDetail,
    UserRolesUpdate,
    UserSummary,
    UserUpdate,
)
from app.services.audit import record_audit
from app.services.policy import bump_permission_version, load_subject
from app.services.provisioning import assign_role, ensure_group, ensure_permissions

router = APIRouter(tags=["users"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _membership(session: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> TenantMembership:
    membership = session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == user_id
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFound("User not found in this organization.")
    return membership


def _role_names(session: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[str]:
    return sorted(
        {
            row[0]
            for row in session.execute(
                select(Role.name)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.tenant_id == tenant_id, UserRole.user_id == user_id)
            ).all()
        }
    )


def _group_names(session: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> list[str]:
    return sorted(
        {
            row[0]
            for row in session.execute(
                select(Group.name)
                .join(GroupMembership, GroupMembership.group_id == Group.id)
                .where(GroupMembership.tenant_id == tenant_id, GroupMembership.user_id == user_id)
            ).all()
        }
    )


def _detail(session: Session, tenant_id: uuid.UUID, user: User) -> UserDetail:
    membership = _membership(session, tenant_id, user.id)
    subject = load_subject(session, user_id=user.id, tenant_id=tenant_id)
    return UserDetail(
        **UserSummary.model_validate(user).model_dump(),
        tenant_id=tenant_id,
        department=membership.department,
        title=membership.title,
        membership_status=membership.status,
        roles=_role_names(session, tenant_id, user.id),
        groups=_group_names(session, tenant_id, user.id),
        permissions=sorted(subject.permissions),
        permission_version=membership.permission_version,
    )


def _ensure_roles_exist(session: Session, tenant_id: uuid.UUID, names: list[str]) -> list[Role]:
    if not names:
        return []
    roles = session.execute(
        select(Role).where(Role.tenant_id == tenant_id, Role.name.in_(names))
    ).scalars().all()
    if len({role.name for role in roles}) != len(set(names)):
        raise ValidationProblem("One or more role names do not exist in this organization.")
    return list(roles)


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
@router.get("/users", response_model=dict)
def list_users(
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    context: RequestContext = Depends(requires("users.read")),
) -> dict:
    assert context.subject is not None
    base = (
        select(User)
        .join(TenantMembership, TenantMembership.user_id == User.id)
        .where(TenantMembership.tenant_id == context.subject.tenant_id)
    )
    if search:
        pattern = f"%{search.strip()}%"
        base = base.where(or_(User.email.ilike(pattern), User.display_name.ilike(pattern)))
    if status_filter:
        base = base.where(User.status == status_filter.upper())
    total = context.session.execute(
        select(func.count()).select_from(base.subquery())
    ).scalar_one()
    rows = context.session.execute(
        base.order_by(User.display_name.asc()).limit(limit).offset(offset)
    ).scalars().all()
    return {
        "items": [UserSummary.model_validate(user) for user in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/users/{user_id}", response_model=UserDetail)
def get_user(
    user_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> UserDetail:
    assert context.subject is not None
    if user_id != context.user.id and "users.read" not in context.subject.permissions:
        raise PermissionDenied("Missing required permission: users.read")
    user = context.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        raise NotFound("User not found.")
    return _detail(context.session, context.subject.tenant_id, user)


@router.post("/users", response_model=UserDetail, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    context: RequestContext = Depends(requires("users.manage")),
) -> UserDetail:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    email = str(payload.email).lower()
    user = context.session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        # RLS: tenant admins may create users within their tenant.
        user = User(email=email, display_name=payload.display_name, status="ACTIVE")
        context.session.add(user)
        context.session.flush()
    membership = context.session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id, TenantMembership.user_id == user.id
        )
    ).scalar_one_or_none()
    if membership is not None:
        raise Conflict("This user is already a member of the organization.")
    context.session.add(
        TenantMembership(
            tenant_id=tenant_id,
            user_id=user.id,
            department=payload.department,
            title=payload.title,
            status="ACTIVE",
        )
    )
    context.session.flush()

    roles = _ensure_roles_exist(context.session, tenant_id, payload.role_names or ["EMPLOYEE"])
    for role in roles:
        assign_role(
            context.session, tenant_id=tenant_id, user_id=user.id, role=role, granted_by=context.user.id
        )
    for name in payload.group_names:
        group = ensure_group(context.session, tenant_id=tenant_id, name=name)
        exists = context.session.execute(
            select(GroupMembership).where(
                GroupMembership.group_id == group.id, GroupMembership.user_id == user.id
            )
        ).scalar_one_or_none()
        if exists is None:
            context.session.add(
                GroupMembership(tenant_id=tenant_id, group_id=group.id, user_id=user.id)
            )
    context.session.flush()

    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="USER_CREATED",
        actor_user_id=context.user.id,
        resource_type="user",
        resource_id=user.id,
        decision="ALLOW",
        metadata={"roles": payload.role_names, "department": payload.department},
        ip_address=client_ip(context.request),
    )
    context.session.add(
        PermissionChange(
            tenant_id=tenant_id,
            actor_user_id=context.user.id,
            target_user_id=user.id,
            change_type="USER_PROVISIONED",
            resource_type="user",
            resource_id=str(user.id),
            after_state={"roles": payload.role_names, "department": payload.department},
            reason="User provisioned",
        )
    )
    return _detail(context.session, tenant_id, user)


@router.patch("/users/{user_id}", response_model=UserDetail)
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    context: RequestContext = Depends(requires("users.manage")),
) -> UserDetail:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    user = context.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        raise NotFound("User not found.")
    membership = _membership(context.session, tenant_id, user_id)
    before = {"display_name": user.display_name, "department": membership.department, "title": membership.title}
    if payload.display_name is not None:
        user.display_name = payload.display_name
    department_changed = payload.department is not None and payload.department != membership.department
    if payload.department is not None:
        membership.department = payload.department
    if payload.title is not None:
        membership.title = payload.title
    if department_changed:
        bump_permission_version(context.session, tenant_id=tenant_id, user_id=user_id)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="USER_UPDATED",
        actor_user_id=context.user.id,
        resource_type="user",
        resource_id=user.id,
        decision="ALLOW",
        metadata={"department_changed": department_changed},
    )
    if department_changed:
        context.session.add(
            PermissionChange(
                tenant_id=tenant_id,
                actor_user_id=context.user.id,
                target_user_id=user_id,
                change_type="DEPARTMENT_CHANGED",
                resource_type="user",
                resource_id=str(user_id),
                before_state=before,
                after_state={"department": membership.department},
            )
        )
    return _detail(context.session, tenant_id, user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_user(
    user_id: uuid.UUID,
    context: RequestContext = Depends(requires("users.manage")),
):
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    if user_id == context.user.id:
        raise Conflict("You cannot remove your own membership.")
    membership = _membership(context.session, tenant_id, user_id)
    membership.status = "REMOVED"
    bump_permission_version(context.session, tenant_id=tenant_id, user_id=user_id)
    context.session.execute(
        delete(UserRole).where(UserRole.tenant_id == tenant_id, UserRole.user_id == user_id)
    )
    context.session.execute(
        delete(GroupMembership).where(
            GroupMembership.tenant_id == tenant_id, GroupMembership.user_id == user_id
        )
    )
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="MEMBERSHIP_REMOVED",
        actor_user_id=context.user.id,
        resource_type="user",
        resource_id=user_id,
        decision="ALLOW",
        metadata={"permission_version": membership.permission_version},
    )
    context.session.add(
        PermissionChange(
            tenant_id=tenant_id,
            actor_user_id=context.user.id,
            target_user_id=user_id,
            change_type="MEMBERSHIP_REMOVED",
            resource_type="user",
            resource_id=str(user_id),
            before_state={"membership_status": "ACTIVE"},
            after_state={"membership_status": "REMOVED"},
        )
    )
    return None


@router.post("/users/{user_id}/suspend", response_model=UserDetail)
def suspend_user(
    user_id: uuid.UUID,
    context: RequestContext = Depends(requires("users.manage")),
) -> UserDetail:
    return _set_user_status(context, user_id, "SUSPENDED", "USER_SUSPENDED")


@router.post("/users/{user_id}/activate", response_model=UserDetail)
def activate_user(
    user_id: uuid.UUID,
    context: RequestContext = Depends(requires("users.manage")),
) -> UserDetail:
    return _set_user_status(context, user_id, "ACTIVE", "USER_ACTIVATED")


def _set_user_status(
    context: RequestContext, user_id: uuid.UUID, status_value: str, action: str
) -> UserDetail:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    if status_value == "SUSPENDED" and user_id == context.user.id:
        raise Conflict("You cannot suspend your own account.")
    user = context.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        raise NotFound("User not found.")
    _membership(context.session, tenant_id, user_id)
    user.status = status_value
    bump_permission_version(context.session, tenant_id=tenant_id, user_id=user_id)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action=action,
        actor_user_id=context.user.id,
        resource_type="user",
        resource_id=user_id,
        decision="ALLOW",
        metadata={"status": status_value},
    )
    context.session.add(
        PermissionChange(
            tenant_id=tenant_id,
            actor_user_id=context.user.id,
            target_user_id=user_id,
            change_type=action,
            resource_type="user",
            resource_id=str(user_id),
            after_state={"status": status_value},
        )
    )
    return _detail(context.session, tenant_id, user)


@router.get("/users/{user_id}/permissions", response_model=dict)
def user_permissions(
    user_id: uuid.UUID,
    context: RequestContext = Depends(require_tenant),
) -> dict:
    assert context.subject is not None
    if user_id != context.user.id and "users.read" not in context.subject.permissions:
        raise PermissionDenied("Missing required permission: users.read")
    _membership(context.session, context.subject.tenant_id, user_id)
    subject = load_subject(
        context.session, user_id=user_id, tenant_id=context.subject.tenant_id
    )
    return {
        "user_id": str(user_id),
        "roles": subject.roles,
        "groups": subject.groups,
        "department": subject.department,
        "permissions": sorted(subject.permissions),
        "policy_version": subject.policy_version,
        "status": subject.status,
        "membership_status": subject.membership_status,
    }


@router.put("/users/{user_id}/roles", response_model=UserDetail)
def set_user_roles(
    user_id: uuid.UUID,
    payload: UserRolesUpdate,
    context: RequestContext = Depends(requires("roles.manage")),
) -> UserDetail:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    user = context.session.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if user is None:
        raise NotFound("User not found.")
    _membership(context.session, tenant_id, user_id)
    before = _role_names(context.session, tenant_id, user_id)
    roles = _ensure_roles_exist(context.session, tenant_id, payload.role_names)
    context.session.execute(
        delete(UserRole).where(UserRole.tenant_id == tenant_id, UserRole.user_id == user_id)
    )
    for role in roles:
        assign_role(
            context.session, tenant_id=tenant_id, user_id=user_id, role=role, granted_by=context.user.id
        )
    bump_permission_version(context.session, tenant_id=tenant_id, user_id=user_id)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="ROLES_CHANGED",
        actor_user_id=context.user.id,
        resource_type="user",
        resource_id=user_id,
        decision="ALLOW",
        metadata={"roles": payload.role_names},
    )
    context.session.add(
        PermissionChange(
            tenant_id=tenant_id,
            actor_user_id=context.user.id,
            target_user_id=user_id,
            change_type="ROLES_CHANGED",
            resource_type="user",
            resource_id=str(user_id),
            before_state={"roles": before},
            after_state={"roles": payload.role_names},
        )
    )
    return _detail(context.session, tenant_id, user)


# ---------------------------------------------------------------------------
# Roles & permissions
# ---------------------------------------------------------------------------
@router.get("/roles", response_model=list[RoleResponse])
def list_roles(context: RequestContext = Depends(require_tenant)) -> list[RoleResponse]:
    assert context.subject is not None
    roles = context.session.execute(
        select(Role).where(Role.tenant_id == context.subject.tenant_id).order_by(Role.name.asc())
    ).scalars().all()
    result: list[RoleResponse] = []
    for role in roles:
        codes = sorted(
            row[0]
            for row in context.session.execute(
                select(RolePermission.permission_code).where(RolePermission.role_id == role.id)
            ).all()
        )
        result.append(
            RoleResponse(
                id=role.id, name=role.name, description=role.description, is_system=role.is_system, permissions=codes
            )
        )
    return result


@router.get("/permissions", response_model=list[PermissionResponse])
def list_permissions(context: RequestContext = Depends(require_tenant)) -> list[PermissionResponse]:
    rows = context.session.execute(select(Permission).order_by(Permission.code.asc())).scalars().all()
    return [PermissionResponse.model_validate(row) for row in rows]


@router.post("/roles", response_model=RoleResponse, status_code=status.HTTP_201_CREATED)
def create_role(
    payload: RoleCreate,
    context: RequestContext = Depends(requires("roles.manage")),
) -> RoleResponse:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    exists = context.session.execute(
        select(Role).where(Role.tenant_id == tenant_id, Role.name == payload.name)
    ).scalar_one_or_none()
    if exists is not None:
        raise Conflict("A role with this name already exists.")
    ensure_permissions(context.session)
    codes = set(payload.permission_codes)
    known = {
        row[0] for row in context.session.execute(select(Permission.code).where(Permission.code.in_(codes))).all()
    }
    unknown = codes - known
    if unknown:
        raise ValidationProblem(f"Unknown permissions: {', '.join(sorted(unknown))}")
    role = Role(tenant_id=tenant_id, name=payload.name, description=payload.description, is_system=False)
    context.session.add(role)
    context.session.flush()
    for code in codes:
        context.session.add(RolePermission(role_id=role.id, permission_code=code))
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="ROLE_CREATED",
        actor_user_id=context.user.id,
        resource_type="role",
        resource_id=role.id,
        decision="ALLOW",
        metadata={"permissions": sorted(codes)},
    )
    return RoleResponse(
        id=role.id,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        permissions=sorted(codes),
    )


@router.patch("/roles/{role_id}", response_model=RoleResponse)
def update_role(
    role_id: uuid.UUID,
    payload: RoleUpdate,
    context: RequestContext = Depends(requires("roles.manage")),
) -> RoleResponse:
    assert context.subject is not None
    role = context.session.execute(
        select(Role).where(Role.id == role_id, Role.tenant_id == context.subject.tenant_id)
    ).scalar_one_or_none()
    if role is None:
        raise NotFound("Role not found.")
    if payload.description is not None:
        role.description = payload.description
    if payload.permission_codes is not None:
        codes = set(payload.permission_codes)
        known = {
            row[0]
            for row in context.session.execute(select(Permission.code).where(Permission.code.in_(codes))).all()
        }
        unknown = codes - known
        if unknown:
            raise ValidationProblem(f"Unknown permissions: {', '.join(sorted(unknown))}")
        context.session.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
        for code in codes:
            context.session.add(RolePermission(role_id=role.id, permission_code=code))
        # Role permission changes affect every holder immediately.
        holders = context.session.execute(
            select(UserRole.user_id).where(UserRole.role_id == role.id)
        ).all()
        for (holder_id,) in holders:
            bump_permission_version(context.session, tenant_id=role.tenant_id, user_id=holder_id)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=role.tenant_id,
        action="ROLE_UPDATED",
        actor_user_id=context.user.id,
        resource_type="role",
        resource_id=role.id,
        decision="ALLOW",
    )
    codes_now = sorted(
        row[0]
        for row in context.session.execute(
            select(RolePermission.permission_code).where(RolePermission.role_id == role.id)
        ).all()
    )
    return RoleResponse(
        id=role.id,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        permissions=codes_now,
    )


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(
    role_id: uuid.UUID,
    context: RequestContext = Depends(requires("roles.manage")),
):
    assert context.subject is not None
    role = context.session.execute(
        select(Role).where(Role.id == role_id, Role.tenant_id == context.subject.tenant_id)
    ).scalar_one_or_none()
    if role is None:
        raise NotFound("Role not found.")
    if role.is_system:
        raise Conflict("System roles cannot be deleted.")
    assigned = context.session.execute(
        select(func.count()).select_from(UserRole).where(UserRole.role_id == role.id)
    ).scalar_one()
    if assigned:
        raise Conflict("Role is still assigned to users.")
    context.session.delete(role)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=context.subject.tenant_id,
        action="ROLE_DELETED",
        actor_user_id=context.user.id,
        resource_type="role",
        resource_id=role_id,
        decision="ALLOW",
    )
    return None


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------
@router.get("/groups", response_model=list[GroupResponse])
def list_groups(context: RequestContext = Depends(require_tenant)) -> list[GroupResponse]:
    assert context.subject is not None
    rows = context.session.execute(
        select(Group)
        .where(Group.tenant_id == context.subject.tenant_id)
        .order_by(Group.name.asc())
    ).scalars().all()
    response: list[GroupResponse] = []
    for group in rows:
        count = context.session.execute(
            select(func.count()).select_from(GroupMembership).where(GroupMembership.group_id == group.id)
        ).scalar_one()
        response.append(
            GroupResponse(
                id=group.id,
                name=group.name,
                description=group.description,
                external_ref=group.external_ref,
                member_count=count,
            )
        )
    return response


@router.post("/groups", response_model=GroupResponse, status_code=status.HTTP_201_CREATED)
def create_group(
    payload: GroupCreate,
    context: RequestContext = Depends(requires("roles.manage")),
) -> GroupResponse:
    assert context.subject is not None
    exists = context.session.execute(
        select(Group).where(Group.tenant_id == context.subject.tenant_id, Group.name == payload.name)
    ).scalar_one_or_none()
    if exists is not None:
        raise Conflict("A group with this name already exists.")
    group = ensure_group(context.session, tenant_id=context.subject.tenant_id, name=payload.name)
    group.description = payload.description
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=context.subject.tenant_id,
        action="GROUP_CREATED",
        actor_user_id=context.user.id,
        resource_type="group",
        resource_id=group.id,
        decision="ALLOW",
    )
    return GroupResponse(
        id=group.id, name=group.name, description=group.description, external_ref=None, member_count=0
    )


@router.patch("/groups/{group_id}", response_model=GroupResponse)
def update_group(
    group_id: uuid.UUID,
    payload: GroupCreate,
    context: RequestContext = Depends(requires("roles.manage")),
) -> GroupResponse:
    assert context.subject is not None
    group = context.session.execute(
        select(Group).where(Group.id == group_id, Group.tenant_id == context.subject.tenant_id)
    ).scalar_one_or_none()
    if group is None:
        raise NotFound("Group not found.")
    group.name = payload.name
    group.description = payload.description
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=context.subject.tenant_id,
        action="GROUP_UPDATED",
        actor_user_id=context.user.id,
        resource_type="group",
        resource_id=group.id,
        decision="ALLOW",
    )
    count = context.session.execute(
        select(func.count()).select_from(GroupMembership).where(GroupMembership.group_id == group.id)
    ).scalar_one()
    return GroupResponse(
        id=group.id, name=group.name, description=group.description, external_ref=group.external_ref, member_count=count
    )


@router.post("/groups/{group_id}/members", status_code=status.HTTP_201_CREATED)
def add_group_member(
    group_id: uuid.UUID,
    payload: GroupMemberAdd,
    context: RequestContext = Depends(requires("roles.manage")),
) -> dict:
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    group = context.session.execute(
        select(Group).where(Group.id == group_id, Group.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if group is None:
        raise NotFound("Group not found.")
    _membership(context.session, tenant_id, payload.user_id)
    exists = context.session.execute(
        select(GroupMembership).where(
            GroupMembership.group_id == group_id, GroupMembership.user_id == payload.user_id
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise Conflict("User is already a member of this group.")
    context.session.add(
        GroupMembership(
            tenant_id=tenant_id,
            group_id=group_id,
            user_id=payload.user_id,
            expires_at=payload.expires_at,
        )
    )
    bump_permission_version(context.session, tenant_id=tenant_id, user_id=payload.user_id)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="GROUP_MEMBER_ADDED",
        actor_user_id=context.user.id,
        resource_type="group",
        resource_id=group_id,
        decision="ALLOW",
        metadata={"target_user_id": str(payload.user_id), "expires_at": str(payload.expires_at)},
    )
    return {"status": "added", "group_id": str(group_id), "user_id": str(payload.user_id)}


@router.delete("/groups/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_group_member(
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    context: RequestContext = Depends(requires("roles.manage")),
):
    assert context.subject is not None
    tenant_id = context.subject.tenant_id
    membership = context.session.execute(
        select(GroupMembership).where(
            GroupMembership.group_id == group_id,
            GroupMembership.user_id == user_id,
            GroupMembership.tenant_id == tenant_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFound("Group membership not found.")
    context.session.delete(membership)
    bump_permission_version(context.session, tenant_id=tenant_id, user_id=user_id)
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant_id,
        action="GROUP_MEMBER_REMOVED",
        actor_user_id=context.user.id,
        resource_type="group",
        resource_id=group_id,
        decision="ALLOW",
        metadata={"target_user_id": str(user_id)},
    )
    return None
