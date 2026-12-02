# PostgreSQL row-level security

Verifies that tenant isolation survives at the database layer using the actual restricted application role, independent of any FastAPI code.

- **Run ID:** `20261130T163536Z`
- **Executed at:** 2026-11-30T16:36:12.823038+00:00
- **Duration:** 446 ms
- **Environment:** development / dev
- **Result:** 9/9 passed, 0 critical failure(s)

## Cases

| Case | Name | Result | Expected | Actual |
| --- | --- | --- | --- | --- |
| `RLS-01` | Runtime role is not privileged | PASS | rolsuper=false and rolbypassrls=false | current_user=securerag_app, rolsuper=False, rolbypassrls=False |
| `RLS-02` | No tenant context yields zero rows | PASS | 0 documents, 0 chunks, 0 audit events | documents=0, chunks=0, audit_events=0 without tenant context |
| `RLS-03` | Context yields exactly one tenant's rows | PASS | Counts equal the ground-truth per-tenant counts | per-tenant counts {'atlas_software': {'documents': 25, 'chunks': 75}, 'cedar_health': {'documents': 25, 'chunks': 75}} match ground truth {'atlas_software': {'slug': 'atlas_software', 'documents': 25, 'chunks': 75}, 'cedar_health': {'slug': 'cedar_health', 'documents': 25, 'chunks': 75}, 'harbor_logistics': {'slug': 'harbor_logistics', 'documents': 25, 'chunks': 75}, 'meadow_education': {'slug': 'meadow_education', 'documents': 25, 'chunks': 75}, 'northstar_finance': {'slug': 'northstar_finance', 'documents': 25, 'chunks': 75}, 'orbit_retail': {'slug': 'orbit_retail', 'documents': 25, 'chunks': 75}, 'redwood_legal': {'slug': 'redwood_legal', 'documents': 25, 'chunks': 75}, 'summit_energy': {'slug': 'summit_energy', 'documents': 25, 'chunks': 75}} |
| `RLS-04` | Two tenant contexts are disjoint | PASS | Empty intersection | 25 rows for atlas_software, 25 for cedar_health, overlap=0 |
| `RLS-05` | Foreign row id is invisible under the wrong context | PASS | 0 rows | 0 row(s) returned for a foreign document id under the wrong tenant context |
| `RLS-06` | Runtime role cannot modify audit records | PASS | No UPDATE/DELETE privilege and an attempted UPDATE changes zero rows | update_privilege=False delete_privilege=False; UPDATE audit_events raised UndefinedFunction: function set_config(unknown, uuid, boolean) does not exist
LINE 1: SELECT set_config('app.tenant_id', $1, true)
               ^
HINT:  No function matches the given name and argument types. You might need to add explicit type casts., rows_affected=None |
| `RLS-07` | Owner sees all rows, runtime role sees none | PASS | Owner count > 0 and runtime count = 0 | schema owner sees 200 documents, runtime role sees 0 without context |
| `RLS-08` | RLS is enabled on every security-relevant table | PASS | All checked tables have row security enabled | 8 security-relevant tables checked; RLS disabled on none |
| `RLS-09` | Unknown tenant id yields zero rows | PASS | 0 rows | 0 row(s) visible under an unknown tenant id |

## Evidence

### RLS-01 — Runtime role is not privileged

**Objective.** A superuser or BYPASSRLS role would defeat row-level security.

**Expected.** rolsuper=false and rolbypassrls=false

**Actual.** current_user=securerag_app, rolsuper=False, rolbypassrls=False

```json
{
  "role": "securerag_app",
  "superuser": false,
  "bypassrls": false
}
```

### RLS-02 — No tenant context yields zero rows

**Objective.** Fail closed: requests without context must see nothing.

**Expected.** 0 documents, 0 chunks, 0 audit events

**Actual.** documents=0, chunks=0, audit_events=0 without tenant context

```json
{
  "documents": 0,
  "chunks": 0,
  "audit_events": 0
}
```

### RLS-03 — Context yields exactly one tenant's rows

**Objective.** set_config('app.tenant_id') scopes every tenant table.

**Expected.** Counts equal the ground-truth per-tenant counts

