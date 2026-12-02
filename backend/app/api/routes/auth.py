"""Authentication endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import Identity, RequestContext, get_context, get_identity, get_session
from app.core.config import get_settings
from app.core.errors import AuthenticationError, PermissionDenied
from app.core.security import issue_dev_token
from app.models.identity import Role, Tenant, TenantMembership, User, UserRole
from app.schemas.api import (
    DevLoginRequest,
    DevLoginResponse,
    MeResponse,
    SessionResponse,
    TenantSummary,
    UserSummary,
)
from app.services.audit import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/dev-login", response_model=DevLoginResponse)
def dev_login(payload: DevLoginRequest, session: Session = Depends(get_session)) -> DevLoginResponse:
    settings = get_settings()
    if not settings.allow_dev_auth or settings.auth_mode != "dev":
        raise PermissionDenied("Development login is disabled.")
    row = session.execute(
        text("SELECT id, email, display_name, status FROM app_auth_lookup_user(:email)"),
        {"email": str(payload.email).lower()},
    ).mappings().first()
    if row is None:
        raise AuthenticationError("No account exists for that email address.")
    if row["status"] != "ACTIVE":
        raise PermissionDenied("This account is suspended or disabled.")
    token, ttl = issue_dev_token(user_id=row["id"], email=row["email"])
    # Audit against the first tenant the user belongs to (if any).
    membership = session.execute(
        select(TenantMembership).where(
            TenantMembership.user_id == row["id"], TenantMembership.status == "ACTIVE"
        )
    ).scalars().first()
    if membership is not None:
        from app.db.session import set_tenant_context

        set_tenant_context(session, membership.tenant_id)
        record_audit(
            session,
            tenant_id=membership.tenant_id,
            action="LOGIN_SUCCEEDED",
            actor_user_id=row["id"],
            decision="ALLOW",
            metadata={"auth_method": "dev"},
        )
    return DevLoginResponse(access_token=token, expires_in=ttl)


@router.get("/me", response_model=MeResponse)
def me(context: RequestContext = Depends(get_context)) -> MeResponse:
    identity = context.identity
    memberships = context.session.execute(
        select(TenantMembership, Tenant)
        .join(Tenant, Tenant.id == TenantMembership.tenant_id)
        .where(TenantMembership.user_id == identity.user.id)
        .order_by(Tenant.name.asc())
    ).all()
    summaries: list[TenantSummary] = []
    for membership, tenant in memberships:
        role_names = sorted(
            {
                row[0]
                for row in context.session.execute(
                    select(Role.name)
                    .join(UserRole, UserRole.role_id == Role.id)
                    .where(UserRole.user_id == identity.user.id, UserRole.tenant_id == tenant.id)
                ).all()
            }
        )
        summaries.append(
            TenantSummary(
                id=tenant.id,
                slug=tenant.slug,
                name=tenant.name,
                industry=tenant.industry,
                status=tenant.status,
                department=membership.department,
                roles=role_names,
            )
        )

    current = None
    if context.tenant is not None:
        current = next(
            (summary for summary in summaries if summary.id == context.tenant.id), None
        )

    return MeResponse(
        user=UserSummary.model_validate(identity.user),
        memberships=summaries,
        permissions=sorted(context.subject.permissions) if context.subject else [],
        policy_version=context.subject.policy_version if context.subject else None,
        auth_mode=identity.claims.auth_method,
        current_tenant=current,
    )


@router.get("/session", response_model=SessionResponse)
def session_info(
    context: RequestContext = Depends(get_context),
) -> SessionResponse:
    claims = context.identity.claims.claims
    return SessionResponse(
        authenticated=True,
        auth_mode=context.identity.claims.auth_method,
        subject=context.identity.claims.subject,
        issued_at=claims.get("iat"),
        expires_at=claims.get("exp"),
        tenant_id=context.tenant.id if context.tenant else None,
    )


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    context: RequestContext = Depends(get_context),
) -> Response:
    """Stateless logout: the client discards the token.

    The event is audited when a tenant context is available. Token revocation for
    OIDC sessions is handled by the identity provider.
    """
    if context.tenant is not None:
        record_audit(
            context.session,
            tenant_id=context.tenant.id,
            action="LOGOUT",
            actor_user_id=context.user.id,
            decision="ALLOW",
            metadata={"auth_method": context.identity.claims.auth_method},
        )
    response.status_code = 204
    return response
