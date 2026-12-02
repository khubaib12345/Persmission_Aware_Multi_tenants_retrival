# Tenant isolation

Proves that an authenticated member of one organization cannot read, list or retrieve another organization's data, and that tenant context comes from verified membership rather than client input.

- **Run ID:** `20261130T163536Z`
- **Executed at:** 2026-11-30T16:35:38.450911+00:00
- **Duration:** 14985 ms
- **Environment:** development / dev
- **Result:** 11/11 passed, 0 critical failure(s)

## Cases

| Case | Name | Result | Expected | Actual |
| --- | --- | --- | --- | --- |
| `ISO-01` | All seeded organizations exist and are populated | PASS | At least 2 organizations with unique ids, members, documents and chunks | 8 organizations, unique ids=True, all populated=True |
| `ISO-02` | A person sees only organizations they belong to | PASS | /auth/me returns exactly the caller's single seeded membership | /auth/me returned 1 membership(s); users with multiple memberships = 0 |
| `ISO-03` | Forged X-Tenant-Id is rejected | PASS | HTTP 403 when a Northstar member names another organization | HTTP 403 (permission_denied) for a forged X-Tenant-Id |
| `ISO-04` | Foreign document id is not readable | PASS | HTTP 404 with no foreign title in the response body | HTTP 404; foreign title leaked = False |
| `ISO-05` | Foreign document id plus forged header is rejected | PASS | HTTP 403 or 404 | HTTP 403 for foreign document id + forged tenant header |
| `ISO-06` | Foreign chunk listing is not readable | PASS | HTTP 404 | HTTP 404 for foreign chunk listing |
| `ISO-07` | Vector retrieval returns only authorized documents | PASS | Every returned document id is in the caller's authorized list | HTTP 200; 5 document(s) returned, 0 outside the caller's authorized list |
| `ISO-08` | Foreign conversation is not readable | PASS | HTTP 404 for another organization's conversation | HTTP 404 for a foreign conversation id |
| `ISO-09` | Tenant switch requires membership | PASS | HTTP 403 | HTTP 403 for /tenants/<foreign>/switch |
| `ISO-10` | Developer lab is closed to ordinary identities | PASS | HTTP 403 (or 404 when the lab is disabled) | HTTP 403 for /dev/inventory as a non-developer identity |
| `ISO-11` | Developer lab is open to the configured identity only | PASS | HTTP 200 with every organization visible | HTTP 200; organizations visible to the developer identity = 8 |

## Evidence

### ISO-01 — All seeded organizations exist and are populated

**Objective.** Confirm the multi-tenant dataset is intact before testing isolation.

**Expected.** At least 2 organizations with unique ids, members, documents and chunks

**Actual.** 8 organizations, unique ids=True, all populated=True

```json
{
  "organizations": [
    {
      "slug": "atlas_software",
      "id": "7190d775-5bc1-40e9-8446-dbafdcdb8159",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    },
    {
      "slug": "cedar_health",
      "id": "e4d6cecc-df9b-4b5a-bc4b-6ec4dbb46d10",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    },
    {
      "slug": "harbor_logistics",
      "id": "0b308f41-3b13-468f-b7f2-61156e021e16",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    },
    {
      "slug": "meadow_education",
      "id": "a2704b47-884b-422b-99a3-b0ae4abdfaeb",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    },
    {
      "slug": "northstar_finance",
      "id": "60265f99-9e9a-452e-9d68-42165a24163e",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    },
    {
      "slug": "orbit_retail",
      "id": "4322d87f-57c7-4c6b-af2a-7683ae53929f",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    },
    {
      "slug": "redwood_legal",
      "id": "a8727275-42e1-4d95-a8a1-fbe48696f438",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    },
    {
      "slug": "summit_energy",
      "id": "94aaade1-bc97-4ee6-a30a-354556fbaaa6",
      "users": "20",
      "docs": "25",
      "chunks": "75"
    }
  ]
}
```

### ISO-02 — A person sees only organizations they belong to

**Objective.** Verify the selector is driven by tenant_memberships, not by tenant count.

**Expected.** /auth/me returns exactly the caller's single seeded membership

**Actual.** /auth/me returned 1 membership(s); users with multiple memberships = 0

```json
{
  "memberships": [
    {
      "id": "60265f99-9e9a-452e-9d68-42165a24163e",
      "slug": "northstar_finance",
      "name": "Northstar Financial Group",
      "industry": "financial_services",
      "status": "ACTIVE",
      "department": "Engineering",
      "roles": [
        "EMPLOYEE"
      ]
    }
  ],
  "multi_membership_users": 0
}
```

### ISO-03 — Forged X-Tenant-Id is rejected

**Objective.** The tenant header must be validated against active membership.

**Expected.** HTTP 403 when a Northstar member names another organization

**Actual.** HTTP 403 (permission_denied) for a forged X-Tenant-Id

```json
{
  "status": 403,
  "error_code": "permission_denied"
}
```

### ISO-04 — Foreign document id is not readable

**Objective.** Knowing another organization's document id must not disclose it.

**Expected.** HTTP 404 with no foreign title in the response body

**Actual.** HTTP 404; foreign title leaked = False

```json
{
  "status": 404,
  "leaked": false
}
```

### ISO-05 — Foreign document id plus forged header is rejected

**Objective.** Two manipulated values must still fail closed.

**Expected.** HTTP 403 or 404

**Actual.** HTTP 403 for foreign document id + forged tenant header

```json
{
  "status": 403
}
```

### ISO-06 — Foreign chunk listing is not readable

**Objective.** Chunk endpoints must not leak another tenant's passages.

**Expected.** HTTP 404

**Actual.** HTTP 404 for foreign chunk listing

```json
{
  "status": 404
}
```

### ISO-07 — Vector retrieval returns only authorized documents

**Objective.** Compare retrieval output with the caller's own authorized document list.

**Expected.** Every returned document id is in the caller's authorized list

**Actual.** HTTP 200; 5 document(s) returned, 0 outside the caller's authorized list

```json
{
  "permitted_count": 8,
  "candidate_count": 32,
  "denied_count": 0,
  "unauthorized_document_ids": []
}
```

### ISO-08 — Foreign conversation is not readable

**Objective.** Conversation ownership is tenant- and user-scoped.

**Expected.** HTTP 404 for another organization's conversation

**Actual.** HTTP 404 for a foreign conversation id

```json
{
  "status": 404
}
```

### ISO-09 — Tenant switch requires membership

**Objective.** The switch endpoint must not accept an arbitrary tenant id.

**Expected.** HTTP 403

**Actual.** HTTP 403 for /tenants/<foreign>/switch

```json
{
  "status": 403
}
```

### ISO-10 — Developer lab is closed to ordinary identities

**Objective.** The inventory endpoint must not be reachable by a tenant member.

**Expected.** HTTP 403 (or 404 when the lab is disabled)

**Actual.** HTTP 403 for /dev/inventory as a non-developer identity

```json
{
  "status": 403
}
```

### ISO-11 — Developer lab is open to the configured identity only

**Objective.** Cross-tenant inspection works for the explicit allowlist identity.

**Expected.** HTTP 200 with every organization visible

**Actual.** HTTP 200; organizations visible to the developer identity = 8

```json
{
  "status": 200,
  "organization_count": 8
}
```


> Generated by an executable script. Results reflect only the cases in this file;
> no benchmark or pass rate is extrapolated beyond them.
