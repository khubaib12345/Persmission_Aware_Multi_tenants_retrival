"""Developer-testing inspection and reversible demonstration-data reset.

This module is deliberately *read-only* with respect to authorization data. The
only writes it performs are:

* an audit record for each developer impersonation / reset, and
* moving demonstration rows into ``archived_demo_records`` (reversible).

It never edits documents, policies, memberships, roles, groups or users, and it
never returns document content. All inspection queries run on the schema-owner
connection because their whole purpose is to compare the cross-tenant ground
truth with what the restricted runtime role and policy engine allow.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.documents import Document, DocumentAccessPolicy
from app.models.identity import User
from app.services.audit import record_audit
from app.services.policy import (
    CLASSIFICATION_PERMISSION,
    evaluate_document,
    load_subject,
)

# Rows that represent *demonstration* rather than evidence produced by the
# developer. Protected data (tenants, users, memberships, roles, groups,
# documents, ACLs, chunks, datasets, cases) is never touched.
ARCHIVE_ORDER: list[tuple[str, str]] = [
    ("message_citations", "TRUE"),
    ("messages", "TRUE"),
    ("conversations", "TRUE"),
    ("evaluation_results", "TRUE"),
    ("evaluation_runs", "TRUE"),
    ("retrieval_events", "TRUE"),
    ("authorization_decisions", "TRUE"),
    ("manual_test_executions", "TRUE"),
    ("permission_change_history", "TRUE"),
    ("audit_events", "origin = 'SEEDED'"),
]

RESTORE_ORDER = list(reversed(ARCHIVE_ORDER))


def is_dev_tester(user: User, settings: Settings) -> bool:
    allowlist = settings.dev_testing_identity_emails
    if not allowlist:
        return False
    return user.email.lower() in allowlist


# ---------------------------------------------------------------------------
# Inventory (cross-tenant, ground truth)
# ---------------------------------------------------------------------------
def tenant_inventory(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT t.id, t.slug, t.name, t.industry, t.region, t.status,
                   (SELECT count(*) FROM tenant_memberships m
                     WHERE m.tenant_id = t.id AND m.status = 'ACTIVE') AS active_members,
                   (SELECT count(*) FROM tenant_memberships m
                     WHERE m.tenant_id = t.id) AS memberships,
                   (SELECT count(*) FROM users u
                      JOIN tenant_memberships m ON m.user_id = u.id
                     WHERE m.tenant_id = t.id AND u.status = 'SUSPENDED') AS suspended_users,
                   (SELECT count(*) FROM documents d
                     WHERE d.tenant_id = t.id AND d.deleted_at IS NULL) AS documents,
                   (SELECT count(*) FROM documents d
                     WHERE d.tenant_id = t.id AND d.deleted_at IS NULL
                       AND d.index_status = 'INDEXED') AS indexed_documents,
                   (SELECT count(*) FROM document_chunks c WHERE c.tenant_id = t.id) AS chunks,
                   (SELECT count(*) FROM roles r WHERE r.tenant_id = t.id) AS roles,
                   (SELECT count(*) FROM groups g WHERE g.tenant_id = t.id) AS groups,
                   (SELECT count(*) FROM conversations c
                     WHERE c.tenant_id = t.id AND c.deleted_at IS NULL) AS conversations,
                   (SELECT count(*) FROM audit_events a
                     WHERE a.tenant_id = t.id AND a.origin = 'APPLICATION') AS live_audit_events,
                   (SELECT count(*) FROM audit_events a
                     WHERE a.tenant_id = t.id AND a.origin = 'SEEDED') AS seeded_audit_events,
                   (SELECT count(*) FROM evaluation_runs e WHERE e.tenant_id = t.id) AS evaluation_runs,
                   (SELECT count(*) FROM retrieval_events v WHERE v.tenant_id = t.id) AS retrieval_events
            FROM tenants t
            ORDER BY t.name
            """
        )
    ).mappings().all()

    classifications = session.execute(
        text(
            """
            SELECT tenant_id, classification, count(*) AS total
            FROM documents WHERE deleted_at IS NULL
            GROUP BY tenant_id, classification
            """
        )
    ).mappings().all()
    by_tenant: dict[uuid.UUID, dict[str, int]] = {}
    for row in classifications:
        by_tenant.setdefault(row["tenant_id"], {})[row["classification"]] = int(row["total"])

    departments = session.execute(
        text(
            """
            SELECT tenant_id, array_agg(DISTINCT department ORDER BY department) AS names
            FROM tenant_memberships WHERE department IS NOT NULL
            GROUP BY tenant_id
            """
        )
    ).mappings().all()
    dept_map = {row["tenant_id"]: list(row["names"]) for row in departments}

    return [
        {
            "id": str(row["id"]),
            "slug": row["slug"],
            "name": row["name"],
            "industry": row["industry"],
            "region": row["region"],
            "status": row["status"],
            "active_members": int(row["active_members"]),
            "memberships": int(row["memberships"]),
            "suspended_users": int(row["suspended_users"]),
            "documents": int(row["documents"]),
            "indexed_documents": int(row["indexed_documents"]),
            "chunks": int(row["chunks"]),
            "roles": int(row["roles"]),
            "groups": int(row["groups"]),
            "conversations": int(row["conversations"]),
            "live_audit_events": int(row["live_audit_events"]),
            "seeded_audit_events": int(row["seeded_audit_events"]),
            "evaluation_runs": int(row["evaluation_runs"]),
            "retrieval_events": int(row["retrieval_events"]),
            "departments": dept_map.get(row["id"], []),
            "classifications": by_tenant.get(row["id"], {}),
        }
        for row in rows
    ]


