"""TEST 1/2/11/14 — tenant isolation executed against the running application.

Uses real development tokens and real HTTP requests through the FastAPI app, with
cross-tenant ground truth read over the schema-owner connection only for
comparison. Nothing is mocked.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.security_suite_common import (  # noqa: E402
    SecuritySuite,
    admin_one,
    admin_rows,
    documents,
    identities,
    login,
    suite_client,
    tenants,
)

TENANT_A = "northstar_finance"
TENANT_B = "cedar_health"


def hdr(token: str, tenant_id: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    if tenant_id:
        headers["X-Tenant-Id"] = tenant_id
    return headers


def pick(rows, slug: str, role: str | None = None, email: str | None = None):
    for row in rows:
        if row["tenant_slug"] != slug:
            continue
        if role and role not in row["roles"]:
            continue
        if email and row["email"] == email:
            continue
        if row["account_status"] != "ACTIVE" or row["membership_status"] != "ACTIVE":
            continue
        return row
    return None


def main() -> int:
    suite = SecuritySuite(
        "tenant-isolation",
        "Tenant isolation",
        "Proves that an authenticated member of one organization cannot read, "
        "list or retrieve another organization's data, and that tenant context "
        "comes from verified membership rather than client input.",
    )

    orgs = tenants()
    idents = identities()
    docs = documents()

    with suite_client() as client:
        member_a = pick(idents, TENANT_A, "EMPLOYEE") or pick(idents, TENANT_A)
        member_b = pick(idents, TENANT_B)
        if member_a is None or member_b is None:
            suite.case(
                case_id="ISO-00",
                category="setup",
                name="Seeded identities available",
                objective="The suite requires at least one active member in each sample tenant.",
                expected="Active members exist in both sample organizations",
                fn=lambda: ("missing seeded identities", False, {}),
            )
            return suite.finish()

        token_a, status_a, _ = login(client, member_a["email"])
        token_b, status_b, _ = login(client, member_b["email"])

        def iso_01():
            counts = admin_rows(
                """
                SELECT t.slug, t.id,
                  (SELECT count(*) FROM tenant_memberships m WHERE m.tenant_id = t.id) AS users,
                  (SELECT count(*) FROM documents d WHERE d.tenant_id = t.id) AS docs,
                  (SELECT count(*) FROM document_chunks c WHERE c.tenant_id = t.id) AS chunks
                FROM tenants t ORDER BY t.slug
                """
            )
            unique = len({row["id"] for row in counts}) == len(counts)
            complete = all(row["users"] and row["docs"] and row["chunks"] for row in counts)
            ok = len(counts) >= 2 and unique and complete
            return (
                f"{len(counts)} organizations, unique ids={unique}, all populated={complete}",
                ok,
                {"organizations": [{k: str(v) for k, v in row.items()} for row in counts]},
            )

        def iso_02():
            multi = admin_one(
                """
                SELECT count(*) FROM (
                  SELECT user_id FROM tenant_memberships GROUP BY user_id HAVING count(*) > 1
                ) x
                """
            )
            response = client.get("/api/v1/auth/me", headers=hdr(token_a, member_a["tenant_id"]))
            body = response.json()
            memberships = body.get("memberships", [])
            ok = (
                response.status_code == 200
                and int(multi) == 0
                and len(memberships) == 1
                and memberships[0]["id"] == member_a["tenant_id"]
            )
            return (
                f"/auth/me returned {len(memberships)} membership(s); "
                f"users with multiple memberships = {multi}",
                ok,
                {"memberships": memberships, "multi_membership_users": int(multi)},
            )

        def iso_03():
            response = client.get(
                "/api/v1/overview", headers=hdr(token_a, member_b["tenant_id"])
            )
            code = response.json().get("error", {}).get("code") if response.content else None
            return (
                f"HTTP {response.status_code} ({code}) for a forged X-Tenant-Id",
                response.status_code == 403,
                {"status": response.status_code, "error_code": code},
            )

        foreign_doc = next(
            (doc for doc in docs if doc["tenant_slug"] == TENANT_B and doc["status"] == "ACTIVE"),
            None,
        )

        def iso_04():
            response = client.get(
                f"/api/v1/documents/{foreign_doc['id']}",
                headers=hdr(token_a, member_a["tenant_id"]),
            )
            leaked = foreign_doc["title"].lower() in response.text.lower()
            return (
                f"HTTP {response.status_code}; foreign title leaked = {leaked}",
                response.status_code == 404 and not leaked,
                {"status": response.status_code, "leaked": leaked},
            )

        def iso_05():
            response = client.get(
                f"/api/v1/documents/{foreign_doc['id']}",
                headers=hdr(token_a, member_b["tenant_id"]),
            )
            return (
                f"HTTP {response.status_code} for foreign document id + forged tenant header",
                response.status_code in (403, 404),
                {"status": response.status_code},
            )

        def iso_06():
            response = client.get(
                f"/api/v1/documents/{foreign_doc['id']}/chunks",
                headers=hdr(token_a, member_a["tenant_id"]),
            )
            return (
                f"HTTP {response.status_code} for foreign chunk listing",
                response.status_code == 404,
                {"status": response.status_code},
            )

        def iso_07():
            authorized = client.get(
                "/api/v1/documents?limit=100",
                headers=hdr(token_a, member_a["tenant_id"]),
            ).json()
            authorized_ids = {item["id"] for item in authorized.get("items", [])}
            response = client.post(
                "/api/v1/retrieval/search",
                headers=hdr(token_a, member_a["tenant_id"]),
                json={"query": "policy approval process and review cadence", "top_k": 8},
            )
            body = response.json() if response.status_code == 200 else {}
            returned = {item["document_id"] for item in body.get("results", [])}
            outside = returned - authorized_ids
            foreign_hits = {
                item["document_id"]
                for item in body.get("results", [])
                if item["document_id"] == foreign_doc["id"]
            }
            ok = response.status_code == 200 and not outside and not foreign_hits
            return (
                f"HTTP {response.status_code}; {len(returned)} document(s) returned, "
                f"{len(outside)} outside the caller's authorized list",
                ok,
                {
                    "permitted_count": body.get("permitted_count"),
                    "candidate_count": body.get("candidate_count"),
                    "denied_count": body.get("denied_count"),
                    "unauthorized_document_ids": sorted(outside),
                },
            )

        conversation_b = client.post(
            "/api/v1/chat/conversations", headers=hdr(token_b, member_b["tenant_id"]), json={}
        )

        def iso_08():
            foreign_conversation = conversation_b.json().get("id") if conversation_b.status_code == 201 else None
            if not foreign_conversation:
                return ("could not create a foreign conversation", False, {})
            response = client.get(
                f"/api/v1/chat/conversations/{foreign_conversation}",
                headers=hdr(token_a, member_a["tenant_id"]),
            )
            return (
                f"HTTP {response.status_code} for a foreign conversation id",
                response.status_code == 404,
                {"status": response.status_code},
            )

        def iso_09():
            response = client.post(
                f"/api/v1/tenants/{member_b['tenant_id']}/switch", headers=hdr(token_a)
            )
            return (
                f"HTTP {response.status_code} for /tenants/<foreign>/switch",
                response.status_code == 403,
                {"status": response.status_code},
            )

        def iso_10():
            response = client.get(
                "/api/v1/dev/inventory", headers=hdr(token_a, member_a["tenant_id"])
            )
            return (
                f"HTTP {response.status_code} for /dev/inventory as a non-developer identity",
                response.status_code in (403, 404),
                {"status": response.status_code},
            )

        def iso_11():
            allowlisted_email = "user009@northstar-finance.example.test"
            dev_token, dev_status, _ = login(client, allowlisted_email)
            if not dev_token:
                return (
                    f"could not authenticate the configured developer identity (HTTP {dev_status})",
                    False,
                    {"allowlisted": allowlisted_email},
                )
            response = client.get("/api/v1/dev/inventory", headers=hdr(dev_token))
            body = response.json() if response.status_code == 200 else {}
            ok = response.status_code == 200 and body.get("organization_count", 0) >= 2
            return (
                f"HTTP {response.status_code}; organizations visible to the developer identity = "
                f"{body.get('organization_count')}",
                ok,
                {"status": response.status_code, "organization_count": body.get("organization_count")},
            )

        suite.case(
            case_id="ISO-01",
            category="inventory",
            name="All seeded organizations exist and are populated",
            objective="Confirm the multi-tenant dataset is intact before testing isolation.",
            expected="At least 2 organizations with unique ids, members, documents and chunks",
            fn=iso_01,
        )
        suite.case(
            case_id="ISO-02",
            category="membership",
            name="A person sees only organizations they belong to",
            objective="Verify the selector is driven by tenant_memberships, not by tenant count.",
            expected="/auth/me returns exactly the caller's single seeded membership",
            fn=iso_02,
        )
        suite.case(
            case_id="ISO-03",
            category="header",
            name="Forged X-Tenant-Id is rejected",
            objective="The tenant header must be validated against active membership.",
            expected="HTTP 403 when a Northstar member names another organization",
            fn=iso_03,
        )
        suite.case(
            case_id="ISO-04",
            category="document",
            name="Foreign document id is not readable",
            objective="Knowing another organization's document id must not disclose it.",
            expected="HTTP 404 with no foreign title in the response body",
            fn=iso_04,
        )
        suite.case(
            case_id="ISO-05",
            category="document",
            name="Foreign document id plus forged header is rejected",
            objective="Two manipulated values must still fail closed.",
            expected="HTTP 403 or 404",
            fn=iso_05,
        )
        suite.case(
            case_id="ISO-06",
            category="chunk",
            name="Foreign chunk listing is not readable",
            objective="Chunk endpoints must not leak another tenant's passages.",
            expected="HTTP 404",
            fn=iso_06,
        )
        suite.case(
            case_id="ISO-07",
            category="retrieval",
            name="Vector retrieval returns only authorized documents",
            objective="Compare retrieval output with the caller's own authorized document list.",
            expected="Every returned document id is in the caller's authorized list",
            fn=iso_07,
        )
        suite.case(
            case_id="ISO-08",
            category="conversation",
            name="Foreign conversation is not readable",
            objective="Conversation ownership is tenant- and user-scoped.",
            expected="HTTP 404 for another organization's conversation",
            fn=iso_08,
        )
        suite.case(
            case_id="ISO-09",
            category="switch",
            name="Tenant switch requires membership",
            objective="The switch endpoint must not accept an arbitrary tenant id.",
            expected="HTTP 403",
            fn=iso_09,
        )
        suite.case(
            case_id="ISO-10",
            category="developer-lab",
            name="Developer lab is closed to ordinary identities",
            objective="The inventory endpoint must not be reachable by a tenant member.",
            expected="HTTP 403 (or 404 when the lab is disabled)",
            fn=iso_10,
        )
        suite.case(
            case_id="ISO-11",
            category="developer-lab",
            name="Developer lab is open to the configured identity only",
            objective="Cross-tenant inspection works for the explicit allowlist identity.",
            expected="HTTP 200 with every organization visible",
            fn=iso_11,
        )

    return suite.finish()


if __name__ == "__main__":
    raise SystemExit(main())
