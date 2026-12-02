# Cross-Tenant Audit Remediation

## Finding

Northstar employees were correctly denied access to Cedarline and AtlasWorks documents with HTTP 404, but the denial was not persisted as a `cross_tenant` audit event. The Northstar security dashboard therefore reported zero cross-tenant signals even though foreign document IDs had been requested.

## Root cause

`backend/app/api/routes/documents.py::_require_document_access` performed a "global" lookup before applying the normal tenant lookup:

```python
select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
```

That query ran in the ordinary request session, which is subject to the `documents` row-level-security policy. With `app.tenant_id` set to Northstar, PostgreSQL correctly hid the Cedarline row. The application therefore received `None`, could not distinguish "foreign document" from "nonexistent document", skipped the `record_denial_committed(...)` branch, and raised the ordinary 404 from `_document_or_404`.

The 404 was secure but the audit boundary was never reached. This was an observability defect, not an authorization bypass.

## Correction

Added a deliberately narrow database helper in Alembic revision `0008_cross_tenant_lookup`:

```sql
app_document_tenant_id(p_document_id uuid) RETURNS uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public
```

- It returns only the owning tenant UUID for an existing, non-deleted document.
- It returns no title, content, classification, owner, filename, chunk, or existence detail to the caller.
- `EXECUTE` is revoked from `PUBLIC` and granted only to `securerag_app`.
- It does not grant table privileges, bypass RLS for application queries, or change any RLS policy.

`_require_document_access` now calls this helper before the tenant-scoped lookup. When the owner tenant differs from the authenticated subject's tenant it:

1. Uses the authenticated `context.user.id` and `context.subject.tenant_id`.
2. Records `DOCUMENT_ACCESS_DENIED` with `decision=DENY` and `reason=cross_tenant` under the **requesting** tenant.
3. Stores a deterministic redacted reference (`redacted:<sha256 prefix>`) and a metadata fingerprint, not the foreign UUID or title.
4. Commits the denial through the existing independent `record_denial_committed` transaction, so the subsequent 404 rollback cannot discard it.
5. Raises the same safe `NotFound("Document not found.")` response.

The route helper is shared by document metadata, content/download, chunks, versions, access-policy, and access-history paths that call `_require_document_access`.

## Actual committed evidence

The Playwright Test A run produced this Northstar-scoped event:

| Field | Value |
|---|---|
| Event ID | `b10ff11e-3c95-4e5a-bc4b-9ba99daeae53` |
| Request ID | `req_34d42b5996f149fcaf6b9c655e95054c` |
| Correlation ID | `req_34d42b5996f149fcaf6b9c655e95054c` |
| Actor | `Test User 1-001` / `user001@northstar-finance.example.test` |
| Actor user ID | `d8ed2977-a140-4e88-9f43-f338f32a5431` |
| Requesting tenant | `6155ceb1-1245-49bb-9742-1050e9e426ae` (Northstar Financial Group) |
| Department snapshot | `People` |
| Role snapshot | `["EMPLOYEE"]` |
| Action | `DOCUMENT_ACCESS_DENIED` |
| Decision | `DENY` |
| Reason | `cross_tenant` |
| Resource type | `document` |
| Resource reference | `redacted:99927bc200176132153cb927d8480bd3` |
| Resource title | `NULL` |
| Resource classification | `NULL` |
| Policy version | `policy-7ed85b039acdb785` |
| Timestamp | `2026-12-02 15:14:50.835035+00` |

The same request returned HTTP 404. The response body did not contain the Cedarline document ID or title. The Cedarline administrator's audit query for that request ID returned zero events; the Northstar administrator's query returned exactly one.

## Dashboard and metric definition

`GET /api/v1/audit/security-summary` now counts **distinct committed `DENY` request IDs** whose reason is `cross_tenant` or `tenant_membership_invalid`. This prevents one request from incrementing the signal multiple times if several audit rows share its request ID.

At the full Playwright capture the dashboard and API both reported **9** cross-tenant signals. After subsequent regression activity the persisted count was **10** (all `DENY`). The counter is derived from audit rows; no frontend counter is incremented by a test.

## Cross-tenant conversation and retrieval policy

- **Foreign conversation:** Test B confirmed HTTP 404 and **zero** `cross_tenant` events. A missing or inaccessible conversation is treated as an ordinary missing resource; the application does not manufacture an attack classification without evidence.
- **Vector retrieval:** A permission-filtered query that returns no authorized results remains a normal no-result/abstention. It is not recorded as cross-tenant merely because no candidate survived.
- **Explicit foreign document ID:** This is treated as an explicit cross-tenant attempt because a real foreign resource identifier was supplied and verified at the authorization boundary.

## Verification performed

- `pytest tests/security -q`: **66 passed**.
- Playwright Test A: 404, no foreign ID/title in the response or chat stream, committed Northstar DENY, Northstar admin visibility, Cedar admin invisibility.
- Runtime RLS check: foreign documents visible under the Northstar runtime context = **0**.
- Append-only check: runtime `UPDATE audit_events ...` and `DELETE FROM audit_events ...` both returned `permission denied for table audit_events`.
- Frontend build and TypeScript check passed.

## Limitations

- The new helper audits non-deleted documents. A soft-deleted foreign ID is treated as nonexistent and does not generate a cross-tenant event.
- Conversation access is intentionally not auto-classified as cross-tenant; only explicit document access is audited with `reason=cross_tenant`.
- The audit UI displays the redacted fingerprint, which supports correlation but is not reversible to the foreign document ID or title.
