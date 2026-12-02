"""Tenant management endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import RequestContext, get_context, get_identity, get_session, require_tenant, requires
from app.core.errors import Conflict, NotFound, PermissionDenied
from app.db.session import admin_transaction, set_tenant_context
from app.models.identity import Role, Tenant, TenantMembership, User, UserRole
from app.schemas.api import TenantCreate, TenantDetail, TenantSummary, TenantUpdate
from app.services.audit import record_audit
from app.services.provisioning import provision_tenant

router = APIRouter(prefix="/tenants", tags=["tenants"])


def _summary(session: Session, tenant: Tenant, user_id: uuid.UUID) -> TenantSummary:
    membership = session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant.id, TenantMembership.user_id == user_id
        )
    ).scalar_one_or_none()
    roles = sorted(
        {
            row[0]
            for row in session.execute(
                select(Role.name)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.tenant_id == tenant.id, UserRole.user_id == user_id)
            ).all()
        }
    )
    return TenantSummary(
        id=tenant.id,
        slug=tenant.slug,
        name=tenant.name,
        industry=tenant.industry,
        status=tenant.status,
        department=membership.department if membership else None,
        roles=roles,
    )


@router.get("", response_model=list[TenantSummary])
def list_tenants(
    context: RequestContext = Depends(get_context),
) -> list[TenantSummary]:
    rows = context.session.execute(
        select(Tenant)
        .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
        .where(TenantMembership.user_id == context.user.id)
        .order_by(Tenant.name.asc())
    ).scalars().all()
    return [_summary(context.session, tenant, context.user.id) for tenant in rows]


@router.get("/current", response_model=TenantDetail)
def current_tenant(context: RequestContext = Depends(require_tenant)) -> TenantDetail:
    assert context.tenant is not None
    return TenantDetail.model_validate(context.tenant)


@router.get("/{tenant_id}", response_model=TenantDetail)
def get_tenant(
    tenant_id: uuid.UUID,
    context: RequestContext = Depends(get_context),
) -> TenantDetail:
    membership = context.session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.user_id == context.user.id,
            TenantMembership.status == "ACTIVE",
        )
    ).scalar_one_or_none()
    if membership is None:
        raise NotFound("Organization not found.")
    tenant = context.session.execute(select(Tenant).where(Tenant.id == tenant_id)).scalar_one_or_none()
    if tenant is None:
        raise NotFound("Organization not found.")
    return TenantDetail.model_validate(tenant)


@router.post("", response_model=TenantDetail, status_code=status.HTTP_201_CREATED)
def create_tenant(
    payload: TenantCreate,
    context: RequestContext = Depends(require_tenant),
) -> TenantDetail:
    """Create an organization. Restricted to platform administrators."""
    if not context.user.is_platform_admin:
        raise PermissionDenied("Only platform administrators can register organizations.")
    admin_email = str(payload.admin_email).lower() if payload.admin_email else None
    with admin_transaction() as admin:
        admin_user = context.user
        if admin_email:
            existing = admin.execute(select(User).where(User.email == admin_email)).scalar_one_or_none()
            if existing is None:
                raise NotFound("The nominated administrator email is not provisioned.")
            admin_user = existing
        tenant = provision_tenant(
            admin,
            name=payload.name,
            slug=payload.slug,
            industry=payload.industry,
            region=payload.region,
            description=payload.description,
            admin_user=admin_user,
        )
        record_audit(
            admin,
            tenant_id=tenant.id,
            action="TENANT_CREATED",
            actor_user_id=context.user.id,
            resource_type="tenant",
            resource_id=tenant.id,
            decision="ALLOW",
            metadata={"slug": tenant.slug},
        )
        detail = TenantDetail.model_validate(tenant)
    return detail


@router.patch("/{tenant_id}", response_model=TenantDetail)
def update_tenant(
    tenant_id: uuid.UUID,
    payload: TenantUpdate,
    context: RequestContext = Depends(requires("tenant.manage")),
) -> TenantDetail:
    if context.tenant is None or context.tenant.id != tenant_id:
        raise PermissionDenied("You can only modify the active organization.")
    tenant = context.tenant
    if payload.name is not None:
        tenant.name = payload.name
    if payload.industry is not None:
        tenant.industry = payload.industry
    if payload.region is not None:
        tenant.region = payload.region
    if payload.description is not None:
        tenant.description = payload.description
    if payload.settings is not None:
        tenant.settings = payload.settings
    context.session.flush()
    record_audit(
        context.session,
        tenant_id=tenant.id,
        action="TENANT_UPDATED",
        actor_user_id=context.user.id,
        resource_type="tenant",
        resource_id=tenant.id,
        decision="ALLOW",
        metadata={"fields": sorted(payload.model_dump(exclude_none=True).keys())},
    )
    return TenantDetail.model_validate(tenant)


@router.post("/{tenant_id}/switch", response_model=TenantSummary)
def switch_tenant(
    tenant_id: uuid.UUID,
    context: RequestContext = Depends(get_context),
) -> TenantSummary:
    """Validate membership for a tenant switch; the client sends X-Tenant-Id thereafter."""
    membership = context.session.execute(
        select(TenantMembership).where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.user_id == context.user.id,
        )
    ).scalar_one_or_none()
    if membership is None or membership.status != "ACTIVE":
        raise PermissionDenied("You are not an active member of that organization.")
    tenant = context.session.execute(
        select(Tenant).where(Tenant.id == tenant_id, Tenant.status == "ACTIVE")
    ).scalar_one_or_none()
    if tenant is None:
        raise Conflict("The organization is not active.")
    set_tenant_context(context.session, tenant.id)
    record_audit(
        context.session,
        tenant_id=tenant.id,
        action="TENANT_SWITCHED",
        actor_user_id=context.user.id,
        resource_type="tenant",
        resource_id=tenant.id,
        decision="ALLOW",
    )
    return _summary(context.session, tenant, context.user.id)