def tenant_detail(session: Session, tenant_id: uuid.UUID) -> dict[str, Any]:
    tenant = session.execute(
        text("SELECT id, slug, name, industry, region, status FROM tenants WHERE id = :id"),
        {"id": tenant_id},
    ).mappings().first()
    if tenant is None:
        return {}

    users = session.execute(
        text(
            """
            SELECT u.id, u.email, u.display_name, u.status AS account_status,
                   u.is_platform_admin, m.status AS membership_status, m.department, m.title,
                   m.permission_version,
                   coalesce((SELECT array_agg(DISTINCT r.name ORDER BY r.name)
                               FROM user_roles ur JOIN roles r ON r.id = ur.role_id
                              WHERE ur.user_id = u.id AND ur.tenant_id = m.tenant_id), '{}') AS roles,
                   coalesce((SELECT array_agg(DISTINCT g.name ORDER BY g.name)
                               FROM group_memberships gm JOIN groups g ON g.id = gm.group_id
                              WHERE gm.user_id = u.id AND gm.tenant_id = m.tenant_id), '{}') AS groups
            FROM users u
            JOIN tenant_memberships m ON m.user_id = u.id
            WHERE m.tenant_id = :tid
            ORDER BY u.email
            """
        ),
        {"tid": tenant_id},
    ).mappings().all()

    documents = session.execute(
        text(
            """
            SELECT d.id, d.title, d.department, d.classification, d.status, d.index_status,
                   d.chunk_count, d.owner_user_id, d.external_ref,
                   p.policy_version, p.requires_explicit_grant,
                   coalesce(p.allowed_roles, '{}') AS allowed_roles,
                   coalesce(p.allowed_groups, '{}') AS allowed_groups,
                   coalesce(p.allowed_departments, '{}') AS allowed_departments,
                   coalesce(p.denied_roles, '{}') AS denied_roles,
                   coalesce(array_length(p.allowed_user_ids, 1), 0) AS allowed_user_count,
                   coalesce(array_length(p.denied_user_ids, 1), 0) AS denied_user_count
            FROM documents d
            LEFT JOIN document_access_policies p
              ON p.document_id = d.id AND p.tenant_id = d.tenant_id
            WHERE d.tenant_id = :tid AND d.deleted_at IS NULL
            ORDER BY d.classification, d.title
            """
        ),
        {"tid": tenant_id},
    ).mappings().all()

    roles = session.execute(
        text(
            """
            SELECT r.id, r.name, r.description, r.is_system,
                   coalesce((SELECT array_agg(rp.permission_code ORDER BY rp.permission_code)
                               FROM role_permissions rp WHERE rp.role_id = r.id), '{}') AS permissions
            FROM roles r WHERE r.tenant_id = :tid ORDER BY r.name
            """
        ),
        {"tid": tenant_id},
    ).mappings().all()

    groups = session.execute(
        text(
            """
            SELECT g.id, g.name, g.description,
                   (SELECT count(*) FROM group_memberships gm WHERE gm.group_id = g.id) AS member_count
            FROM groups g WHERE g.tenant_id = :tid ORDER BY g.name
            """
        ),
        {"tid": tenant_id},
    ).mappings().all()

    return {
        "tenant": {
            "id": str(tenant["id"]),
            "slug": tenant["slug"],
            "name": tenant["name"],
            "industry": tenant["industry"],
            "region": tenant["region"],
            "status": tenant["status"],
        },
        "users": [
            {
                "id": str(row["id"]),
                "email": row["email"],
                "display_name": row["display_name"],
                "account_status": row["account_status"],
                "membership_status": row["membership_status"],
                "is_platform_admin": bool(row["is_platform_admin"]),
                "department": row["department"],
                "title": row["title"],
                "permission_version": int(row["permission_version"]),
                "roles": list(row["roles"] or []),
                "groups": list(row["groups"] or []),
            }
            for row in users
        ],
        "documents": [
            {
                "id": str(row["id"]),
                "title": row["title"],
                "department": row["department"],
                "classification": row["classification"],
                "status": row["status"],
                "index_status": row["index_status"],
                "chunk_count": int(row["chunk_count"]),
                "owner_user_id": str(row["owner_user_id"]) if row["owner_user_id"] else None,
                "external_ref": row["external_ref"],
                "policy_version": row["policy_version"],
                "requires_explicit_grant": bool(row["requires_explicit_grant"]),
                "allowed_roles": list(row["allowed_roles"] or []),
                "allowed_groups": list(row["allowed_groups"] or []),
                "allowed_departments": list(row["allowed_departments"] or []),
                "denied_roles": list(row["denied_roles"] or []),
                "allowed_user_count": int(row["allowed_user_count"] or 0),
                "denied_user_count": int(row["denied_user_count"] or 0),
            }
            for row in documents
        ],
        "roles": [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "description": row["description"],
                "is_system": bool(row["is_system"]),
                "permissions": list(row["permissions"] or []),
            }
            for row in roles
        ],
        "groups": [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "description": row["description"],
                "member_count": int(row["member_count"]),
            }
            for row in groups
        ],
        "generated_at": datetime.now(tz=UTC).isoformat(),
    }


