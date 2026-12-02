"""Run the authorization suite and retrieval evaluation, persisting the report.

Usage (from ``backend/``)::

    python -m scripts.run_evaluations --limit 0
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.logging import configure_logging
from app.db.session import admin_transaction
from app.models.evaluation import EvaluationDataset
from app.models.identity import Tenant
from app.services.evaluation import RetrievalEvaluator, SecuritySuiteRunner, ragas_status

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "reports"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="0 = all cases")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--skip-security", action="store_true", help="Skip the 1300-case authorization suite"
    )
    parser.add_argument(
        "--skip-retrieval", action="store_true", help="Skip retrieval quality experiments"
    )
    args = parser.parse_args()
    configure_logging()
    limit = args.limit or None
    report: dict[str, object] = {"generated_at": datetime.now(tz=UTC).isoformat(), "runs": []}

    with admin_transaction() as session:
        security_dataset = session.execute(
            select(EvaluationDataset).where(
                EvaluationDataset.name == "supplied-security-test-cases"
            )
        ).scalar_one_or_none()
        if security_dataset is None:
            print("Security dataset not seeded. Run scripts.seed_dataset first.", file=sys.stderr)
            return 2
        tenants = session.execute(select(Tenant).order_by(Tenant.slug.asc())).scalars().all()
        primary_tenant = tenants[0]

        if not args.skip_security:
            print(f"Running authorization suite ({limit or 'all'} cases)...")
            security_run = SecuritySuiteRunner().run(
                session,
                tenant_id=primary_tenant.id,
                dataset=security_dataset,
                actor_user_id=None,
                limit=limit,
            )
            report["runs"].append(
                {
                    "run_id": str(security_run.id),
                    "type": "SECURITY",
                    "dataset": security_dataset.name,
                    "metrics": security_run.metrics,
                    "gate_status": security_run.gate_status,
                }
            )
            print(json.dumps(security_run.metrics, indent=2)[:4000])

        retrieval_runs = []
        for tenant in ([] if args.skip_retrieval else tenants):
            silver = session.execute(
                select(EvaluationDataset).where(
                    EvaluationDataset.tenant_id == tenant.id,
                    EvaluationDataset.name == "silver-document-questions",
                )
            ).scalar_one_or_none()
            if silver is None:
                continue
            print(f"Running retrieval evaluation for {tenant.slug}...")
            run = RetrievalEvaluator().run(
                session,
                tenant_id=tenant.id,
                dataset=silver,
                actor_user_id=None,
                top_k=args.top_k,
                limit=limit,
            )
            retrieval_runs.append(run)
            report["runs"].append(
                {
                    "run_id": str(run.id),
                    "type": "RETRIEVAL",
                    "tenant": tenant.slug,
                    "dataset": silver.name,
                    "metrics": run.metrics,
                    "gate_status": run.gate_status,
                }
            )
            print(
                f"  {tenant.slug}: recall@{args.top_k}={run.metrics.get('recall_at_k')} "
                f"mrr={run.metrics.get('mrr')} p95={run.metrics.get('latency_p95_ms')}ms"
            )

        report["ragas"] = ragas_status()
        aggregated = {
            "recall_at_k": _mean([r.metrics.get("recall_at_k") for r in retrieval_runs]),
            "mrr": _mean([r.metrics.get("mrr") for r in retrieval_runs]),
            "hit_rate": _mean([r.metrics.get("hit_rate") for r in retrieval_runs]),
        }
        report["retrieval_aggregate"] = aggregated
        REPORTS.mkdir(parents=True, exist_ok=True)
        out = REPORTS / "evaluation_report.json"
        out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        print(f"\nreport: {out}")
        print(f"aggregate retrieval: {aggregated}")
    return 0


def _mean(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return round(sum(present) / len(present), 4) if present else None


if __name__ == "__main__":
    raise SystemExit(main())
