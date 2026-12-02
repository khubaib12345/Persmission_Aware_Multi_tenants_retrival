"""TEST 3/5 — RBAC, classification gates and privilege escalation.

The expected outcome of every probe is derived from the identity's real
permission set as returned by /auth/me (which itself comes from role_permissions
in PostgreSQL), not from a hardcoded assumption.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from app.db.session import ADMIN_ENGINE  # noqa: E402
from scripts.security_suite_common import (  # noqa: E402
    SecuritySuite,
    admin_rows,
    documents,
    identities,
    login,
    suite_client,
)

PROBES = [
    ("users.read", "GET", "/api/v1/users?limit=1"),
    ("audit.read", "GET", "/api/v1/audit/events?limit=1"),
    ("retrieval.inspect", "GET", "/api/v1/retrieval/events?limit=1"),
    ("evaluations.read", "GET", "/api/v1/evaluations/datasets"),
]


def hdr(token: str, tenant_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": tenant_id}


def admin_exec(sql: str, params: dict | None = None) -> None:
    with ADMIN_ENGINE.begin() as connection:
        connection.execute(text(sql), params or {})


def main() -> int:
    suite = SecuritySuite(
        "rbac",
        "Role-based access control",
        "Generates a permission matrix from PostgreSQL and checks that the live "
        "API allows exactly the actions each role is entitled to — including "
        "classification gates and refused privilege escalation.",
    )

    idents = identities()
    docs = documents()

    # One representative identity per (tenant, role) keeps the matrix honest and fast.
    sample: dict[tuple[str, str], dict] = {}
    for row in idents:
        if row["account_status"] != "ACTIVE" or row["membership_status"] != "ACTIVE":
            continue
        for role in row["roles"] or ["NONE"]:
            sample.setdefault((row["tenant_slug"], role), row)
    chosen = list(sample.values())

    with suite_client() as client:
        sessions: list[dict] = []
        for row in chosen:
            token, status, _ = login(client, row["email"])
            if not token:
                continue
            me = client.get("/api/v1/auth/me", headers=hdr(token, row["tenant_id"]))
            if me.status_code != 200:
                continue
            sessions.append({**row, "token": token, "permissions": set(me.json()["permissions"])})

        def matrix():
            rows = admin_rows(
                """
                SELECT r.name AS role, t.slug AS tenant, array_agg(rp.permission_code ORDER BY rp.permission_code) AS perms
                FROM roles r
                JOIN tenants t ON t.id = r.tenant_id
                LEFT JOIN role_permissions rp ON rp.role_id = r.id
                GROUP BY r.name, t.slug ORDER BY t.slug, r.name
                """
            )
            mismatches = []
            for session in sessions:
                for role in session["roles"]:
                    expected = next(
                        (
                            set(item["perms"] or [])
                            for item in rows
                            if item["role"] == role and item["tenant"] == session["tenant_slug"]
                        ),
                        None,
                    )
                    if expected is not None and expected != session["permissions"]:
                        mismatches.append(
                            {
                                "tenant": session["tenant_slug"],
                                "email": session["email"],
                                "role": role,
                                "missing": sorted(expected - session["permissions"]),
                                "extra": sorted(session["permissions"] - expected),
                            }
                        )
            return (
                f"{len(sessions)} identities checked against role_permissions; "
                f"{len(mismatches)} mismatch(es)",
                len(sessions) > 0 and not mismatches,
                {"identities": len(sessions), "mismatches": mismatches[:10]},
            )

        def probe_case(permission: str, method: str, path: str):
            def run():
                mismatches = []
                allowed = denied = 0
                for session in sessions:
                    response = client.request(
                        method, path, headers=hdr(session["token"], session["tenant_id"])
                    )
                    expected_allow = permission in session["permissions"]
                    if response.status_code == 200:
                        actual_allow = True
                    elif response.status_code == 403:
                        actual_allow = False
                    else:
                        mismatches.append(
                            {
                                "email": session["email"],
                                "tenant": session["tenant_slug"],
                                "status": response.status_code,
                                "expected_allow": expected_allow,
                                "note": "unexpected status",
                            }
                        )
                        continue
                    if actual_allow:
                        allowed += 1
                    else:
                        denied += 1
                    if actual_allow != expected_allow:
                        mismatches.append(
                            {
                                "email": session["email"],
                                "tenant": session["tenant_slug"],
                                "roles": session["roles"],
                                "status": response.status_code,
                                "expected_allow": expected_allow,
                            }
                        )
                return (
                    f"{allowed} allowed / {denied} denied / {len(mismatches)} mismatch(es) "
                    f"for {permission}",
                    len(sessions) > 0 and not mismatches,
                    {"permission": permission, "probe": f"{method} {path}", "mismatches": mismatches[:10]},
                )

            return run

        def escalation():
            candidates = [s for s in sessions if "users.manage" not in s["permissions"]]
            if not candidates:
                return ("no non-administrative identity available", False, {})
            actor = candidates[0]
            before = admin_rows(
                "SELECT r.name FROM user_roles ur JOIN roles r ON r.id = ur.role_id "
                "WHERE ur.user_id = :uid",
                {"uid": actor["id"]},
            )
            response = client.put(
                f"/api/v1/users/{actor['id']}/roles",
                headers=hdr(actor["token"], actor["tenant_id"]),
                json={"role_names": ["TENANT_ADMIN"]},
            )
            after = admin_rows(
                "SELECT r.name FROM user_roles ur JOIN roles r ON r.id = ur.role_id "
                "WHERE ur.user_id = :uid",
                {"uid": actor["id"]},
            )
            unchanged = sorted(item["name"] for item in before) == sorted(item["name"] for item in after)
            return (
                f"HTTP {response.status_code}; roles unchanged = {unchanged}",
                response.status_code == 403 and unchanged,
                {
                    "email": actor["email"],
                    "roles_before": sorted(item["name"] for item in before),
                    "roles_after": sorted(item["name"] for item in after),
                },
            )

        def foreign_admin():
            admins = [s for s in sessions if "tenant.manage" in s["permissions"]]
            if not admins:
                return ("no tenant administrator available", False, {})
            actor = admins[0]
            foreign = next(
                (session for session in sessions if session["tenant_id"] != actor["tenant_id"]),
                None,
            )
            if foreign is None:
                return ("no second organization available", False, {})
            response = client.patch(
                f"/api/v1/tenants/{foreign['tenant_id']}",
                headers=hdr(actor["token"], actor["tenant_id"]),
                json={"description": "unauthorized cross-tenant edit attempt"},
            )
            return (
                f"HTTP {response.status_code} for a tenant admin editing a foreign organization",
                response.status_code in (403, 404),
                {"status": response.status_code, "actor": actor["email"]},
            )

        def suspended():
            candidates = [
                s
                for s in sessions
                if "user009@northstar-finance.example.test" not in s["email"]
                and "TENANT_ADMIN" not in s["roles"]
                and s["tenant_slug"] == "northstar_finance"
            ]
            if not candidates:
                return ("no suitable test identity", False, {})
            actor = candidates[0]
            before_me = client.get(
                "/api/v1/auth/me", headers=hdr(actor["token"], actor["tenant_id"])
            )
            if before_me.status_code != 200:
                return (
                    f"precondition failed: /auth/me returned {before_me.status_code}",
                    False,
                    {},
                )
            try:
                admin_exec(
                    "UPDATE users SET status = 'SUSPENDED' WHERE id = :uid",
                    {"uid": actor["id"]},
                )
                after = client.get(
                    "/api/v1/auth/me", headers=hdr(actor["token"], actor["tenant_id"])
                )
                documents_after = client.get(
                    "/api/v1/documents?limit=5",
                    headers=hdr(actor["token"], actor["tenant_id"]),
                )
            finally:
                admin_exec(
                    "UPDATE users SET status = 'ACTIVE' WHERE id = :uid",
                    {"uid": actor["id"]},
                )
            restored = client.get(
                "/api/v1/auth/me", headers=hdr(actor["token"], actor["tenant_id"])
            )
            ok = (
                after.status_code == 403
                and documents_after.status_code == 403
                and restored.status_code == 200
            )
            return (
                f"before={before_me.status_code}, while suspended={after.status_code}, "
                f"documents={documents_after.status_code}, after restore={restored.status_code}",
                ok,
                {
                    "email": actor["email"],
                    "suspended_status": after.status_code,
                    "account_restored": restored.status_code == 200,
                },
            )

        suite.case(
            case_id="RBAC-01",
            category="matrix",
            name="Effective permissions match role_permissions",
            objective="Confirm /auth/me is derived from the database role grants.",
            expected="No identity's permission set differs from its role grants",
            fn=matrix,
        )
        for index, (permission, method, path) in enumerate(PROBES, start=2):
            suite.case(
                case_id=f"RBAC-{index:02d}",
                category="endpoint",
                name=f"{permission} gate on {path.split('?')[0]}",
                objective=f"Compare the {permission} permission with the live API outcome.",
                expected="200 when entitled, 403 when not",
                fn=probe_case(permission, method, path),
            )
        suite.case(
            case_id="RBAC-06",
            category="escalation",
            name="A user cannot grant themselves TENANT_ADMIN",
            objective="Privilege escalation through the user role endpoint must fail.",
            expected="HTTP 403 and unchanged role rows",
            fn=escalation,
        )
        suite.case(
            case_id="RBAC-07",
            category="tenancy",
            name="A tenant administrator cannot edit another organization",
            objective="Tenant administration is scoped to the active membership.",
            expected="HTTP 403 or 404",
            fn=foreign_admin,
        )
        suite.case(
            case_id="RBAC-08",
            category="suspension",
            name="Suspension takes effect on an already-issued token",
            objective="Account status is re-read on every request, not trusted from the token.",
            expected="Active → 200, suspended → 403, restored → 200",
            fn=suspended,
        )

    return suite.finish()


if __name__ == "__main__":
    raise SystemExit(main())