# ---------------------------------------------------------------------------
# Permission trail
# ---------------------------------------------------------------------------
def permission_trail(
    session: Session, *, user_id: uuid.UUID, document_id: uuid.UUID
) -> dict[str, Any]:
    user = session.get(User, user_id)
    document = session.get(Document, document_id)
    if user is None or document is None:
        return {}

    policy = session.execute(
        text(
            """
            SELECT * FROM document_access_policies
            WHERE document_id = :doc_id AND tenant_id = :tenant_id
            """
        ),
        {"doc_id": document.id, "tenant_id": document.tenant_id},
    ).mappings().first()
    policy_obj: DocumentAccessPolicy | None = None
    if policy is not None:
        policy_obj = session.query(DocumentAccessPolicy).filter_by(id=policy["id"]).one()

    membership = session.execute(
        text(
            """
            SELECT status, department, permission_version FROM tenant_memberships
            WHERE user_id = :uid AND tenant_id = :tid
            """
        ),
        {"uid": user_id, "tid": document.tenant_id},
    ).mappings().first()

    roles = session.execute(
        text(
            """
            SELECT array_agg(DISTINCT r.name ORDER BY r.name) AS names
            FROM user_roles ur JOIN roles r ON r.id = ur.role_id
            WHERE ur.user_id = :uid AND ur.tenant_id = :tid
            """
        ),
        {"uid": user_id, "tid": document.tenant_id},
    ).scalar_one()
    groups = session.execute(
        text(
            """
            SELECT array_agg(DISTINCT g.name ORDER BY g.name) AS names
            FROM group_memberships gm JOIN groups g ON g.id = gm.group_id
            WHERE gm.user_id = :uid AND gm.tenant_id = :tid
            """
        ),
        {"uid": user_id, "tid": document.tenant_id},
    ).scalar_one()

    role_list = list(roles or [])
    group_list = list(groups or [])
    subject = None
    subject_error = None
    if membership is not None:
        try:
            subject = load_subject(session, user_id=user_id, tenant_id=document.tenant_id)
        except Exception as exc:  # pragma: no cover - defensive
            subject_error = type(exc).__name__

    decision = (
        evaluate_document(subject, document, policy_obj)
        if subject is not None
        else None
    )

    required_permission = CLASSIFICATION_PERMISSION.get(document.classification)
    deny_users = set(policy["denied_user_ids"] or []) if policy is not None else set()
    deny_roles = set(policy["denied_roles"] or []) if policy is not None else set()
    allow_roles = set(policy["allowed_roles"] or []) if policy is not None else set()
    allow_groups = set(policy["allowed_groups"] or []) if policy is not None else set()
    allow_departments = set(policy["allowed_departments"] or []) if policy is not None else set()
    allow_users = set(policy["allowed_user_ids"] or []) if policy is not None else set()
    explicit = bool(policy["requires_explicit_grant"]) if policy is not None else False

    steps = [
        {
            "step": "Identity verified",
            "detail": f"Authenticated subject {user.email}",
            "passed": True,
        },
        {
            "step": "Account active",
            "detail": f"users.status = {user.status}",
            "passed": user.status == "ACTIVE",
        },
        {
            "step": "Tenant membership exists",
            "detail": f"membership in tenant {document.tenant_id}",
            "passed": membership is not None,
        },
        {
            "step": "Membership active",
            "detail": f"tenant_memberships.status = {membership['status'] if membership else 'MISSING'}",
            "passed": bool(membership) and membership["status"] == "ACTIVE",
        },
        {
            "step": "Same tenant as document",
            "detail": f"document.tenant_id = {document.tenant_id}",
            "passed": document.tenant_id == (subject.tenant_id if subject else None),
        },
        {
            "step": "Document retrievable",
            "detail": f"status = {document.status}, deleted_at = {document.deleted_at}",
            "passed": document.status == "ACTIVE" and document.deleted_at is None,
        },
        {
            "step": "Access policy present",
            "detail": policy["policy_version"] if policy is not None else "no policy row",
            "passed": policy is not None,
        },
        {
            "step": "No explicit deny",
            "detail": (
                f"denied users {len(deny_users)}, denied roles {sorted(deny_roles)}"
            ),
            "passed": user_id not in deny_users and not (set(role_list) & deny_roles),
        },
        {
            "step": "Classification permission",
            "detail": (
                f"{document.classification} requires {required_permission}"
                if required_permission
                else "no classification permission required"
            ),
            "passed": required_permission is None
            or (subject is not None and required_permission in subject.permissions),
        },
        {
            "step": "Grant matched",
            "detail": (
                f"roles {sorted(allow_roles)} · groups {sorted(allow_groups)} · "
                f"departments {sorted(allow_departments)} · users {len(allow_users)}"
            ),
            "passed": bool(
                (user_id in allow_users)
                or (set(role_list) & allow_roles)
                or (set(group_list) & allow_groups)
                or (
                    membership is not None
                    and membership["department"] in allow_departments
                )
            ),
        },
    ]

    return {
        "user": {
            "id": str(user.id),
            "email": user.email,
            "display_name": user.display_name,
            "status": user.status,
        },
        "document": {
            "id": str(document.id),
            "title": document.title,
            "classification": document.classification,
            "department": document.department,
            "status": document.status,
        },
        "policy": {
            "present": policy is not None,
            "policy_version": policy["policy_version"] if policy is not None else None,
            "requires_explicit_grant": explicit,
            "allowed_roles": sorted(allow_roles),
            "allowed_groups": sorted(allow_groups),
            "allowed_departments": sorted(allow_departments),
            "allowed_user_count": len(allow_users),
            "denied_roles": sorted(deny_roles),
            "denied_user_count": len(deny_users),
        },
        "subject": {
            "roles": role_list,
            "groups": group_list,
            "department": membership["department"] if membership else None,
            "permissions": sorted(subject.permissions) if subject else [],
            "policy_version": subject.policy_version if subject else None,
            "load_error": subject_error,
        },
        "steps": steps,
        "allowed": bool(decision.allowed) if decision else False,
        "reason": decision.reason if decision else "subject_not_resolvable",
        "policy_version": decision.policy_version if decision else None,
        "evaluated_at": datetime.now(tz=UTC).isoformat(),
    }


