"""Developer-only testing API.

Mounted only when ``DEV_TESTING_ENABLED`` is true in a non-production,
development-auth process (see :mod:`app.api.router`). Every endpoint additionally
re-checks the configuration and an explicit email allowlist, and every
impersonation / reset writes an audit record.

Nothing here bypasses authorization: the permission explorer calls the same
``evaluate_document`` used by retrieval, and impersonation issues a *real*
development token so the normal identity, membership and policy path runs.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select, text

from app.api.deps import RequestContext, client_ip, get_context
from app.core.config import get_settings
from app.core.errors import NotFound, PermissionDenied, ValidationProblem
from app.core.logging import get_logger
from app.core.security import issue_dev_token
from app.db.session import admin_transaction
from app.models.identity import Tenant, TenantMembership, User
from app.schemas.dev import (
    DevImpersonateRequest,
    DevImpersonateResponse,
    DevManualExecutionRequest,
    DevPermissionCheckRequest,
    DevResetRequest,
    DevRestoreRequest,
    DevSessionResponse,
)
from app.services.audit import record_audit
from app.services.devtest import (
    archive_demo_data,
    evidence_summary,
    is_dev_tester,
    list_batches,
    manual_test_summary,
    permission_trail,
    restore_batch,
    tenant_detail,
    tenant_inventory,
)

router = APIRouter(prefix="/dev", tags=["developer-testing"])
logger = get_logger(__name__)


def require_dev_tester(context: RequestContext = Depends(get_context)) -> RequestContext:
    settings = get_settings()
    if not settings.dev_testing_available:
        # Indistinguishable from a non-existent route when the lab is off.
        raise NotFound("Not found.")
    if not is_dev_tester(context.user, settings):
        logger.warning(
            "dev_testing_denied",
            extra={"extra_fields": {"user_id": str(context.user.id)}},
        )
        raise PermissionDenied(
            "The developer testing lab is restricted to configured identities "
            "(DEV_TESTING_IDENTITIES)."
        )
    return context


@router.get("/session", response_model=DevSessionResponse)
def dev_session(context: RequestContext = Depends(require_dev_tester)) -> DevSessionResponse:
    settings = get_settings()
    with admin_transaction() as admin:
        tenant_count = admin.execute(text("SELECT count(*) FROM tenants")).scalar_one()
    warnings: list[str] = []
    if not settings.dev_testing_identity_emails:
        warnings.append("DEV_TESTING_IDENTITIES is empty, so no identity can use the lab.")
    return DevSessionResponse(
        enabled=True,
        environment=settings.environment,
        auth_mode=settings.auth_mode,
        tester={
            "id": str(context.user.id),
            "email": context.user.email,
            "display_name": context.user.display_name,
        },
        identity_allowlist=sorted(settings.dev_testing_identity_emails),
        tenant_count=int(tenant_count),
        warnings=warnings,
    )


@router.get("/inventory", response_model=dict)
def dev_inventory(context: RequestContext = Depends(require_dev_tester)) -> dict:
    with admin_transaction() as admin:
        tenants = tenant_inventory(admin)
    return {
        "items": tenants,
        "total": len(tenants),
        "organization_count": len(tenants),
        "source": "tenant_inventory (schema-owner read; gated by DEV_TESTING_IDENTITIES)",
        "generated_at": datetime.now(tz=UTC).isoformat(),
    }


@router.get("/tenants/{tenant_id}", response_model=dict)
def dev_tenant(
    tenant_id: uuid.UUID, context: RequestContext = Depends(require_dev_tester)
) -> dict:
    with admin_transaction() as admin:
        detail = tenant_detail(admin, tenant_id)
    if not detail:
        raise NotFound("Organization not found.")
    return detail


@router.post("/impersonate", response_model=DevImpersonateResponse)
def dev_impersonate(
    payload: DevImpersonateRequest,
    context: RequestContext = Depends(require_dev_tester),
) -> DevImpersonateResponse:
    """Issue a real development token for a seeded identity.

    The token is a normal short-lived token: every subsequent request runs the
    standard verification, membership and policy checks. The action is audited
    in the target organization.
    """
    with admin_transaction() as admin:
        target = admin.get(User, payload.user_id)
        if target is None:
            raise NotFound("User not found.")
        memberships = admin.execute(
            select(TenantMembership, Tenant)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .where(TenantMembership.user_id == target.id)
        ).all()
        if target.status != "ACTIVE":
            raise ValidationProblem("This account is suspended and cannot be impersonated.")
        active = [(m, t) for m, t in memberships if m.status == "ACTIVE"]
        if not active:
            raise ValidationProblem("This user has no active organization membership.")

        token, ttl = issue_dev_token(user_id=target.id, email=target.email)
        for membership, tenant in active:
            record_audit(
                admin,
                tenant_id=tenant.id,
                action="DEV_IMPERSONATION",
                actor_user_id=context.user.id,
                resource_type="user",
                resource_id=target.id,
                decision="ALLOW",
                reason=payload.reason[:200],
                metadata={
                    "target_email": target.email,
                    "tester_email": context.user.email,
                    "ip": client_ip(context.request) or "",
                },
            )
        logger.warning(
            "dev_impersonation",
            extra={
                "extra_fields": {
                    "tester": context.user.email,
                    "target": target.email,
                }
            },
        )
        return DevImpersonateResponse(
            access_token=token,
            expires_in=ttl,
            user={
                "id": str(target.id),
                "email": target.email,
                "display_name": target.display_name,
                "status": target.status,
            },
            memberships=[
                {
                    "id": str(tenant.id),
                    "slug": tenant.slug,
                    "name": tenant.name,
                    "status": tenant.status,
                    "membership_status": membership.status,
                    "department": membership.department,
                }
                for membership, tenant in active
            ],
            audit_recorded=True,
        )


@router.post("/permission-check", response_model=dict)
def dev_permission_check(
    payload: DevPermissionCheckRequest,
    context: RequestContext = Depends(require_dev_tester),
) -> dict:
    """Explain a real authorization decision step by step.

    Returns metadata and decisions only — never chunk or document content.
    """
    with admin_transaction() as admin:
        trail = permission_trail(
            admin, user_id=payload.user_id, document_id=payload.document_id
        )
    if not trail:
        raise NotFound("User or document not found.")
    return trail


@router.get("/evidence", response_model=dict)
def dev_evidence(context: RequestContext = Depends(require_dev_tester)) -> dict:
    with admin_transaction() as admin:
        return evidence_summary(admin)


@router.get("/manual-tests/summary", response_model=dict)
def dev_manual_tests(context: RequestContext = Depends(require_dev_tester)) -> dict:
    """Persisted manual-test counters, latest/previous result and history."""
    with admin_transaction() as admin:
        return manual_test_summary(admin)


@router.post("/manual-tests/executions", response_model=dict, status_code=201)
def dev_record_manual_test(
    payload: DevManualExecutionRequest,
    context: RequestContext = Depends(require_dev_tester),
) -> dict:
    """Record one completed manual case execution.

    The caller must confirm that the case was actually executed. Every call is a
    new row: rerunning a failed case never changes its previous result, and a
    code change alone never turns FAIL into PASS.
    """
    if not payload.confirm:
        raise ValidationProblem("Set confirm=true after executing the case.")
    settings = get_settings()
    with admin_transaction() as admin:
        membership = admin.execute(
            text(
                """
                SELECT tenant_id FROM tenant_memberships
                WHERE user_id = :uid AND status = 'ACTIVE'
                ORDER BY created_at LIMIT 1
                """
            ),
            {"uid": context.user.id},
        ).scalar_one_or_none()
        if membership is None:
            raise ValidationProblem("The tester has no active organization membership.")
        execution_id = uuid.uuid4()
        row = admin.execute(
            text(
                """
                INSERT INTO manual_test_executions
                    (id, case_id, category, severity, status, tenant_id,
                     executed_by_user_id, executed_by_email, environment,
                     evidence_ref, notes)
                VALUES
                    (:id, :case_id, :category, :severity, :status, :tenant_id,
                     :user_id, :email, :environment, :evidence_ref, :notes)
                RETURNING id, case_id, category, severity, status, executed_at
                """
            ),
            {
                "id": execution_id,
                "case_id": payload.case_id,
                "category": payload.category,
                "severity": payload.severity,
                "status": payload.status,
                "tenant_id": membership,
                "user_id": context.user.id,
                "email": context.user.email,
                "environment": settings.environment,
                "evidence_ref": payload.evidence_ref,
                "notes": payload.notes,
            },
        ).mappings().one()
        record_audit(
            admin,
            tenant_id=membership,
            action="DEV_MANUAL_TEST_RECORDED",
            actor_user_id=context.user.id,
            resource_type="manual_test_case",
            resource_id=payload.case_id,
            decision="ALLOW" if payload.status == "PASS" else "DENY",
            reason=payload.status,
            metadata={
                "case_id": payload.case_id,
                "category": payload.category,
                "severity": payload.severity,
                "evidence_ref": payload.evidence_ref or "",
            },
        )
    return {
        "execution": {
            "id": str(row["id"]),
            "case_id": row["case_id"],
            "category": row["category"],
            "severity": row["severity"],
            "status": row["status"],
            "executed_at": row["executed_at"].isoformat(),
            "executed_by_email": context.user.email,
            "environment": settings.environment,
            "evidence_ref": payload.evidence_ref,
            "notes": payload.notes,
        }
    }


@router.post("/reset", response_model=dict)
def dev_reset(
    payload: DevResetRequest,
    context: RequestContext = Depends(require_dev_tester),
) -> dict:
    """Archive demonstration records into a reversible batch.

    Only demonstration data is moved: seeded audit events, conversations,
    retrieval events, authorization decisions and evaluation runs. Documents,
    ACLs, memberships, roles, groups, users, datasets and cases are preserved.
    """
    if not payload.confirm:
        raise ValidationProblem("Set confirm=true to archive demonstration data.")
    with admin_transaction() as admin:
        tenant_ids = payload.tenant_ids
        if tenant_ids:
            existing = {
                row[0]
                for row in admin.execute(
                    select(Tenant.id).where(Tenant.id.in_(tenant_ids))
                ).all()
            }
            missing = [str(item) for item in tenant_ids if item not in existing]
            if missing:
                raise ValidationProblem(f"Unknown organization id(s): {', '.join(missing)}")
        result = archive_demo_data(
            admin,
            actor_user_id=context.user.id,
            actor_email=context.user.email,
            tenant_ids=tenant_ids,
            include_application_audit=payload.include_application_audit,
        )
        # Record the reset itself as a live application event.
        targets = tenant_ids or [
            row[0] for row in admin.execute(select(Tenant.id)).all()
        ]
        for tenant_id in targets:
            record_audit(
                admin,
                tenant_id=tenant_id,
                action="DEV_DEMO_DATA_RESET",
                actor_user_id=context.user.id,
                resource_type="demo_reset_batch",
                resource_id=result["batch_id"],
                decision="ALLOW",
                reason="demonstration_records_archived",
                metadata={
                    "deleted": result["deleted"],
                    "include_application_audit": payload.include_application_audit,
                },
            )
    return {
        **result,
        "reversible": True,
        "restore_endpoint": f"/api/v1/dev/reset/{result['batch_id']}/restore",
        "preserved": [
            "tenants",
            "users",
            "tenant_memberships",
            "roles",
            "role_permissions",
            "user_roles",
            "groups",
            "group_memberships",
            "documents",
            "document_access_policies",
            "document_chunks",
            "evaluation_datasets",
            "evaluation_cases",
        ],
    }


@router.get("/reset/batches", response_model=dict)
def dev_reset_batches(context: RequestContext = Depends(require_dev_tester)) -> dict:
    with admin_transaction() as admin:
        return {"items": list_batches(admin)}


@router.post("/reset/{batch_id}/restore", response_model=dict)
def dev_restore(
    batch_id: uuid.UUID,
    payload: DevRestoreRequest,
    context: RequestContext = Depends(require_dev_tester),
) -> dict:
    if not payload.confirm:
        raise ValidationProblem("Set confirm=true to restore an archived batch.")
    with admin_transaction() as admin:
        batch = admin.execute(
            text("SELECT id, restored_at FROM demo_reset_batches WHERE id = :id"),
            {"id": batch_id},
        ).mappings().first()
        if batch is None:
            raise NotFound("Reset batch not found.")
        if batch["restored_at"] is not None:
            raise ValidationProblem("This batch has already been restored.")
        restored = restore_batch(admin, batch_id)
        record_audit(
            admin,
            tenant_id=admin.execute(select(Tenant.id).limit(1)).scalar_one(),
            action="DEV_DEMO_DATA_RESTORED",
            actor_user_id=context.user.id,
            resource_type="demo_reset_batch",
            resource_id=batch_id,
            decision="ALLOW",
            metadata={"restored": restored},
        )
    return {"batch_id": str(batch_id), "restored": restored, "restored_at": datetime.now(tz=UTC).isoformat()}
