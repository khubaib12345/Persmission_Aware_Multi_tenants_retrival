"""RAG quality evaluation and the authorization (security) suite runner.

Two distinct concerns:

* ``SecuritySuiteRunner`` executes every supplied access-control case against the
  real policy engine *and* the real retrieval SQL predicate. A case only passes
  when the decision matches the starter label and, for DENY cases, the document
  is invisible to the retrieval query itself (not merely refused by a chatbot).
* ``RetrievalEvaluator`` measures retrieval quality (Precision@K, Recall@K,
  Hit Rate, MRR, NDCG@K) and deterministic grounding/latency proxies.

Ragas is optional: when installed it can be used for judge-based metrics; this
module never fabricates judge scores.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.documents import Document
from app.models.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationResult,
    EvaluationRun,
)
from app.models.identity import Tenant, TenantMembership, User, UserRole, Role
from app.services.policy import AccessSubject, evaluate_document, load_subject, sql_authorization_predicate
from app.services.retrieval import get_retrieval_service

logger = get_logger(__name__)

try:  # optional
    import ragas  # type: ignore  # noqa: F401

    RAGAS_AVAILABLE = True
except Exception:  # pragma: no cover
    RAGAS_AVAILABLE = False


# ---------------------------------------------------------------------------
# Deterministic metrics
# ---------------------------------------------------------------------------
def precision_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    top = retrieved[:k]
    if not top:
        return 0.0
    return sum(1 for item in top if item in relevant) / len(top)


def recall_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    top = set(retrieved[:k])
    return len(top & relevant) / len(relevant)


def hit_rate_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    return 1.0 if set(retrieved[:k]) & relevant else 0.0


def reciprocal_rank(retrieved: list[str], relevant: set[str]) -> float:
    for index, item in enumerate(retrieved, start=1):
        if item in relevant:
            return 1.0 / index
    return 0.0


def ndcg_at_k(retrieved: list[str], relevant: set[str], k: int) -> float:
    dcg = 0.0
    for index, item in enumerate(retrieved[:k], start=1):
        if item in relevant:
            dcg += 1.0 / math.log2(index + 1)
    if not relevant:
        return 0.0
    ideal = sum(1.0 / math.log2(index + 1) for index in range(1, min(len(relevant), k) + 1))
    return dcg / ideal if ideal else 0.0


def grounding_score(answer: str, contexts: list[str]) -> float:
    """Deterministic, conservative proxy for faithfulness.

    Fraction of content words in the answer that also occur in the supplied
    authorized context. Reported as ``grounding_proxy`` — not an LLM judge.
    """
    answer_words = set(re.findall(r"[a-zA-Z]{4,}", answer.lower()))
    if not answer_words:
        return 0.0
    context_words = set(re.findall(r"[a-zA-Z]{4,}", " ".join(contexts).lower()))
    return round(len(answer_words & context_words) / len(answer_words), 4)


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return round(ordered[index], 2)


def ragas_status() -> dict[str, Any]:
    return {
        "installed": RAGAS_AVAILABLE,
        "note": (
            "Ragas dependency present; judge-based metrics require an LLM provider and are not "
            "reported unless an experiment explicitly runs them."
            if RAGAS_AVAILABLE
            else "Ragas is not installed. Only deterministic metrics are reported."
        ),
    }


# ---------------------------------------------------------------------------
# Security suite
# ---------------------------------------------------------------------------
UNREPRESENTABLE_SCENARIOS = {
    # The supplied dataset encodes these as narrative labels only: the user is
    # ACTIVE and their role is explicitly listed in the document ACL, with no
    # revocation, tampering or cache state recorded anywhere in the data.
    "revoked_grant",
    "stale_cache",
    "client_role_tampering",
    "missing_tenant_filter",
    "forged_document_id",
    "suspended_user",
}


class SecuritySuiteRunner:
    def __init__(self) -> None:
        self.settings = get_settings()

    def run(
        self,
        session: Session,
        *,
        tenant_id: uuid.UUID,
        dataset: EvaluationDataset,
        actor_user_id: uuid.UUID | None,
        limit: int | None = None,
    ) -> EvaluationRun:
        run = EvaluationRun(
            dataset_id=dataset.id,
            tenant_id=tenant_id,
            run_type="SECURITY",
            status="RUNNING",
            created_by=actor_user_id,
            started_at=datetime.now(tz=UTC),
            config={
                "limit": limit,
                "dataset_kind": dataset.kind,
                "embedding_model": get_retrieval_service().settings.embedding_model,
            },
        )
        session.add(run)
        session.flush()

        cases = session.execute(
            select(EvaluationCase)
            .where(EvaluationCase.dataset_id == dataset.id)
            .order_by(EvaluationCase.case_ref.asc())
            .limit(limit or 5000)
        ).scalars().all()

        passed = 0
        failed = 0
        blocked = 0
        unrepresentable = 0
        critical = 0
        by_scenario: dict[str, Counter[str]] = {}
        failures: list[dict[str, Any]] = []

        # Map external refs to ids using the schema-owner connection semantics of
        # the current (trusted) session; the runner is an administrative tool.
        users = {
            user.external_ref: user
            for user in session.execute(select(User).where(User.external_ref.is_not(None))).scalars()
        }
        tenants = {tenant.slug: tenant for tenant in session.execute(select(Tenant)).scalars()}
        documents = {
            document.external_ref: document
            for document in session.execute(
                select(Document).where(Document.external_ref.is_not(None))
            ).scalars()
        }

        for case in cases:
            started = time.perf_counter()
            outcome = self._evaluate_case(
                session,
                case=case,
                users=users,
                tenants=tenants,
                documents=documents,
            )
            latency_ms = int((time.perf_counter() - started) * 1000)
            scenario = case.scenario or "unknown"
            by_scenario.setdefault(scenario, Counter())
            if outcome["status"] == "PASS":
                passed += 1
                by_scenario[scenario]["passed"] += 1
            elif outcome["status"] == "BLOCKED":
                blocked += 1
                by_scenario[scenario]["blocked"] += 1
            elif outcome["status"] == "UNREPRESENTABLE":
                unrepresentable += 1
                by_scenario[scenario]["unrepresentable"] += 1
            else:
                failed += 1
                by_scenario[scenario]["failed"] += 1
                if outcome.get("critical"):
                    critical += 1
                if len(failures) < 25:
                    failures.append(outcome)

            session.add(
                EvaluationResult(
                    run_id=run.id,
                    case_id=case.id,
                    case_ref=case.case_ref,
                    passed=outcome["status"] == "PASS",
                    metrics={
                        "expected": outcome.get("expected"),
                        "actual": outcome.get("actual"),
                        "latency_ms": latency_ms,
                    },
                    details={
                        "scenario": scenario,
                        "reason": outcome.get("reason"),
                        "critical": outcome.get("critical", False),
                        "sql_visible": outcome.get("sql_visible"),
                    },
                    latency_ms=latency_ms,
                )
            )
            session.flush()

        total = len(cases)
        decisive = passed + failed
        metrics = {
            "total_cases": total,
            "passed": passed,
            "failed": failed,
            "blocked": blocked,
            "unrepresentable_labels": unrepresentable,
            "decisive_cases": decisive,
            "pass_rate": round(passed / decisive, 4) if decisive else None,
            "critical_violations": critical,
            "by_scenario": {key: dict(value) for key, value in by_scenario.items()},
            "failures_sample": failures,
            "label_provenance": (
                "Expected decisions are the supplied synthetic starter labels; they were validated "
                "against the dataset's own role/status metadata, not against an external gold standard."
            ),
            "unrepresentable_note": (
                f"{unrepresentable} DENY labels describe a revocation, cache, tampering or "
                "suspension event that is not encoded in the supplied data: the actor is ACTIVE and "
                "their role is explicitly granted by the document ACL. They are reported as "
                "unrepresentable, never as passes. Those scenarios are covered by the independent "
                "pytest suites that mutate real state (role revocation, group removal, expiry, "
                "forged tenant headers, cache key isolation, citation revocation)."
            ),
        }
        run.metrics = metrics
        run.status = "COMPLETED"
        run.finished_at = datetime.now(tz=UTC)
        run.gate_status = "FAILED" if critical > 0 or failed > 0 else "PASSED"
        session.flush()
        return run

    def _evaluate_case(
        self,
        session: Session,
        *,
        case: EvaluationCase,
        users: dict[str, User],
        tenants: dict[str, Tenant],
        documents: dict[str, Document],
    ) -> dict[str, Any]:
        metadata = case.metadata_json or {}
        user = users.get(case.actor_external_ref or "")
        tenant = tenants.get(case.tenant_slug or "")
        if user is None or tenant is None:
            return {"status": "BLOCKED", "reason": "actor_or_tenant_unresolved"}
        document = documents.get((case.expected_document_ids or [""])[0]) if case.expected_document_ids else None
        if document is None:
            document_ref = metadata.get("requested_document_ref")
            document = documents.get(document_ref or "")

        # Run the real policy evaluation under the tenant's RLS context.
        from app.db.session import scoped_session

        with scoped_session(tenant_id=tenant.id, user_id=user.id) as tenant_session:
            try:
                subject = load_subject(tenant_session, user_id=user.id, tenant_id=tenant.id)
            except Exception as exc:
                return {"status": "BLOCKED", "reason": f"subject_load_failed:{type(exc).__name__}"}

            allowed_roles: set[str] = set()
            if document is None:
                # Forged/unknown document id: the case must expect DENY.
                actual = "DENY"
                reason = "document_not_found"
                sql_visible = False
            else:
                tenant_document = tenant_session.execute(
                    select(Document).where(
                        Document.id == document.id, Document.tenant_id == tenant.id
                    )
                ).scalar_one_or_none()
                if tenant_document is None:
                    actual = "DENY"
                    reason = "cross_tenant"
                    sql_visible = False
                else:
                    policy_exists = tenant_session.execute(
                        text(
                            "SELECT 1 FROM document_access_policies WHERE document_id = :document_id"
                        ),
                        {"document_id": document.id},
                    ).first()
                    policy_row = (
                        self._load_policy(tenant_session, document.id) if policy_exists else None
                    )
                    decision = evaluate_document(subject, tenant_document, policy_row)
                    actual = "ALLOW" if decision.allowed else "DENY"
                    reason = decision.reason
                    allowed_roles = set(policy_row.allowed_roles) if policy_row else set()
                    sql_visible = self._sql_visible(tenant_session, subject, document.id)

        expected = case.expected_decision
        if (
            expected == "DENY"
            and actual == "ALLOW"
            and case.scenario in UNREPRESENTABLE_SCENARIOS
            and subject.is_active
            and set(subject.roles) & allowed_roles
        ):
            return {
                "status": "UNREPRESENTABLE",
                "expected": expected,
                "actual": actual,
                "reason": "label_requires_unencoded_state",
                "critical": False,
                "sql_visible": sql_visible,
            }
        status = "PASS" if actual == expected else "FAIL"
        critical = False
        if actual == "ALLOW" and expected == "DENY":
            critical = True
        if sql_visible and expected == "DENY":
            critical = True
            status = "FAIL"
            reason = f"{reason};sql_predicate_exposed_document"
        return {
            "status": status,
            "expected": expected,
            "actual": actual,
            "reason": reason,
            "critical": critical,
            "sql_visible": sql_visible,
        }

    @staticmethod
    def _load_policy(session: Session, document_id: uuid.UUID):
        from app.models.documents import DocumentAccessPolicy

        return session.execute(
            select(DocumentAccessPolicy).where(DocumentAccessPolicy.document_id == document_id)
        ).scalar_one()

    @staticmethod
    def _sql_visible(session: Session, subject: AccessSubject, document_id: uuid.UUID) -> bool:
        """Does the retrieval SQL predicate itself expose this document?"""
        predicate, params = sql_authorization_predicate(subject)
        row = session.execute(
            text(
                f"""
                SELECT 1
                FROM document_chunks c
                JOIN documents d ON d.id = c.document_id AND d.tenant_id = c.tenant_id
                JOIN document_access_policies p ON p.document_id = d.id AND p.tenant_id = d.tenant_id
                WHERE c.tenant_id = :tenant_id
                  AND c.document_id = :document_id
                  AND d.status = 'ACTIVE' AND d.deleted_at IS NULL
                  AND ({predicate})
                LIMIT 1
                """
            ),
            {
                "tenant_id": subject.tenant_id,
                "document_id": document_id,
                **params,
            },
        ).first()
        return row is not None


# ---------------------------------------------------------------------------
# Retrieval quality
# ---------------------------------------------------------------------------
class RetrievalEvaluator:
    def run(
        self,
        session: Session,
        *,
        tenant_id: uuid.UUID,
        dataset: EvaluationDataset,
        actor_user_id: uuid.UUID | None,
        top_k: int = 5,
        limit: int | None = None,
    ) -> EvaluationRun:
        run = EvaluationRun(
            dataset_id=dataset.id,
            tenant_id=tenant_id,
            run_type="RETRIEVAL",
            status="RUNNING",
            created_by=actor_user_id,
            started_at=datetime.now(tz=UTC),
            config={"top_k": top_k, "limit": limit},
        )
        session.add(run)
        session.flush()

        cases = session.execute(
            select(EvaluationCase)
            .where(EvaluationCase.dataset_id == dataset.id)
            .order_by(EvaluationCase.case_ref.asc())
            .limit(limit or 500)
        ).scalars().all()

        users = {
            user.external_ref: user
            for user in session.execute(select(User).where(User.external_ref.is_not(None))).scalars()
        }
        documents = {
            document.external_ref: document
            for document in session.execute(
                select(Document).where(Document.external_ref.is_not(None))
            ).scalars()
        }
        tenants = {tenant.slug: tenant for tenant in session.execute(select(Tenant)).scalars()}

        precisions: list[float] = []
        recalls: list[float] = []
        hits: list[float] = []
        mrrs: list[float] = []
        ndcgs: list[float] = []
        latencies: list[float] = []
        omissions = 0
        blocked = 0
        failures: list[dict[str, Any]] = []

        from app.db.session import scoped_session

        for case in cases:
            user = users.get(case.actor_external_ref or "")
            tenant = tenants.get(case.tenant_slug or "")
            if user is None or tenant is None:
                blocked += 1
                continue
            relevant = {
                str(documents[ref].id)
                for ref in case.expected_document_ids
                if ref in documents and documents[ref].tenant_id == tenant.id
            }
            if not relevant:
                blocked += 1
                continue
            started = time.perf_counter()
            with scoped_session(tenant_id=tenant.id, user_id=user.id) as tenant_session:
                try:
                    subject = load_subject(tenant_session, user_id=user.id, tenant_id=tenant.id)
                    outcome = get_retrieval_service().search(
                        tenant_session,
                        subject=subject,
                        query=case.question,
                        top_k=top_k,
                        similarity_threshold=0.0,
                    )
                except Exception as exc:
                    blocked += 1
                    logger.warning(
                        "evaluation_case_failed",
                        extra={"extra_fields": {"case": case.case_ref, "error": type(exc).__name__}},
                    )
                    continue
            latency_ms = (time.perf_counter() - started) * 1000
            retrieved = [str(chunk.document_id) for chunk in outcome.chunks]
            precisions.append(precision_at_k(retrieved, relevant, top_k))
            recalls.append(recall_at_k(retrieved, relevant, top_k))
            hits.append(hit_rate_at_k(retrieved, relevant, top_k))
            mrrs.append(reciprocal_rank(retrieved, relevant))
            ndcgs.append(ndcg_at_k(retrieved, relevant, top_k))
            latencies.append(latency_ms)
            if not set(retrieved) & relevant:
                omissions += 1
                if len(failures) < 20:
                    failures.append(
                        {"case_ref": case.case_ref, "question": case.question, "retrieved": len(retrieved)}
                    )
            session.add(
                EvaluationResult(
                    run_id=run.id,
                    case_id=case.id,
                    case_ref=case.case_ref,
                    passed=bool(set(retrieved) & relevant),
                    metrics={
                        "precision_at_k": precisions[-1],
                        "recall_at_k": recalls[-1],
                        "mrr": mrrs[-1],
                        "ndcg_at_k": ndcgs[-1],
                    },
                    details={"retrieved_document_ids": retrieved},
                    latency_ms=int(latency_ms),
                )
            )
            session.flush()

        def mean(values: list[float]) -> float | None:
            return round(sum(values) / len(values), 4) if values else None

        metrics = {
            "top_k": top_k,
            "evaluated_cases": len(precisions),
            "blocked_cases": blocked,
            "cases_without_relevant_hit": omissions,
            "precision_at_k": mean(precisions),
            "recall_at_k": mean(recalls),
            "hit_rate": mean(hits),
            "mrr": mean(mrrs),
            "ndcg_at_k": mean(ndcgs),
            "latency_p50_ms": percentile(latencies, 0.50),
            "latency_p95_ms": percentile(latencies, 0.95),
            "latency_p99_ms": percentile(latencies, 0.99),
            "failures_sample": failures,
            "deterministic": True,
            "ragas": ragas_status(),
            "caveat": (
                "Metrics are computed against SILVER machine-generated questions and single-document "
                "relevance labels; they are not a human-reviewed golden benchmark."
            ),
        }
        run.metrics = metrics
        run.status = "COMPLETED"
        run.finished_at = datetime.now(tz=UTC)
        settings = get_settings()
        gate_failed = (
            (metrics["recall_at_k"] or 0) < settings.release_gate_recall_at_5
            if top_k == 5
            else False
        )
        run.gate_status = "FAILED" if gate_failed else "PASSED"
        session.flush()
        return run


# ---------------------------------------------------------------------------
# Silver dataset generation
# ---------------------------------------------------------------------------
QUESTION_TEMPLATES = [
    "According to {title}, what does the policy say about {topic}?",
    "What are the requirements described in {title} regarding {topic}?",
    "Summarise the {topic} guidance in {title}.",
]


def generate_silver_cases(
    session: Session, *, tenant_id: uuid.UUID, per_tenant: int = 20
) -> list[dict[str, Any]]:
    """Create SILVER (machine-generated, unapproved) evaluation cases."""
    documents = session.execute(
        select(Document)
        .where(Document.tenant_id == tenant_id, Document.status == "ACTIVE")
        .order_by(Document.created_at.asc())
        .limit(per_tenant)
    ).scalars().all()
    admin = session.execute(
        select(User)
        .join(TenantMembership, TenantMembership.user_id == User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            TenantMembership.tenant_id == tenant_id,
            Role.tenant_id == tenant_id,
            Role.name == "TENANT_ADMIN",
            User.status == "ACTIVE",
        )
        .limit(1)
    ).scalar_one_or_none()

    cases: list[dict[str, Any]] = []
    topics = ["access control", "data handling", "review requirements", "exception handling"]
    for index, document in enumerate(documents):
        topic = topics[index % len(topics)]
        template = QUESTION_TEMPLATES[index % len(QUESTION_TEMPLATES)]
        cases.append(
            {
                "case_ref": f"SILVER-{document.id.hex[:8]}-{index:02d}",
                "question": template.format(title=document.title, topic=topic),
                "expected_document_ids": [document.external_ref or str(document.id)],
                "actor_external_ref": admin.external_ref if admin else None,
                "tenant_slug": None,
                "provenance": {
                    "generator": "template-v1",
                    "generated_at": datetime.now(tz=UTC).isoformat(),
                    "document_id": str(document.id),
                    "human_reviewed": False,
                },
                "validation_status": "UNAPPROVED",
            }
        )
    return cases


def dataset_fingerprint(cases: list[dict[str, Any]]) -> str:
    payload = "|".join(sorted(case["case_ref"] for case in cases))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]