# ---------------------------------------------------------------------------
# Reversible demonstration-data reset
# ---------------------------------------------------------------------------
def _reset_filter(table: str, tenant_ids: list[uuid.UUID] | None) -> tuple[str, dict[str, Any]]:
    if not tenant_ids:
        return "TRUE", {}
    if table == "evaluation_results":
        return (
            "run_id IN (SELECT id FROM evaluation_runs WHERE tenant_id = ANY(:tenant_ids))",
            {"tenant_ids": tenant_ids},
        )
    return "tenant_id = ANY(:tenant_ids)", {"tenant_ids": tenant_ids}


def archive_demo_data(
    session: Session,
    *,
    actor_user_id: uuid.UUID,
    actor_email: str,
    tenant_ids: list[uuid.UUID] | None = None,
    include_application_audit: bool = False,
) -> dict[str, Any]:
    batch_id = uuid.uuid4()
    session.execute(
        text(
            """
            INSERT INTO demo_reset_batches (id, actor_user_id, actor_email, scope, summary)
            VALUES (:id, :actor, :email, CAST(:scope AS jsonb), '{}'::jsonb)
            """
        ),
        {
            "id": batch_id,
            "actor": actor_user_id,
            "email": actor_email,
            "scope": json.dumps(
                {"tenant_ids": [str(t) for t in tenant_ids] if tenant_ids else "ALL"}
            ),
        },
    )

    summary: dict[str, int] = {}
    for table, extra_filter in ARCHIVE_ORDER:
        if table == "audit_events" and include_application_audit:
            # One-time clean baseline: archive activity generated by automated
            # suites and agent probes as well as the seeded demonstration rows.
            extra_filter = "origin IN ('SEEDED','APPLICATION')"
        tenant_filter, params = _reset_filter(table, tenant_ids)
        where = f"({extra_filter}) AND ({tenant_filter})"
        session.execute(
            text(
                f"""
                INSERT INTO archived_demo_records (batch_id, table_name, row_id, payload)
                SELECT :batch, :table, t.id, to_jsonb(t)
                FROM {table} t
                WHERE {where}
                """
            ),
            {"batch": batch_id, "table": table, **params},
        )
        deleted = session.execute(
            text(f"DELETE FROM {table} t WHERE {where}"),
            params,
        )
        summary[table] = int(deleted.rowcount or 0)

    session.execute(
        text("UPDATE demo_reset_batches SET summary = CAST(:summary AS jsonb) WHERE id = :id"),
        {"summary": json.dumps(summary), "id": batch_id},
    )
    return {"batch_id": str(batch_id), "deleted": summary}


