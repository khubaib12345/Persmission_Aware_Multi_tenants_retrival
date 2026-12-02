"""Request-scoped dependencies: identity, tenant membership, policy subject."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Generator
from dataclasses import dataclass

from fastapi import Depends, Header, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import (
    AuthenticationError,
    NotFound,
    PermissionDenied,
    RateLimited,
)
from app.core.logging import get_logger
from app.core.security import TokenClaims, get_verifier
from app.db.session import request_session, set_tenant_context, set_user_context
from app.models.identity import Tenant, TenantMembership, User
from app.services.policy import AccessSubject, load_subject, require_permission

logger = get_logger(__name__)


@dataclass
class Identity:
    user: User
    claims: TokenClaims


@dataclass
class RequestContext:
    session: Session
    identity: Identity
    subject: AccessSubject | None
    tenant: Tenant | None
    request: Request

    @property
    def user(self) -> User:
        return self.identity.user

    @property
    def tenant_id(self) -> uuid.UUID:
        if self.tenant is None:
            raise AuthenticationError("A tenant context is required. Send the X-Tenant-Id header.")
        return self.tenant.id

    @property
    def subject_required(self) -> AccessSubject:
        if self.subject is None:
            raise AuthenticationError("A tenant context is required.")
        return self.subject


def get_session() -> Generator[Session, None, None]:
    with request_session() as session:
        yield session


def get_bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise AuthenticationError()
    token = header[7:].strip()
    if not token:
        raise AuthenticationError()
    return token


def get_identity(
    request: Request,
    session: Session = Depends(get_session),
) -> Identity:
    token = get_bearer_token(request)
    claims = get_verifier().verify(token)
    settings = get_settings()

    user: User | None = None
    if claims.auth_method == "dev":
        try:
            user_id = uuid.UUID(claims.subject)
        except ValueError as exc:
            raise AuthenticationError("Invalid development token subject.") from exc
        set_user_context(session, user_id)
        user = session.get(User, user_id)
    else:
        # OIDC: resolve the verified subject/email to an application user.
        row = session.execute(
            text(
                """
                SELECT id FROM users
                WHERE subject = :subject OR lower(email) = lower(:email)
                LIMIT 1
                """
            ),
            {"subject": claims.subject, "email": claims.email or ""},
        ).first()
        if row is not None:
            set_user_context(session, row[0])
            user = session.get(User, row[0])

    if user is None:
        logger.warning(
            "authentication_failed",
            extra={"extra_fields": {"reason": "unknown_user", "auth_method": claims.auth_method}},
        )
        raise AuthenticationError("Your identity is not provisioned for this application.")
    if user.status != "ACTIVE":
        logger.warning(
            "authentication_blocked",
            extra={"extra_fields": {"reason": "inactive_user", "user_id": str(user.id)}},
        )
        try:
            from app.services.audit import record_audit_committed

            membership = session.execute(
                select(TenantMembership).where(TenantMembership.user_id == user.id)
            ).scalars().first()
            if membership is not None:
                record_audit_committed(
                    tenant_id=membership.tenant_id,
                    action="AUTHORIZATION_DENIED",
                    actor_user_id=user.id,
                    resource_type="tenant",
                    resource_id=membership.tenant_id,
                    decision="DENY",
                    reason="ACCOUNT_SUSPENDED",
                    metadata={"reason_code": "ACCOUNT_SUSPENDED"},
                )
        except Exception:  # pragma: no cover
            pass
        raise PermissionDenied("Your account is suspended or disabled.")
    if user.subject is None and claims.auth_method == "oidc":
        user.subject = claims.subject
    request.state.user_id = str(user.id)
    return Identity(user=user, claims=claims)


def get_context(
    request: Request,
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    identity: Identity = Depends(get_identity),
    session: Session = Depends(get_session),
) -> RequestContext:
    settings = get_settings()
    tenant: Tenant | None = None
    subject: AccessSubject | None = None

    if x_tenant_id:
        value = x_tenant_id.strip()
        try:
            tenant_uuid = uuid.UUID(value)
            criterion = Tenant.id == tenant_uuid
        except ValueError:
            criterion = Tenant.slug == value

        membership = session.execute(
            select(TenantMembership).where(
                TenantMembership.user_id == identity.user.id,
                TenantMembership.status == "ACTIVE",
            )
        ).scalars().all()
        allowed_tenant_ids = {row.tenant_id for row in membership}
        tenant = session.execute(
            select(Tenant).where(criterion, Tenant.status == "ACTIVE")
        ).scalar_one_or_none()
        if tenant is None or tenant.id not in allowed_tenant_ids:
            logger.warning(
                "tenant_switch_denied",
                extra={
                    "extra_fields": {
                        "user_id": str(identity.user.id),
                        "requested_tenant": value[:80],
                    }
                },
            )
            raise PermissionDenied("You are not an active member of that organization.")

        set_tenant_context(session, tenant.id)
        subject = load_subject(session, user_id=identity.user.id, tenant_id=tenant.id)
        if not subject.is_active:
            try:
                from app.services.audit import record_audit_committed

                record_audit_committed(
                    tenant_id=tenant.id,
                    action="AUTHORIZATION_DENIED",
                    actor_user_id=identity.user.id,
                    resource_type="tenant",
                    resource_id=tenant.id,
                    decision="DENY",
                    policy_version=subject.policy_version,
                    reason="ACCOUNT_SUSPENDED" if identity.user.status != "ACTIVE" or subject.status != "ACTIVE" else "MEMBERSHIP_INACTIVE",
                    metadata={"reason_code": "ACCOUNT_SUSPENDED" if identity.user.status != "ACTIVE" else "MEMBERSHIP_INACTIVE"},
                )
            except Exception:  # pragma: no cover - audit must not block auth response
                pass
            raise PermissionDenied("Your membership in this organization is not active.")
        request.state.tenant_id = str(tenant.id)

    request.state.auth_mode = settings.auth_mode
    return RequestContext(
        session=session, identity=identity, subject=subject, tenant=tenant, request=request
    )


def require_tenant(context: RequestContext = Depends(get_context)) -> RequestContext:
    if context.tenant is None or context.subject is None:
        raise AuthenticationError("A tenant context is required. Send the X-Tenant-Id header.")
    return context


def requires(permission: str) -> Callable[..., RequestContext]:
    def dependency(context: RequestContext = Depends(require_tenant)) -> RequestContext:
        assert context.subject is not None
        require_permission(context.subject, permission)
        return context

    return dependency


# --- Rate limiting -----------------------------------------------------------
_buckets: dict[str, list[float]] = defaultdict(list)


def rate_limit(scope: str, limit_per_minute: int | None = None):
    def dependency(context: RequestContext = Depends(get_context)) -> None:
        settings = get_settings()
        limit = limit_per_minute or settings.rate_limit_per_minute
        key = f"{scope}:{context.user.id}"
        now = time.time()
        bucket = _buckets[key]
        while bucket and bucket[0] < now - 60:
            bucket.pop(0)
        if len(bucket) >= limit:
            raise RateLimited(details={"limit": limit, "window_seconds": 60})
        bucket.append(now)

    return dependency


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else None


def user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")
