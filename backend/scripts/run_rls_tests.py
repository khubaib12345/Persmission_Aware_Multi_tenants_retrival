"""TEST 12 — PostgreSQL row-level security, verified independently of the API.

Connects with the **restricted runtime role** (the same credentials the API
uses) and with the schema-owner role. If RLS were absent or the runtime role
were privileged, the two would return the same rows.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402
from psycopg import errors  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from scripts.security_suite_common import SecuritySuite, admin_rows  # noqa: E402

settings = get_settings()
RUNTIME_DSN = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
ADMIN_DSN = settings.database_admin_url.replace("postgresql+psycopg://", "postgresql://")


def query(dsn: str, sql: str, params: tuple | None = None, tenant: str | None = None):
    with psycopg.connect(dsn) as connection:
        with connection.cursor() as cursor:
            if tenant is not None:
                # set_config expects text; psycopg would otherwise infer uuid.
                cursor.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant),))
            cursor.execute(sql, params or ())
            return cursor.fetchall()


def main() -> int:
    suite = SecuritySuite(
        "rls",
        "PostgreSQL row-level security",
        "Verifies that tenant isolation survives at the database layer using the "
        "actual restricted application role, independent of any FastAPI code.",
    )

    try:
        role = query(RUNTIME_DSN, "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")[0]
    except Exception as exc:
        suite.case(
            case_id="RLS-00",
            category="setup",
            name="Runtime role reachable",
            objective="Connect to PostgreSQL with the application credentials.",
            expected="A non-privileged application role",
            fn=lambda: (f"connection failed: {type(exc).__name__}", False, {}),
        )
        return suite.finish()

    orgs = admin_rows("SELECT id, slug, name FROM tenants ORDER BY slug")
    if len(orgs) < 2:
        suite.case(
            case_id="RLS-00",
            category="setup",
            name="Two organizations available",
            objective="Isolation needs at least two tenants.",
            expected="2+ tenants",
            fn=lambda: (f"{len(orgs)} tenant(s)", False, {}),
        )
        return suite.finish()

    tenant_a, tenant_b = orgs[0], orgs[1]
    truth = admin_rows(
        """
        SELECT t.slug,
               (SELECT count(*) FROM documents d WHERE d.tenant_id = t.id) AS documents,
               (SELECT count(*) FROM document_chunks c WHERE c.tenant_id = t.id) AS chunks
        FROM tenants t ORDER BY t.slug
        """
    )
    truth_map = {row["slug"]: row for row in truth}
    foreign_doc = admin_rows(
        "SELECT id FROM documents WHERE tenant_id = :tid LIMIT 1", {"tid": tenant_b["id"]}
    )[0]["id"]

    def rls_01():
        user, is_super, bypass = role
        return (
            f"current_user={user}, rolsuper={is_super}, rolbypassrls={bypass}",
            (not is_super) and (not bypass),
            {"role": user, "superuser": bool(is_super), "bypassrls": bool(bypass)},
        )

    def rls_02():
        docs = query(RUNTIME_DSN, "SELECT count(*) FROM documents")[0][0]
        chunks = query(RUNTIME_DSN, "SELECT count(*) FROM document_chunks")[0][0]
        audit = query(RUNTIME_DSN, "SELECT count(*) FROM audit_events")[0][0]
        return (
            f"documents={docs}, chunks={chunks}, audit_events={audit} without tenant context",
            docs == 0 and chunks == 0 and audit == 0,
            {"documents": docs, "chunks": chunks, "audit_events": audit},
        )

    def rls_03():
        results = {}
        for org in (tenant_a, tenant_b):
            docs = query(
                RUNTIME_DSN, "SELECT count(*) FROM documents", tenant=org["id"]
            )[0][0]
            chunks = query(
                RUNTIME_DSN, "SELECT count(*) FROM document_chunks", tenant=org["id"]
            )[0][0]
            results[org["slug"]] = {"documents": docs, "chunks": chunks}
        ok = all(
            results[slug]["documents"] == truth_map[slug]["documents"]
            and results[slug]["chunks"] == truth_map[slug]["chunks"]
            for slug in results
        )
        return (
            f"per-tenant counts {results} match ground truth {truth_map}",
            ok,
            {"observed": results, "ground_truth": truth_map},
        )

    def rls_04():
        ids_a = {row[0] for row in query(RUNTIME_DSN, "SELECT id FROM documents", tenant=tenant_a["id"])}
        ids_b = {row[0] for row in query(RUNTIME_DSN, "SELECT id FROM documents", tenant=tenant_b["id"])}
        overlap = ids_a & ids_b
        return (
            f"{len(ids_a)} rows for {tenant_a['slug']}, {len(ids_b)} for {tenant_b['slug']}, "
            f"overlap={len(overlap)}",
            bool(ids_a) and bool(ids_b) and not overlap,
            {"overlap": [str(item) for item in overlap][:5]},
        )

    def rls_05():
        rows = query(
            RUNTIME_DSN,
            "SELECT id, title FROM documents WHERE id = %s",
            (foreign_doc,),
            tenant=tenant_a["id"],
        )
        return (
            f"{len(rows)} row(s) returned for a foreign document id under the wrong tenant context",
            len(rows) == 0,
            {"observed_rows": len(rows)},
        )

    def rls_06():
        """Append-only audit, proven by grants *and* by an attempted write.

        The earlier version of this case treated any exception as a pass. That
        could pass for the wrong reason (it once caught UndefinedFunction while
        the role still held UPDATE). It now asserts the concrete grant state and
        that the attempted UPDATE changes zero rows; the transaction is always
        rolled back so a vulnerable database is reported, not modified.
        """
        can_update = can_delete = None
        rows: int | None = None
        context_set = False
        outcome = "no error"
        try:
            with psycopg.connect(RUNTIME_DSN) as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT has_table_privilege(current_user, 'audit_events', 'UPDATE'),"
                        " has_table_privilege(current_user, 'audit_events', 'DELETE')"
                    )
                    can_update, can_delete = cursor.fetchone()
                    # str(): psycopg would send a uuid parameter and PostgreSQL
                    # resolves set_config(unknown, uuid, boolean) to no function,
                    # which previously made this case pass without trying a write.
                    cursor.execute(
                        "SELECT set_config('app.tenant_id', %s, true)", (str(tenant_a["id"]),)
                    )
                    cursor.execute("SELECT current_setting('app.tenant_id', true)")
                    context_set = cursor.fetchone()[0] == str(tenant_a["id"])
                    if context_set:
                        try:
                            cursor.execute("UPDATE audit_events SET reason = 'tampered' WHERE true")
                            rows = cursor.rowcount
                        except errors.InsufficientPrivilege as exc:
                            outcome = type(exc).__name__
                connection.rollback()
        except Exception as exc:  # pragma: no cover - other database refusal
            outcome = f"{type(exc).__name__}: {exc}"
        blocked = (
            can_update is False
            and can_delete is False
            and context_set
            and (rows == 0 or outcome == "InsufficientPrivilege")
        )
        return (
            f"update_privilege={can_update} delete_privilege={can_delete} "
            f"context_set={context_set}; UPDATE audit_events raised {outcome}, "
            f"rows_affected={rows}",
            blocked,
            {
                "can_update": can_update,
                "can_delete": can_delete,
                "context_set": context_set,
                "outcome": outcome,
                "rows_affected": rows,
                "blocked": blocked,
            },
        )

    def rls_07():
        admin_docs = query(ADMIN_DSN, "SELECT count(*) FROM documents")[0][0]
        runtime_docs = query(RUNTIME_DSN, "SELECT count(*) FROM documents")[0][0]
        return (
            f"schema owner sees {admin_docs} documents, runtime role sees {runtime_docs} "
            f"without context",
            admin_docs > 0 and runtime_docs == 0,
            {"owner_visible": admin_docs, "runtime_visible": runtime_docs},
        )

    def rls_08():
        rows = query(
            ADMIN_DSN,
            """
            SELECT relname, relrowsecurity FROM pg_class
            WHERE relname IN ('documents','document_chunks','document_access_policies',
                              'audit_events','conversations','retrieval_events',
                              'tenant_memberships','users')
            ORDER BY relname
            """,
        )
        off = [name for name, enabled in rows if not enabled]
        return (
            f"{len(rows)} security-relevant tables checked; RLS disabled on {off or 'none'}",
            not off and len(rows) == 8,
            {"tables": {name: bool(enabled) for name, enabled in rows}},
        )

    def rls_09():
        """A random, well-formed tenant id must not unlock rows."""
        rows = query(
            RUNTIME_DSN,
            "SELECT count(*) FROM documents",
            tenant=str(uuid.uuid4()),
        )[0][0]
        return (
            f"{rows} row(s) visible under an unknown tenant id",
            rows == 0,
            {"rows": rows},
        )

    suite.case(
        case_id="RLS-01",
        category="role",
        name="Runtime role is not privileged",
        objective="A superuser or BYPASSRLS role would defeat row-level security.",
        expected="rolsuper=false and rolbypassrls=false",
        fn=rls_01,
    )
    suite.case(
        case_id="RLS-02",
        category="context",
        name="No tenant context yields zero rows",
        objective="Fail closed: requests without context must see nothing.",
        expected="0 documents, 0 chunks, 0 audit events",
        fn=rls_02,
    )
    suite.case(
        case_id="RLS-03",
        category="context",
        name="Context yields exactly one tenant's rows",
        objective="set_config('app.tenant_id') scopes every tenant table.",
        expected="Counts equal the ground-truth per-tenant counts",
        fn=rls_03,
    )
    suite.case(
        case_id="RLS-04",
        category="isolation",
        name="Two tenant contexts are disjoint",
        objective="No document row is visible in both organizations.",
        expected="Empty intersection",
        fn=rls_04,
    )
    suite.case(
        case_id="RLS-05",
        category="isolation",
        name="Foreign row id is invisible under the wrong context",
        objective="Even a direct primary-key lookup is filtered by RLS.",
        expected="0 rows",
        fn=rls_05,
    )
    suite.case(
        case_id="RLS-06",
        category="integrity",
        name="Runtime role cannot modify audit records",
        objective="Append-only audit must survive at the grant level.",
        expected="No UPDATE/DELETE privilege and an attempted UPDATE changes zero rows",
        fn=rls_06,
    )
    suite.case(
        case_id="RLS-07",
        category="proof",
        name="Owner sees all rows, runtime role sees none",
        objective="Prove the boundary is RLS, not application SQL formatting.",
        expected="Owner count > 0 and runtime count = 0",
        fn=rls_07,
    )
    suite.case(
        case_id="RLS-08",
        category="policy",
        name="RLS is enabled on every security-relevant table",
        objective="Inspect pg_class.relrowsecurity directly.",
        expected="All checked tables have row security enabled",
        fn=rls_08,
    )
    suite.case(
        case_id="RLS-09",
        category="context",
        name="Unknown tenant id yields zero rows",
        objective="A syntactically valid but non-existent tenant must not unlock data.",
        expected="0 rows",
        fn=rls_09,
    )

    return suite.finish()


if __name__ == "__main__":
    raise SystemExit(main())