def restore_batch(session: Session, batch_id: uuid.UUID) -> dict[str, int]:
    restored: dict[str, int] = {}
    for table, _ in RESTORE_ORDER:
        result = session.execute(
            text(
                f"""
                INSERT INTO {table}
                SELECT (jsonb_populate_record(NULL::{table}, a.payload)).*
                FROM archived_demo_records a
                WHERE a.batch_id = :batch AND a.table_name = :table AND a.restored = false
                ON CONFLICT DO NOTHING
                """
            ),
            {"batch": batch_id, "table": table},
        )
        restored[table] = int(result.rowcount or 0)
    session.execute(
        text(
            """
            UPDATE archived_demo_records SET restored = true WHERE batch_id = :batch;
            """
        ),
        {"batch": batch_id},
    )
    session.execute(
        text("UPDATE demo_reset_batches SET restored_at = now() WHERE id = :batch"),
        {"batch": batch_id},
    )
    return restored


def list_batches(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            """
            SELECT id, created_at, actor_email, scope, summary, restored_at
            FROM demo_reset_batches ORDER BY created_at DESC LIMIT 25
            """
        )
    ).mappings().all()
    return [
        {
            "batch_id": str(row["id"]),
            "created_at": row["created_at"].isoformat() if row["created_at"] else None,
            "actor_email": row["actor_email"],
            "scope": row["scope"],
            "summary": row["summary"],
            "restored_at": row["restored_at"].isoformat() if row["restored_at"] else None,
        }
        for row in rows
    ]


