"""Shared harness for the developer security suites.

Every suite in this folder:

* runs against the **real** FastAPI application (real middleware, identity
  verification, membership resolution, policy engine and PostgreSQL RLS),
* reads cross-tenant ground truth over the schema-owner connection only to
  compare it with what the restricted runtime role is allowed to see,
* never mocks an authorization decision,
* writes a machine-readable JSON report and a readable Markdown report,
* exits non-zero when a critical case fails.
"""

from __future__ import annotations

import json
import os
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Iterator

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
REPORT_ROOT = PROJECT_ROOT / "data" / "reports" / "security_suite"

# Deterministic generation keeps the suite fast and focused on authorization.
# Retrieval still uses the same embedding model as the seeded corpus.
os.environ.setdefault("LLM_PROVIDER", "extractive")

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import ADMIN_ENGINE  # noqa: E402
from app.main import app  # noqa: E402


@dataclass
class CaseResult:
    case_id: str
    category: str
    name: str
    objective: str
    expected: str
    actual: str
    passed: bool
    critical: bool
    evidence: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0


def admin_rows(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    with ADMIN_ENGINE.connect() as connection:
        return [dict(row) for row in connection.execute(text(sql), params or {}).mappings().all()]


def admin_one(sql: str, params: dict[str, Any] | None = None) -> Any:
    with ADMIN_ENGINE.connect() as connection:
        return connection.execute(text(sql), params or {}).scalar_one()


def identities() -> list[dict[str, Any]]:
    rows = admin_rows(
        """
        SELECT u.id, u.email, u.display_name, u.status AS account_status,
               t.id AS tenant_id, t.slug AS tenant_slug, t.name AS tenant_name,
               m.status AS membership_status, m.department,
               coalesce(array_agg(DISTINCT r.name) FILTER (WHERE r.name IS NOT NULL),
                        '{}'::varchar[]) AS roles
        FROM users u
        JOIN tenant_memberships m ON m.user_id = u.id
        JOIN tenants t ON t.id = m.tenant_id
        LEFT JOIN user_roles ur ON ur.user_id = u.id AND ur.tenant_id = t.id
        LEFT JOIN roles r ON r.id = ur.role_id
        GROUP BY u.id, u.email, u.display_name, u.status, t.id, t.slug, t.name,
                 m.status, m.department
        ORDER BY t.slug, u.email
        """
    )
    for row in rows:
        row["id"] = str(row["id"])
        row["tenant_id"] = str(row["tenant_id"])
        row["roles"] = list(row["roles"] or [])
    return rows


def documents() -> list[dict[str, Any]]:
    rows = admin_rows(
        """
        SELECT d.id, d.tenant_id, t.slug AS tenant_slug, d.title, d.classification,
               d.department, d.status, d.index_status, d.chunk_count,
               coalesce(p.allowed_roles, '{}'::varchar[]) AS allowed_roles,
               coalesce(p.denied_roles, '{}'::varchar[]) AS denied_roles,
               coalesce(p.allowed_groups, '{}'::varchar[]) AS allowed_groups,
               coalesce(array_length(p.allowed_user_ids, 1), 0) AS allowed_user_count
        FROM documents d
        JOIN tenants t ON t.id = d.tenant_id
        LEFT JOIN document_access_policies p ON p.document_id = d.id
        WHERE d.deleted_at IS NULL
        ORDER BY t.slug, d.classification, d.title
        """
    )
    for row in rows:
        row["id"] = str(row["id"])
        row["tenant_id"] = str(row["tenant_id"])
    return rows


def tenants() -> list[dict[str, Any]]:
    rows = admin_rows("SELECT id, slug, name, status FROM tenants ORDER BY name")
    for row in rows:
        row["id"] = str(row["id"])
    return rows


def login(client: TestClient, email: str) -> tuple[str | None, int, dict[str, Any]]:
    response = client.post("/api/v1/auth/dev-login", json={"email": email})
    payload: dict[str, Any] = {}
    try:
        payload = response.json()
    except Exception:  # pragma: no cover - non-JSON error page
        payload = {"raw": response.text[:200]}
    token = payload.get("access_token") if response.status_code == 200 else None
    return token, response.status_code, payload


@contextmanager
def suite_client() -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client


class SecuritySuite:
    def __init__(self, suite_id: str, title: str, description: str) -> None:
        self.suite_id = suite_id
        self.title = title
        self.description = description
        self.cases: list[CaseResult] = []
        self.started_at = datetime.now(tz=UTC)
        self._started_perf = time.perf_counter()
        self.run_id = os.environ.get("SECURITY_SUITE_RUN_ID") or self.started_at.strftime(
            "%Y%m%dT%H%M%SZ"
        )

    def case(
        self,
        *,
        case_id: str,
        category: str,
        name: str,
        objective: str,
        expected: str,
        fn: Callable[[], tuple[str, bool, dict[str, Any]]],
        critical: bool = True,
    ) -> CaseResult:
        started = time.perf_counter()
        try:
            actual, passed, evidence = fn()
        except Exception as exc:  # a broken case is a failed case, never a pass
            actual = f"exception: {type(exc).__name__}: {exc}"
            passed = False
            evidence = {"exception": type(exc).__name__}
        result = CaseResult(
            case_id=case_id,
            category=category,
            name=name,
            objective=objective,
            expected=expected,
            actual=actual,
            passed=bool(passed),
            critical=critical,
            evidence=evidence,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        self.cases.append(result)
        status = "PASS" if result.passed else ("FAIL" if critical else "WARN")
        print(f"[{status:4}] {case_id:<10} {name}")
        if not result.passed:
            print(f"         expected: {expected}")
            print(f"         actual:   {actual}")
        return result

    def finish(self) -> int:
        settings = get_settings()
        finished_at = datetime.now(tz=UTC)
        duration_ms = int((time.perf_counter() - self._started_perf) * 1000)
        passed = sum(1 for case in self.cases if case.passed)
        failed = len(self.cases) - passed
        critical_failures = sum(
            1 for case in self.cases if not case.passed and case.critical
        )
        summary = {
            "total": len(self.cases),
            "passed": passed,
            "failed": failed,
            "critical_failures": critical_failures,
            "pass_rate": round(passed / len(self.cases), 4) if self.cases else 0.0,
            "duration_ms": duration_ms,
            "exit_code": 1 if critical_failures else 0,
        }
        report = {
            "suite": self.suite_id,
            "title": self.title,
            "description": self.description,
            "run_id": self.run_id,
            "started_at": self.started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "duration_ms": duration_ms,
            "environment": {
                "environment": settings.environment,
                "auth_mode": settings.auth_mode,
                "database_host": settings.database_url.split("@")[-1].split("/")[0],
                "runtime_role": settings.database_url.split("://")[1].split(":")[0],
                "embedding_provider": settings.embedding_provider,
                "llm_provider": settings.llm_provider,
                "dev_testing_enabled": settings.dev_testing_enabled,
            },
            "summary": summary,
            "cases": [asdict(case) for case in self.cases],
        }
        directory = REPORT_ROOT / self.run_id / self.suite_id
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "report.json").write_text(
            json.dumps(report, indent=2, default=str), encoding="utf-8"
        )
        (directory / "report.md").write_text(self._markdown(report), encoding="utf-8")
        print()
        print(
            f"{self.title}: {passed}/{len(self.cases)} passed, "
            f"{critical_failures} critical failure(s) — {duration_ms} ms"
        )
        print(f"Reports: {directory}")
        return int(summary["exit_code"])

    def _markdown(self, report: dict[str, Any]) -> str:
        lines = [
            f"# {self.title}",
            "",
            self.description,
            "",
            f"- **Run ID:** `{report['run_id']}`",
            f"- **Executed at:** {report['started_at']}",
            f"- **Duration:** {report['duration_ms']} ms",
            f"- **Environment:** {report['environment']['environment']} / "
            f"{report['environment']['auth_mode']}",
            f"- **Result:** {report['summary']['passed']}/{report['summary']['total']} passed, "
            f"{report['summary']['critical_failures']} critical failure(s)",
            "",
            "## Cases",
            "",
            "| Case | Name | Result | Expected | Actual |",
            "| --- | --- | --- | --- | --- |",
        ]
        for case in report["cases"]:
            verdict = "PASS" if case["passed"] else ("FAIL" if case["critical"] else "WARN")
            expected = str(case["expected"]).replace("|", "\\|")
            actual = str(case["actual"]).replace("|", "\\|")
            lines.append(
                f"| `{case['case_id']}` | {case['name']} | {verdict} | {expected} | {actual} |"
            )
        lines += ["", "## Evidence", ""]
        for case in report["cases"]:
            lines += [
                f"### {case['case_id']} — {case['name']}",
                "",
                f"**Objective.** {case['objective']}",
                "",
                f"**Expected.** {case['expected']}",
                "",
                f"**Actual.** {case['actual']}",
                "",
                "```json",
                json.dumps(case["evidence"], indent=2, default=str)[:4000],
                "```",
                "",
            ]
        lines += [
            "",
            "> Generated by an executable script. Results reflect only the cases in this file;",
            "> no benchmark or pass rate is extrapolated beyond them.",
            "",
        ]
        return "\n".join(lines)
