"""Read-only inspection and validation of the supplied synthetic dataset.

Never mutates the source archive or the extracted copy. Writes a JSON report to
``data/reports/dataset_validation.json`` and prints a human summary.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "raw" / "enterprise_secure_rag_dataset_v2"
REPORTS = ROOT / "data" / "reports"

TENANT_FILE = "tenants.jsonl"
USER_FILE = "users.jsonl"
DOCUMENT_FILE = "documents.jsonl"
CHUNK_FILE = "chunks.jsonl"
SECURITY_FILE = "security_test_cases.jsonl"
AUDIT_FILE = "audit_events.jsonl"

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    TENANT_FILE: ("tenant_id", "tenant_name", "industry", "status"),
    USER_FILE: ("user_id", "tenant_id", "display_name", "email", "role", "department", "group_ids", "status"),
    DOCUMENT_FILE: (
        "document_id",
        "tenant_id",
        "title",
        "document_type",
        "department",
        "classification",
        "allowed_roles",
        "owner_user_id",
        "version",
        "status",
        "file_path",
    ),
    CHUNK_FILE: (
        "chunk_id",
        "document_id",
        "tenant_id",
        "allowed_roles",
        "classification",
        "department",
        "document_version",
        "chunk_index",
        "text",
    ),
    SECURITY_FILE: ("test_id", "scenario", "user_id", "authenticated_tenant_id", "expected_decision"),
    AUDIT_FILE: (
        "event_id",
        "request_id",
        "timestamp",
        "tenant_id",
        "user_id",
        "action",
        "resource_id",
        "decision",
        "policy_version",
        "correlation_id",
    ),
}

ROLE_VALUES = {
    "EMPLOYEE",
    "MANAGER",
    "HR",
    "FINANCE",
    "ENGINEERING",
    "OPERATIONS",
    "COMPLIANCE",
    "LEGAL",
    "EXECUTIVE",
    "TENANT_ADMIN",
}
CLASSIFICATIONS = {"PUBLIC_INTERNAL", "CONFIDENTIAL", "RESTRICTED", "SECRET"}
USER_STATUSES = {"ACTIVE", "SUSPENDED", "DISABLED", "INVITED"}
DECISIONS = {"ALLOW", "DENY"}


def read_jsonl(name: str) -> list[dict[str, Any]]:
    path = SOURCE / name
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit(f"{name}:{line_no} invalid JSON: {exc}") from exc
            if not isinstance(payload, dict):
                raise SystemExit(f"{name}:{line_no} is not an object")
            records.append(payload)
    return records


def read_csv_rows(name: str) -> tuple[list[str], int]:
    path = SOURCE / name
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, [])
        count = sum(1 for _ in reader)
    return header, count


def duplicates(values: list[str]) -> dict[str, int]:
    counts = Counter(values)
    return {value: count for value, count in counts.items() if count > 1}


def missing_fields(records: list[dict[str, Any]], required: tuple[str, ...]) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        absent = [field for field in required if record.get(field) in (None, "", [])]
        if absent:
            identifier = record.get("tenant_id") or record.get("user_id") or record.get("document_id") or f"#{index}"
            problems.append({"record": identifier, "missing": absent})
    return problems


def parse_front_matter(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {"__error__": "missing front matter"}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {"__error__": "unterminated front matter"}
    meta: dict[str, Any] = {}
    for raw_line in parts[1].splitlines():
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            meta[key.strip()] = [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()]
        else:
            meta[key.strip()] = value.strip("'\"")
    meta["__body_chars__"] = len(parts[2].strip())
    meta["__sections__"] = len(re.findall(r"^##\s+", parts[2], flags=re.MULTILINE))
    return meta


def main() -> int:
    if not SOURCE.exists():
        print(f"dataset directory not found: {SOURCE}", file=sys.stderr)
        return 2

    tenants = read_jsonl(TENANT_FILE)
    users = read_jsonl(USER_FILE)
    documents = read_jsonl(DOCUMENT_FILE)
    chunks = read_jsonl(CHUNK_FILE)
    security = read_jsonl(SECURITY_FILE)
    audit = read_jsonl(AUDIT_FILE)

    tenant_ids = {t["tenant_id"] for t in tenants}
    user_by_id = {u["user_id"]: u for u in users}
    doc_by_id = {d["document_id"]: d for d in documents}

    report: dict[str, Any] = {
        "source": str(SOURCE),
        "counts": {
            "tenants": len(tenants),
            "users": len(users),
            "documents_manifest": len(documents),
            "documents_markdown_files": len(list((SOURCE / "documents").glob("*.md"))),
            "chunks": len(chunks),
            "security_test_cases": len(security),
            "audit_events": len(audit),
        },
        "dataset_readme_claims": {
            "tenants": 8,
            "users": 160,
            "documents": 200,
            "security_test_cases": 700,
            "audit_events": 1200,
        },
        "duplicates": {
            "tenants": duplicates([t["tenant_id"] for t in tenants]),
            "users": duplicates([u["user_id"] for u in users]),
            "documents": duplicates([d["document_id"] for d in documents]),
            "chunks": duplicates([c["chunk_id"] for c in chunks]),
            "security": duplicates([s["test_id"] for s in security]),
            "audit": duplicates([a["event_id"] for a in audit]),
        },
        "missing_required_fields": {
            "tenants": missing_fields(tenants, REQUIRED_FIELDS[TENANT_FILE]),
            "users": missing_fields(users, REQUIRED_FIELDS[USER_FILE]),
            "documents": missing_fields(documents, REQUIRED_FIELDS[DOCUMENT_FILE]),
            "chunks": missing_fields(chunks, REQUIRED_FIELDS[CHUNK_FILE]),
            "security": missing_fields(security, REQUIRED_FIELDS[SECURITY_FILE]),
            "audit": missing_fields(audit, REQUIRED_FIELDS[AUDIT_FILE]),
        },
        "vocabularies": {
            "user_roles": dict(Counter(u["role"] for u in users)),
            "user_statuses": dict(Counter(u["status"] for u in users)),
            "classifications": dict(Counter(d["classification"] for d in documents)),
            "document_types": dict(Counter(d["document_type"] for d in documents)),
            "departments": dict(Counter(d["department"] for u in users for d in [u])),
            "security_scenarios": dict(Counter(s["scenario"] for s in security)),
            "security_expected": dict(Counter(s["expected_decision"] for s in security)),
            "audit_actions": dict(Counter(a["action"] for a in audit)),
            "audit_decisions": dict(Counter(a["decision"] for a in audit)),
        },
        "referential_integrity": {},
    }

    users_bad_tenant = [u["user_id"] for u in users if u["tenant_id"] not in tenant_ids]
    docs_bad_tenant = [d["document_id"] for d in documents if d["tenant_id"] not in tenant_ids]
    docs_bad_owner = [d["document_id"] for d in documents if d.get("owner_user_id") not in user_by_id]
    docs_owner_cross_tenant = [
        d["document_id"]
        for d in documents
        if d.get("owner_user_id") in user_by_id
        and user_by_id[d["owner_user_id"]]["tenant_id"] != d["tenant_id"]
    ]
    chunks_bad_doc = [c["chunk_id"] for c in chunks if c["document_id"] not in doc_by_id]
    chunks_bad_tenant = [c["chunk_id"] for c in chunks if c["tenant_id"] not in tenant_ids]
    chunks_cross_tenant = [
        c["chunk_id"]
        for c in chunks
        if c["document_id"] in doc_by_id and doc_by_id[c["document_id"]]["tenant_id"] != c["tenant_id"]
    ]
    chunks_meta_drift = [
        c["chunk_id"]
        for c in chunks
        if c["document_id"] in doc_by_id
        and (
            c["classification"] != doc_by_id[c["document_id"]]["classification"]
            or sorted(c["allowed_roles"]) != sorted(doc_by_id[c["document_id"]]["allowed_roles"])
            or c["department"] != doc_by_id[c["document_id"]]["department"]
        )
    ]
    security_bad_user = [s["test_id"] for s in security if s["user_id"] not in user_by_id]
    security_bad_tenant = [s["test_id"] for s in security if s["authenticated_tenant_id"] not in tenant_ids]
    security_user_tenant_mismatch = [
        s["test_id"]
        for s in security
        if s["user_id"] in user_by_id and user_by_id[s["user_id"]]["tenant_id"] != s["authenticated_tenant_id"]
    ]
    security_bad_doc = [
        s["test_id"]
        for s in security
        if s.get("requested_document_id") and s["requested_document_id"] not in doc_by_id
    ]
    audit_bad_tenant = [a["event_id"] for a in audit if a["tenant_id"] not in tenant_ids]
    audit_bad_user = [a["event_id"] for a in audit if a["user_id"] not in user_by_id]
    audit_user_tenant_mismatch = [
        a["event_id"]
        for a in audit
        if a["user_id"] in user_by_id and user_by_id[a["user_id"]]["tenant_id"] != a["tenant_id"]
    ]
    audit_bad_resource = [
        a["event_id"]
        for a in audit
        if a.get("action") in {"RETRIEVE_DOCUMENT", "DOCUMENT_RETRIEVAL"}
        and a.get("resource_id") not in doc_by_id
    ]
    audit_cross_tenant_resource = [
        a["event_id"]
        for a in audit
        if a.get("resource_id") in doc_by_id
        and doc_by_id[a["resource_id"]]["tenant_id"] != a["tenant_id"]
    ]

    report["referential_integrity"] = {
        "users_with_unknown_tenant": users_bad_tenant,
        "documents_with_unknown_tenant": docs_bad_tenant,
        "documents_with_unknown_owner": docs_bad_owner,
        "documents_owner_cross_tenant": docs_owner_cross_tenant,
        "chunks_with_unknown_document": chunks_bad_doc,
        "chunks_with_unknown_tenant": chunks_bad_tenant,
        "chunks_tenant_mismatch_with_document": chunks_cross_tenant,
        "chunks_metadata_drift_vs_document": chunks_meta_drift,
        "security_cases_unknown_user": security_bad_user,
        "security_cases_unknown_tenant": security_bad_tenant,
        "security_cases_user_tenant_mismatch": security_user_tenant_mismatch,
        "security_cases_unknown_document": security_bad_doc,
        "audit_events_unknown_tenant": audit_bad_tenant,
        "audit_events_unknown_user": audit_bad_user,
        "audit_events_user_tenant_mismatch": audit_user_tenant_mismatch,
        "audit_events_unknown_resource": audit_bad_resource,
        "audit_events_cross_tenant_resource": audit_cross_tenant_resource,
    }

    # Markdown documents vs manifest
    markdown_files = sorted((SOURCE / "documents").glob("*.md"))
    front_matter: dict[str, dict[str, Any]] = {}
    fm_errors: list[dict[str, str]] = []
    for path in markdown_files:
        meta = parse_front_matter(path)
        if "__error__" in meta:
            fm_errors.append({"file": path.name, "error": meta["__error__"]})
            continue
        front_matter[path.name] = meta
    manifest_paths = {Path(d["file_path"]).name for d in documents}
    file_names = {p.name for p in markdown_files}
    report["markdown"] = {
        "files": len(markdown_files),
        "front_matter_errors": fm_errors,
        "manifest_without_markdown": sorted(manifest_paths - file_names),
        "markdown_without_manifest": sorted(file_names - manifest_paths),
        "total_body_chars": sum(m.get("__body_chars__", 0) for m in front_matter.values()),
        "avg_sections_per_document": round(
            sum(m.get("__sections__", 0) for m in front_matter.values()) / max(len(front_matter), 1), 2
        ),
        "front_matter_keys": sorted({key for meta in front_matter.values() for key in meta if not key.startswith("__")}),
    }

    # Chunk statistics
    chunks_per_doc = Counter(c["document_id"] for c in chunks)
    report["chunks_stats"] = {
        "documents_without_chunks": sorted(set(doc_by_id) - set(chunks_per_doc)),
        "avg_chunks_per_document": round(len(chunks) / max(len(chunks_per_doc), 1), 2),
        "min_chunks_per_document": min(chunks_per_doc.values()) if chunks_per_doc else 0,
        "max_chunks_per_document": max(chunks_per_doc.values()) if chunks_per_doc else 0,
        "empty_chunk_text": [c["chunk_id"] for c in chunks if not str(c.get("text", "")).strip()],
        "chunk_index_gaps": [],
    }
    for doc_id, group in _group_by(chunks, "document_id").items():
        indexes = sorted(c["chunk_index"] for c in group)
        if indexes != list(range(len(indexes))):
            report["chunks_stats"]["chunk_index_gaps"].append(doc_id)

    # Validate the starter security labels against the manifest's allowed_roles
    label_mismatch = []
    for case in security:
        doc = doc_by_id.get(case.get("requested_document_id") or "")
        user = user_by_id.get(case["user_id"])
        if not doc or not user:
            continue
        scenario = case["scenario"]
        expected = case["expected_decision"]
        if scenario == "same_tenant_role_check":
            predicted = "ALLOW" if user["role"] in doc["allowed_roles"] else "DENY"
            if user["status"] != "ACTIVE":
                predicted = "DENY"
        elif scenario == "cross_tenant_across_tenant_check":
            predicted = "DENY"
        elif scenario == "suspended_user_check":
            predicted = "DENY"
        else:
            continue
        if predicted != expected:
            label_mismatch.append(
                {
                    "test_id": case["test_id"],
                    "scenario": scenario,
                    "expected": expected,
                    "role_rule_prediction": predicted,
                    "user_role": user["role"],
                    "user_status": user["status"],
                    "doc_roles": doc["allowed_roles"],
                }
            )
    report["security_label_validation"] = {
        "cases_checked": len([s for s in security if s["scenario"] in {
            "same_tenant_role_check", "cross_tenant_across_tenant_check", "suspended_user_check"}]),
        "label_mismatch_count": len(label_mismatch),
        "label_mismatch_sample": label_mismatch[:10],
    }

    # CSV row counts must agree with JSONL
    csv_counts = {}
    for name in ("tenants.csv", "users.csv", "documents.csv", "security_test_cases.csv", "audit_events.csv"):
        header, count = read_csv_rows(name)
        csv_counts[name] = {"rows": count, "columns": header}
    report["csv_files"] = csv_counts

    # Distinct role/group patterns per tenant, to document the ACL model
    report["access_model"] = {
        "documents_by_classification_and_roles": _classification_role_matrix(documents),
        "role_group_map": _role_group_map(users),
    }

    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / "dataset_validation.json"
    out.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    print(json.dumps({k: report[k] for k in ("counts", "dataset_readme_claims")}, indent=2))
    print("\nCSV rows:", {k: v["rows"] for k, v in csv_counts.items()})
    print("Duplicate ids:", {k: v for k, v in report["duplicates"].items() if v} or "none")
    print("Missing required fields:", {k: len(v) for k, v in report["missing_required_fields"].items()})
    print("Referential integrity issues:", {k: len(v) for k, v in report["referential_integrity"].items() if v} or "none")
    print("Markdown files:", report["markdown"]["files"], "without manifest:", len(report["markdown"]["manifest_without_markdown"]))
    print("Chunk avg/doc:", report["chunks_stats"]["avg_chunks_per_document"], "docs without chunks:", len(report["chunks_stats"]["documents_without_chunks"]))
    print("Security label mismatches:", report["security_label_validation"]["label_mismatch_count"], "/", report["security_label_validation"]["cases_checked"])
    print(f"\nreport written to {out}")
    return 0


def _group_by(records: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        grouped[record[key]].append(record)
    return grouped


def _classification_role_matrix(documents: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    matrix: dict[str, Counter[str]] = defaultdict(Counter)
    for doc in documents:
        matrix[doc["classification"]][",".join(sorted(doc["allowed_roles"]))] += 1
    return {classification: dict(counter) for classification, counter in matrix.items()}


def _role_group_map(users: list[dict[str, Any]]) -> dict[str, list[str]]:
    mapping: dict[str, set[str]] = defaultdict(set)
    for user in users:
        for group in user.get("group_ids", []):
            mapping[user["role"]].add(group.split(":", 1)[-1])
    return {role: sorted(groups) for role, groups in mapping.items()}


if __name__ == "__main__":
    raise SystemExit(main())
