"""Generate API and database reference docs from the live system.

The API section is derived from the running application's OpenAPI schema, so the
document cannot drift from the implemented routes. The database section is read
from PostgreSQL's catalogs for the same reason. Run from the repository root:

    backend/../.venv/Scripts/python.exe scripts/generate_reference_docs.py
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from pathlib import Path
from urllib.request import urlopen

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
ADMIN_URL = os.environ.get(
    "DATABASE_ADMIN_URL",
    "postgresql+psycopg://securerag:securerag_dev_password@localhost:55432/securerag",
)
OPENAPI_URL = os.environ.get("OPENAPI_URL", "http://127.0.0.1:8000/api/openapi.json")


def generate_api_reference() -> str:
    schema = json.loads(urlopen(OPENAPI_URL, timeout=20).read())
    paths = schema["paths"]
    groups: dict[str, list[tuple[str, str, dict]]] = defaultdict(list)
    for path, operations in sorted(paths.items()):
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            tags = operation.get("tags") or ["other"]
            groups[tags[0]].append((method.upper(), path, operation))

    total = sum(len(items) for items in groups.values())
    lines = [
        "# SecureRAG Enterprise — API Reference",
        "",
        "Generated from the running application's OpenAPI schema by",
        "`scripts/generate_reference_docs.py`. If a route is not in this file, it is not",
        "implemented.",
        "",
        f"- **API version:** `{schema['info'].get('version', '1.0.0')}` · **base path** `/api/v1`",
        f"- **Documented operations:** {total}",
        "- **Authentication:** `Authorization: Bearer <JWT>` on every route except",
        "  `GET /api/v1/health`, `GET /api/v1/health/ready` and `POST /api/v1/auth/dev-login`.",
        "- **Tenant context:** `X-Tenant-Id: <tenant uuid>` is required for tenant-scoped",
        "  routes. It is a *selector*, never an authorization grant: the server verifies a",
        "  live membership row before any query runs.",
        "- **Errors:** every failure uses `{\"error\": {\"code\", \"message\", \"details\",",
        "  \"request_id\"}}`. Document text, prompts and credentials never appear in errors.",
        "- **Interactive docs:** `/docs` (Swagger UI) and `/redoc` are served by the API.",
        "",
        "## Authorization model in one paragraph",
        "",
        "Authentication proves *who* is calling. Authorization is decided by",
        "`app/services/policy.py` from PostgreSQL state (membership, status, unexpired roles,",
        "unexpired groups, department, classification, document ACL, explicit denies). Route",
        "dependencies reject callers before the handler runs; the retrieval SQL predicate and",
        "row-level security enforce the same decision again at the database. The frontend only",
        "mirrors decisions for layout — it never supplies roles or permissions.",
        "",
        "## Endpoint catalog",
        "",
    ]

    for tag in sorted(groups):
        lines.append(f"### {tag}")
        lines.append("")
        lines.append("| Method | Path | Purpose | Request body |")
        lines.append("|---|---|---|---|")
        for method, path, operation in groups[tag]:
            summary = (operation.get("summary") or "").replace("|", "\\|")
            body = operation.get("requestBody", {})
            body_ref = "—"
            if body:
                content = body.get("content", {}).get("application/json", {})
                ref = content.get("schema", {}).get("$ref")
                body_ref = ref.split("/")[-1] if ref else "JSON"
            lines.append(f"| `{method}` | `{path}` | {summary} | {body_ref} |")
        lines.append("")

    lines += [
        "## Error codes",
        "",
        "| HTTP | Code | Meaning |",
        "|---:|---|---|",
        "| 400 | `validation_error` | Malformed request or unsupported file |",
        "| 401 | `authentication_required` / `invalid_token` | Missing, expired or invalid token |",
        "| 403 | `permission_denied` / `tenant_mismatch` | Authenticated but not authorized |",
        "| 404 | `not_found` | Resource absent **or** outside the caller's tenant (no oracle) |",
        "| 409 | `conflict` | Duplicate document / concurrent change |",
        "| 413 | `payload_too_large` | Upload exceeds `MAX_UPLOAD_BYTES` |",
        "| 415 | `unsupported_media_type` | File type not on the allowlist |",
        "| 422 | `validation_error` | Schema validation failure |",
        "| 429 | `rate_limited` | Per-user request budget exceeded |",
        "| 503 | `llm_not_configured` | No usable LLM provider; the API never fabricates an answer |",
        "",
        "## Streaming contract",
        "",
        "`POST /api/v1/chat/conversations/{id}/messages` returns `text/event-stream` with",
        "named events: `meta` (conversation, message id, retrieval summary), `token`",
        "(`{text}` deltas), `done` (assistant message id, citations, timings) and `error`",
        "(`{code, message}`). The stream is generated only after permission-filtered",
        "retrieval and an authorization re-check have completed.",
        "",
    ]
    return "\n".join(lines)


def generate_database_schema() -> str:
    engine = create_engine(ADMIN_URL)
    lines = [
        "# SecureRAG Enterprise — Database Schema",
        "",
        "Generated from the live PostgreSQL catalog. Source of truth: the Alembic",
        "migrations in `backend/alembic/versions/`.",
        "",
    ]
    with engine.connect() as connection:
        tables = [
            row[0]
            for row in connection.execute(
                text(
                    """
                    SELECT c.relname
                    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relkind = 'r'
                      AND c.relname <> 'alembic_version'
                    ORDER BY c.relname
                    """
                )
            )
        ]
        rls = dict(
            connection.execute(
                text(
                    """
                    SELECT c.relname, c.relrowsecurity
                    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relkind = 'r'
                    """
                )
            ).all()
        )
        lines += [
            f"**Tables:** {len(tables)} · **Tables with RLS enabled:** {sum(rls.values())}",
            "",
            "## Tables",
            "",
        ]
        for table in tables:
            columns = connection.execute(
                text(
                    """
                    SELECT column_name, data_type, is_nullable, column_default
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = :table
                    ORDER BY ordinal_position
                    """
                ),
                {"table": table},
            ).all()
            foreign_keys = connection.execute(
                text(
                    """
                    SELECT kcu.column_name, ccu.table_name, ccu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                    JOIN information_schema.constraint_column_usage ccu
                      ON ccu.constraint_name = tc.constraint_name
                    WHERE tc.constraint_type = 'FOREIGN KEY'
                      AND tc.table_schema = 'public' AND tc.table_name = :table
                    """
                ),
                {"table": table},
            ).all()
            indexes = connection.execute(
                text("SELECT indexname FROM pg_indexes WHERE schemaname='public' AND tablename=:table"),
                {"table": table},
            ).scalars().all()
            lines.append(f"### `{table}`")
            lines.append("")
            lines.append(f"RLS: **{'enabled' if rls.get(table) else 'not enabled'}**")
            lines.append("")
            lines.append("| Column | Type | Nullable | Default |")
            lines.append("|---|---|---|---|")
            for name, dtype, nullable, default in columns:
                lines.append(
                    f"| `{name}` | `{dtype}` | {nullable} | `{(default or '—')[:40]}` |"
                )
            if foreign_keys:
                lines.append("")
                lines.append(
                    "Foreign keys: "
                    + ", ".join(
                        f"`{column}` → `{target}.{target_column}`"
                        for column, target, target_column in foreign_keys
                    )
                )
            if indexes:
                lines.append("")
                lines.append("Indexes: " + ", ".join(f"`{index}`" for index in indexes))
            lines.append("")

        policies = connection.execute(
            text(
                """
                SELECT tablename, policyname, cmd, qual
                FROM pg_policies WHERE schemaname = 'public'
                ORDER BY tablename, policyname
                """
            )
        ).all()
        lines += [
            "## Row-level security policies",
            "",
            "Every tenant-scoped table filters on `tenant_id = app_current_tenant_id()`, a",
            "`SECURITY DEFINER` helper that reads the transaction-local `app.tenant_id` set",
            "from verified identity. The runtime role (`securerag_app`) is neither a superuser",
            "nor `BYPASSRLS`, so the policy always applies.",
            "",
            "| Table | Policy | Command | Predicate |",
            "|---|---|---|---|",
        ]
        for table, policy, command, qual in policies:
            qual_clean = (qual or "").replace("|", "\\|")
            lines.append(f"| `{table}` | `{policy}` | {command} | `{qual_clean[:200]}` |")
        lines.append("")

        functions = connection.execute(
            text(
                """
                SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'public' ORDER BY p.proname
                """
            )
        ).scalars().all()
        lines += [
            "## Functions",
            "",
            "`SECURITY DEFINER` helpers exist to break policy recursion during identity",
            "resolution: `app_current_tenant_id`, `app_current_user_id`, `app_user_has_role`,",
            "`app_is_tenant_admin` and `app_is_platform_admin`. Functions are owned by the schema",
            "owner with a pinned `search_path`.",
            "",
            "Catalog functions present: " + ", ".join(f"`{name}`" for name in functions),
            "",
        ]
    return "\n".join(lines)


def main() -> None:
    api = generate_api_reference()
    for path in (ROOT / "docs" / "api" / "API_REFERENCE.md", ROOT / "docs" / "backend" / "API_REFERENCE.md"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(api, encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")
    schema = generate_database_schema()
    target = ROOT / "docs" / "architecture" / "DATABASE_SCHEMA.md"
    target.write_text(schema, encoding="utf-8")
    print(f"wrote {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