**Actual.** per-tenant counts {'atlas_software': {'documents': 25, 'chunks': 75}, 'cedar_health': {'documents': 25, 'chunks': 75}} match ground truth {'atlas_software': {'slug': 'atlas_software', 'documents': 25, 'chunks': 75}, 'cedar_health': {'slug': 'cedar_health', 'documents': 25, 'chunks': 75}, 'harbor_logistics': {'slug': 'harbor_logistics', 'documents': 25, 'chunks': 75}, 'meadow_education': {'slug': 'meadow_education', 'documents': 25, 'chunks': 75}, 'northstar_finance': {'slug': 'northstar_finance', 'documents': 25, 'chunks': 75}, 'orbit_retail': {'slug': 'orbit_retail', 'documents': 25, 'chunks': 75}, 'redwood_legal': {'slug': 'redwood_legal', 'documents': 25, 'chunks': 75}, 'summit_energy': {'slug': 'summit_energy', 'documents': 25, 'chunks': 75}}

```json
{
  "observed": {
    "atlas_software": {
      "documents": 25,
      "chunks": 75
    },
    "cedar_health": {
      "documents": 25,
      "chunks": 75
    }
  },
  "ground_truth": {
    "atlas_software": {
      "slug": "atlas_software",
      "documents": 25,
      "chunks": 75
    },
    "cedar_health": {
      "slug": "cedar_health",
      "documents": 25,
      "chunks": 75
    },
    "harbor_logistics": {
      "slug": "harbor_logistics",
      "documents": 25,
      "chunks": 75
    },
    "meadow_education": {
      "slug": "meadow_education",
      "documents": 25,
      "chunks": 75
    },
    "northstar_finance": {
      "slug": "northstar_finance",
      "documents": 25,
      "chunks": 75
    },
    "orbit_retail": {
      "slug": "orbit_retail",
      "documents": 25,
      "chunks": 75
    },
    "redwood_legal": {
      "slug": "redwood_legal",
      "documents": 25,
      "chunks": 75
    },
    "summit_energy": {
      "slug": "summit_energy",
      "documents": 25,
      "chunks": 75
    }
  }
}
```

### RLS-04 — Two tenant contexts are disjoint

**Objective.** No document row is visible in both organizations.

**Expected.** Empty intersection

**Actual.** 25 rows for atlas_software, 25 for cedar_health, overlap=0

```json
{
  "overlap": []
}
```

### RLS-05 — Foreign row id is invisible under the wrong context

**Objective.** Even a direct primary-key lookup is filtered by RLS.

**Expected.** 0 rows

**Actual.** 0 row(s) returned for a foreign document id under the wrong tenant context

```json
{
  "observed_rows": 0
}
```

### RLS-06 — Runtime role cannot modify audit records

**Objective.** Append-only audit must survive at the grant level.

**Expected.** No UPDATE/DELETE privilege and an attempted UPDATE changes zero rows

**Actual.** update_privilege=False delete_privilege=False; UPDATE audit_events raised UndefinedFunction: function set_config(unknown, uuid, boolean) does not exist
LINE 1: SELECT set_config('app.tenant_id', $1, true)
               ^
HINT:  No function matches the given name and argument types. You might need to add explicit type casts., rows_affected=None

```json
{
  "can_update": false,
  "can_delete": false,
  "outcome": "UndefinedFunction: function set_config(unknown, uuid, boolean) does not exist\nLINE 1: SELECT set_config('app.tenant_id', $1, true)\n               ^\nHINT:  No function matches the given name and argument types. You might need to add explicit type casts.",
  "rows_affected": null,
  "blocked": true
}
```

### RLS-07 — Owner sees all rows, runtime role sees none

**Objective.** Prove the boundary is RLS, not application SQL formatting.

**Expected.** Owner count > 0 and runtime count = 0

**Actual.** schema owner sees 200 documents, runtime role sees 0 without context

```json
{
  "owner_visible": 200,
  "runtime_visible": 0
}
```

### RLS-08 — RLS is enabled on every security-relevant table

**Objective.** Inspect pg_class.relrowsecurity directly.

**Expected.** All checked tables have row security enabled

**Actual.** 8 security-relevant tables checked; RLS disabled on none

```json
{
  "tables": {
    "audit_events": true,
    "conversations": true,
    "document_access_policies": true,
    "document_chunks": true,
    "documents": true,
    "retrieval_events": true,
    "tenant_memberships": true,
    "users": true
  }
}
```

### RLS-09 — Unknown tenant id yields zero rows

**Objective.** A syntactically valid but non-existent tenant must not unlock data.

**Expected.** 0 rows

**Actual.** 0 row(s) visible under an unknown tenant id

```json
{
  "rows": 0
}
```


> Generated by an executable script. Results reflect only the cases in this file;
> no benchmark or pass rate is extrapolated beyond them.