def evidence_summary(session: Session) -> dict[str, Any]:
    """Counts that keep seeded demonstration separate from real execution."""
    counts = session.execute(
        text(
            """
            SELECT
              (SELECT count(*) FROM audit_events WHERE origin = 'SEEDED') AS seeded_audit_events,
              (SELECT count(*) FROM audit_events WHERE origin = 'APPLICATION') AS application_audit_events,
              (SELECT count(*) FROM conversations) AS conversations,
              (SELECT count(*) FROM retrieval_events) AS retrieval_events,
              (SELECT count(*) FROM evaluation_runs) AS evaluation_runs,
              (SELECT count(*) FROM evaluation_results) AS evaluation_results,
              (SELECT count(*) FROM manual_test_executions) AS manual_test_executions,
              (SELECT count(*) FROM archived_demo_records) AS archived_records
            """
        )
    ).mappings().first()

    runs = session.execute(
        text(
            """
            SELECT e.id, e.run_type, e.gate_status, e.created_at, e.finished_at,
                   e.created_by, u.email AS executed_by_email,
                   (SELECT count(*) FROM evaluation_results r WHERE r.run_id = e.id) AS results
            FROM evaluation_runs e LEFT JOIN users u ON u.id = e.created_by
            ORDER BY e.created_at DESC LIMIT 25
            """
        )
    ).mappings().all()

    batches = list_batches(session)
    return {
        "counts": {key: int(value or 0) for key, value in dict(counts).items()},
        "runs": [
            {
                "id": str(row["id"]),
                "run_type": row["run_type"],
                "gate_status": row["gate_status"],
                "created_at": row["created_at"].isoformat() if row["created_at"] else None,
                "finished_at": row["finished_at"].isoformat() if row["finished_at"] else None,
                "executed_by_email": row["executed_by_email"],
                "evidence_kind": "EXECUTED" if row["created_by"] else "UNATTRIBUTED",
                "result_count": int(row["results"] or 0),
            }
            for row in runs
        ],
        "reset_batches": batches,
        "generated_at": datetime.now(tz=UTC).isoformat(),
    }


def manual_test_summary(session: Session) -> dict[str, Any]:
    """Latest-per-case counters and full execution history.

    Counters are computed from persisted rows only. A rerun inserts a new row;
    earlier results are never overwritten. ``latest`` is the newest execution
    for each case id, and ``previous`` is the execution before it.
    """
    rows = session.execute(
        text(
            """
            SELECT id, case_id, category, severity, status, tenant_id,
                   executed_by_user_id, executed_by_email, environment,
                   evidence_ref, notes, executed_at
            FROM manual_test_executions
            ORDER BY executed_at DESC, id DESC
            LIMIT 2000
            """
        )
    ).mappings().all()

    def serialise(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "case_id": row["case_id"],
            "category": row["category"],
            "severity": row["severity"],
            "status": row["status"],
            "tenant_id": str(row["tenant_id"]) if row["tenant_id"] else None,
            "executed_by_email": row["executed_by_email"],
            "environment": row["environment"],
            "evidence_ref": row["evidence_ref"],
            "notes": row["notes"],
            "executed_at": row["executed_at"].isoformat() if row["executed_at"] else None,
        }

    by_case: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_case.setdefault(row["case_id"], []).append(serialise(row))

    cases: list[dict[str, Any]] = []
    for case_id, history in by_case.items():
        cases.append(
            {
                "case_id": case_id,
                "category": history[0]["category"],
                "latest": history[0],
                "previous": history[1] if len(history) > 1 else None,
                "execution_count": len(history),
            }
        )
    cases.sort(key=lambda item: item["latest"]["executed_at"] or "", reverse=True)

    latest_statuses = [item["latest"]["status"] for item in cases]
    evaluation_runs = session.execute(text("SELECT count(*) FROM evaluation_runs")).scalar_one()
    return {
        "counts": {
            "manual_security_experiments": len(cases),
            "test_cases_executed": len(rows),
            "passed_cases": latest_statuses.count("PASS"),
            "failed_cases": latest_statuses.count("FAIL"),
            "blocked_cases": latest_statuses.count("BLOCKED"),
            "needs_investigation_cases": latest_statuses.count("NEEDS_INVESTIGATION"),
            "critical_violations": sum(
                1
                for item in cases
                if item["latest"]["status"] == "FAIL"
                and item["latest"]["severity"] == "CRITICAL"
            ),
            "manual_evaluation_runs": int(evaluation_runs or 0),
        },
        "cases": cases[:200],
        "recent": [serialise(row) for row in rows[:100]],
        "last_executed_at": rows[0]["executed_at"].isoformat() if rows else None,
        "generated_at": datetime.now(tz=UTC).isoformat(),
    }


def record_dev_session(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    target_user_id: uuid.UUID,
    target_email: str,
    request_id: str | None = None,
) -> None:
    record_audit(
        session,
        tenant_id=tenant_id,
        action="DEV_IMPERSONATION",
        actor_user_id=actor_user_id,
        resource_type="user",
        resource_id=target_user_id,
        decision="ALLOW",
        reason="developer_testing_lab",
        metadata={"target_email": target_email, "request_id": request_id},
        request_id=request_id,
    )
