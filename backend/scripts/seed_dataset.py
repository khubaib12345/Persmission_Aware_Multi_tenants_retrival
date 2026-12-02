"""Idempotent ETL of the supplied synthetic dataset into PostgreSQL.

The seeder uses the schema-owner connection because it is a controlled batch
process spanning tenants. Every insert still carries an explicit tenant_id, and
the same access metadata the API would compute. Runtime traffic never uses this
connection.

Usage (from ``backend/``)::

    python -m scripts.seed_dataset
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.base import Base  # noqa: F401 - ensure metadata import
from app.db.session import admin_transaction
from app.models.collaboration import AuditEvent
from app.models.documents import (
    Document,
    DocumentAccessPolicy,
    DocumentStorageObject,
    DocumentVersion,
    IngestionJob,
)
from app.models.evaluation import EvaluationCase, EvaluationDataset
from app.models.identity import Group, Tenant, TenantMembership, User, UserRole
from app.services.audit import record_audit
from app.services.embeddings import embedding_health, get_embedding_provider
from app.services.evaluation import generate_silver_cases
from app.services.ingestion import IngestionService
from app.services.policy import CLASSIFICATION_PERMISSION
from app.services.prompts import ensure_default_prompts
from app.services.provisioning import (
    assign_role,
    ensure_group,
    ensure_membership,
    ensure_permissions,
    ensure_tenant_roles,
    join_group,
)
from app.services.storage import build_object_key, get_storage

logger = get_logger(__name__)
ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "raw" / "enterprise_secure_rag_dataset_v2"
SETTINGS = get_settings()


def read_jsonl(name: str) -> list[dict]:
    with (DATA_DIR / name).open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def seed(reset: bool = False) -> dict[str, int]:
    counts = {"tenants": 0, "users": 0, "documents": 0, "chunks": 0, "audit_events": 0, "security_cases": 0}
    tenants_raw = read_jsonl("tenants.jsonl")
    users_raw = read_jsonl("users.jsonl")
    documents_raw = read_jsonl("documents.jsonl")
    audit_raw = read_jsonl("audit.jsonl") if (DATA_DIR / "audit.jsonl").exists() else read_jsonl("audit_events.jsonl")
    security_raw = read_jsonl("security_test_cases.jsonl")

    if not DATA_DIR.exists():
        raise SystemExit(f"Dataset not found at {DATA_DIR}")

    with admin_transaction() as session:
        ensure_permissions(session)
        ensure_default_prompts(session)

        tenant_map: dict[str, Tenant] = {}
        for record in tenants_raw:
            tenant = session.execute(
                select(Tenant).where(Tenant.slug == record["tenant_id"])
            ).scalar_one_or_none()
            if tenant is None:
                tenant = Tenant(
                    slug=record["tenant_id"],
                    name=record["tenant_name"],
                    industry=record.get("industry"),
                    region=record.get("region"),
                    status=record["status"],
                    settings={"dataset_provenance": "enterprise_secure_rag_dataset_v2"},
                )
                session.add(tenant)
                session.flush()
                counts["tenants"] += 1
            tenant_map[tenant.slug] = tenant
            ensure_tenant_roles(session, tenant.id)

        user_map: dict[str, User] = {}
        for record in users_raw:
            tenant = tenant_map.get(record["tenant_id"])
            if tenant is None:
                continue
            user = session.execute(
                select(User).where(User.external_ref == record["user_id"])
            ).scalar_one_or_none()
            if user is None:
                user = User(
                    external_ref=record["user_id"],
                    email=record["email"],
                    display_name=record["display_name"],
                    status=record["status"],
                    created_at=parse_ts(record.get("created_at")) or datetime.now(tz=UTC),
                )
                session.add(user)
                session.flush()
                counts["users"] += 1
            user_map[record["user_id"]] = user
            membership = ensure_membership(
                session, tenant_id=tenant.id, user=user, department=record.get("department")
            )
            membership.status = "ACTIVE"

            groups = []
            for group_ref in record.get("group_ids", []):
                name = group_ref.split(":", 1)[-1]
                group = ensure_group(session, tenant_id=tenant.id, name=name)
                groups.append(group)
                join_group(session, tenant_id=tenant.id, group_id=group.id, user_id=user.id)

            roles = ensure_tenant_roles(session, tenant.id)
            role = roles.get(record["role"])
            if role is None:
                role = roles["EMPLOYEE"]
            assign_role(session, tenant_id=tenant.id, user_id=user.id, role=role)

        # --------------------------------------------------------------
        # Documents
        # --------------------------------------------------------------
        storage = get_storage()
        ingestion = IngestionService()
        document_map: dict[str, Document] = {}
        for index, record in enumerate(documents_raw, start=1):
            tenant = tenant_map.get(record["tenant_id"])
            if tenant is None:
                continue
            existing = session.execute(
                select(Document).where(Document.external_ref == record["document_id"])
            ).scalar_one_or_none()
            if existing is not None:
                document_map[record["document_id"]] = existing
                continue

            source_path = DATA_DIR / record["file_path"]
            data = source_path.read_bytes()
            import hashlib

            checksum = hashlib.sha256(data).hexdigest()
            owner = user_map.get(record.get("owner_user_id") or "")
            document = Document(
                tenant_id=tenant.id,
                external_ref=record["document_id"],
                title=record["title"],
                document_type=record["document_type"],
                department=record["department"],
                classification=record["classification"],
                owner_user_id=owner.id if owner else None,
                status="PENDING",
                index_status="PENDING",
                current_version=int(record["version"]),
                file_name=source_path.name,
                mime_type="text/markdown",
                size_bytes=len(data),
                checksum_sha256=checksum,
                metadata_json={
                    "dataset_provenance": "enterprise_secure_rag_dataset_v2",
                    "source_file": record["file_path"],
                },
            )
            session.add(document)
            session.flush()

            key = build_object_key(
                tenant_id=tenant.id,
                document_id=document.id,
                version=document.current_version,
                filename=source_path.name,
            )
            storage.put(key, data, "text/markdown")
            session.add(
                DocumentStorageObject(
                    tenant_id=tenant.id,
                    document_id=document.id,
                    version=document.current_version,
                    bucket=storage.bucket,
                    object_key=key,
                    content_type="text/markdown",
                    size_bytes=len(data),
                    checksum_sha256=checksum,
                )
            )
            session.add(
                DocumentVersion(
                    tenant_id=tenant.id,
                    document_id=document.id,
                    version=document.current_version,
                    checksum_sha256=checksum,
                    size_bytes=len(data),
                    change_note="Seeded from supplied dataset",
                )
            )
            session.add(
                DocumentAccessPolicy(
                    tenant_id=tenant.id,
                    document_id=document.id,
                    version=1,
                    classification=record["classification"],
                    allowed_roles=sorted(record["allowed_roles"]),
                    allowed_groups=[],
                    allowed_departments=[],
                    allowed_user_ids=[],
                    denied_user_ids=[],
                    policy_version=f"policy-doc-{document.id.hex[:8]}-v1",
                    requires_explicit_grant=False,
                )
            )
            session.flush()

            job = IngestionJob(
                tenant_id=tenant.id,
                document_id=document.id,
                status="QUEUED",
                stage="queued",
                requested_by=owner.id if owner else None,
            )
            session.add(job)
            session.flush()
            ingestion._process(  # controlled ETL path (see module docstring)
                session,
                document=document,
                job=job,
                data=data,
                filename=source_path.name,
                actor=owner.id if owner else None,
            )
            document_map[record["document_id"]] = document
            counts["documents"] += 1
            counts["chunks"] += document.chunk_count
            if index % 25 == 0:
                print(f"  ingested {index}/{len(documents_raw)} documents")

        # --------------------------------------------------------------
        # Seeded audit events (clearly labelled SEEDED, not real activity)
        # --------------------------------------------------------------
        existing_audit = session.execute(
            select(AuditEvent.id).where(AuditEvent.origin == "SEEDED").limit(1)
        ).first()
        if existing_audit is None:
            for record in audit_raw:
                tenant = tenant_map.get(record["tenant_id"])
                user = user_map.get(record["user_id"])
                if tenant is None:
                    continue
                session.add(
                    AuditEvent(
                        tenant_id=tenant.id,
                        actor_user_id=user.id if user else None,
                        request_id=record.get("request_id", "REQ-SEEDED"),
                        correlation_id=record.get("correlation_id", "CORR-SEEDED"),
                        action=record.get("action", "RETRIEVE_DOCUMENT"),
                        resource_type="document",
                        resource_id=str(document_map.get(record.get("resource_id", "")).id)
                        if record.get("resource_id") in document_map
                        else record.get("resource_id"),
                        decision=record.get("decision", "NONE"),
                        policy_version=record.get("policy_version", "policy-v1"),
                        origin="SEEDED",
                        source_event_id=record.get("event_id"),
                        metadata_json={"dataset": "enterprise_secure_rag_dataset_v2"},
                        created_at=parse_ts(record.get("timestamp")) or datetime.now(tz=UTC),
                    )
                )
                counts["audit_events"] += 1
            session.flush()

        # --------------------------------------------------------------
        # Security evaluation dataset (starter labels, not gold)
        # --------------------------------------------------------------
        dataset = session.execute(
            select(EvaluationDataset).where(
                EvaluationDataset.name == "supplied-security-test-cases",
                EvaluationDataset.tenant_id.is_(None),
            )
        ).scalar_one_or_none()
        if dataset is None:
            dataset = EvaluationDataset(
                tenant_id=None,
                name="supplied-security-test-cases",
                kind="SECURITY",
                version=1,
                description=(
                    "1,300 authorization cases from enterprise_secure_rag_dataset_v2. "
                    "Expected decisions are synthetic starter labels."
                ),
                provenance={
                    "source": "enterprise_secure_rag_dataset_v2/security_test_cases.jsonl",
                    "label_validation": "consistent with dataset role/status metadata; not a gold benchmark",
                    "human_reviewed": False,
                },
            )
            session.add(dataset)
            session.flush()
            for record in security_raw:
                requested = record.get("requested_document_id")
                session.add(
                    EvaluationCase(
                        dataset_id=dataset.id,
                        case_ref=record["test_id"],
                        question=f"Security case {record['test_id']}: {record['scenario']}",
                        expected_document_ids=[requested] if requested else [],
                        expected_decision=record["expected_decision"],
                        actor_external_ref=record["user_id"],
                        tenant_slug=record["authenticated_tenant_id"],
                        scenario=record["scenario"],
                        validation_status="UNAPPROVED",
                        provenance={
                            "source": "security_test_cases.jsonl",
                            "notes": record.get("notes"),
                        },
                        metadata_json={
                            "requested_document_ref": requested,
                            "authenticated_tenant_slug": record["authenticated_tenant_id"],
                        },
                    )
                )
                counts["security_cases"] += 1
            session.flush()

        # --------------------------------------------------------------
        # SILVER retrieval dataset (machine generated, unapproved)
        # --------------------------------------------------------------
        for slug, tenant in tenant_map.items():
            existing = session.execute(
                select(EvaluationDataset).where(
                    EvaluationDataset.tenant_id == tenant.id,
                    EvaluationDataset.name == "silver-document-questions",
                )
            ).scalar_one_or_none()
            if existing is not None:
                continue
            silver = EvaluationDataset(
                tenant_id=tenant.id,
                name="silver-document-questions",
                kind="SILVER",
                version=1,
                description="Machine-generated single-document retrieval questions. Not human reviewed.",
                provenance={
                    "generator": "template-v1",
                    "human_reviewed": False,
                    "label": "SILVER",
                    "generated_at": datetime.now(tz=UTC).isoformat(),
                },
            )
            session.add(silver)
            session.flush()
            for case in generate_silver_cases(session, tenant_id=tenant.id, per_tenant=15):
                session.add(
                    EvaluationCase(
                        dataset_id=silver.id,
                        case_ref=case["case_ref"],
                        question=case["question"],
                        expected_document_ids=case["expected_document_ids"],
                        actor_external_ref=case["actor_external_ref"],
                        tenant_slug=slug,
                        validation_status="UNAPPROVED",
                        provenance=case["provenance"],
                        metadata_json={"dataset_label": "SILVER"},
                    )
                )

        record_audit(
            session,
            tenant_id=next(iter(tenant_map.values())).id,
            action="DATASET_SEEDED",
            actor_user_id=None,
            resource_type="dataset",
            resource_id="enterprise_secure_rag_dataset_v2",
            decision="NONE",
            metadata={"documents": counts["documents"], "chunks": counts["chunks"]},
        )
        session.flush()

    counts["embedding_model"] = get_embedding_provider().name  # type: ignore[assignment]
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the synthetic enterprise dataset.")
    parser.add_argument("--reset", action="store_true", help="Accepted for symmetry; seeding is idempotent.")
    args = parser.parse_args()
    configure_logging()
    print(f"Dataset directory: {DATA_DIR}")
    print(f"Embedding health: {embedding_health()}")
    counts = seed(reset=args.reset)
    print(json.dumps(counts, indent=2))
    print("Seeding complete (idempotent: re-running skips existing records).")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover
        print(f"Seeding failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
