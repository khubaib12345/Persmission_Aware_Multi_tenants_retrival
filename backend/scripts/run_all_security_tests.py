"""Run every developer security suite and aggregate the evidence.

Each suite is an independent process so a crash in one cannot mask the others.
The aggregated report records exactly what ran; nothing is extrapolated.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
REPORT_ROOT = PROJECT_ROOT / "data" / "reports" / "security_suite"

SUITES = [
    ("tenant-isolation", "run_tenant_isolation_tests.py"),
    ("rbac", "run_rbac_tests.py"),
    ("rls", "run_rls_tests.py"),
    ("rag-security", "run_rag_security_tests.py"),
]


def main() -> int:
    run_id = os.environ.get("SECURITY_SUITE_RUN_ID") or datetime.now(tz=UTC).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    env = {**os.environ, "SECURITY_SUITE_RUN_ID": run_id, "PYTHONIOENCODING": "utf-8"}
    started = datetime.now(tz=UTC)
    outcomes: list[dict] = []

    for suite_id, script in SUITES:
        print("=" * 78)
        print(f"Running {suite_id} ({script})")
        print("=" * 78)
        process = subprocess.run(
            [sys.executable, str(BACKEND_DIR / "scripts" / script)],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        print(process.stdout)
        if process.returncode != 0 and process.stderr:
            print(process.stderr[-4000:])
        report_path = REPORT_ROOT / run_id / suite_id / "report.json"
        report = None
        if report_path.exists():
            report = json.loads(report_path.read_text(encoding="utf-8"))
        outcomes.append(
            {
                "suite": suite_id,
                "script": script,
                "exit_code": process.returncode,
                "report_path": str(report_path.relative_to(PROJECT_ROOT))
                if report_path.exists()
                else None,
                "summary": report["summary"] if report else None,
            }
        )

    finished = datetime.now(tz=UTC)
    total = passed = failed = critical = 0
    for outcome in outcomes:
        summary = outcome["summary"]
        if summary:
            total += summary["total"]
            passed += summary["passed"]
            failed += summary["failed"]
            critical += summary["critical_failures"]

    aggregate = {
        "run_id": run_id,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "duration_ms": int((finished - started).total_seconds() * 1000),
        "suites": outcomes,
        "totals": {
            "cases": total,
            "passed": passed,
            "failed": failed,
            "critical_failures": critical,
            "pass_rate": round(passed / total, 4) if total else 0.0,
        },
        "gate": "PASSED" if critical == 0 and total > 0 else "FAILED",
        "note": (
            "These are the cases executed by this run. They are not a security "
            "certification and do not include manual browser walkthroughs."
        ),
    }

    directory = REPORT_ROOT / run_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "combined-report.json").write_text(
        json.dumps(aggregate, indent=2), encoding="utf-8"
    )

    lines = [
        f"# Security suite run {run_id}",
        "",
        f"- Started: {aggregate['started_at']}",
        f"- Finished: {aggregate['finished_at']}",
        f"- Duration: {aggregate['duration_ms']} ms",
        f"- **Gate: {aggregate['gate']}**",
        f"- Cases: {total} · passed {passed} · failed {failed} · critical {critical}",
        "",
        "| Suite | Cases | Passed | Failed | Critical | Exit |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for outcome in outcomes:
        summary = outcome["summary"] or {}
        lines.append(
            f"| {outcome['suite']} | {summary.get('total', 0)} | {summary.get('passed', 0)} | "
            f"{summary.get('failed', 0)} | {summary.get('critical_failures', 0)} | "
            f"{outcome['exit_code']} |"
        )
    lines += ["", "Individual reports:", ""]
    for outcome in outcomes:
        lines.append(f"- `{outcome['report_path']}`")
    lines += ["", aggregate["note"], ""]
    (directory / "SUMMARY.md").write_text("\n".join(lines), encoding="utf-8")

    print()
    print(f"Gate: {aggregate['gate']} — {passed}/{total} cases passed, {critical} critical failure(s)")
    print(f"Reports: {directory}")
    return 0 if aggregate["gate"] == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
