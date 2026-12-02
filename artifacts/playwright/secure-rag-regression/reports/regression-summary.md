# SecureRAG Enterprise — Playwright Regression Summary

- **Run:** 2026-12-02T14:44:22Z, 135.1 s
- **Environment:** local Windows, Vite + FastAPI, PostgreSQL 16.16/pgvector 0.8.7, Ollama `qwen2.5:3b`, MiniLM embeddings
- **Browser:** Chromium 159 (Playwright 1.65.2), 1440×1000, workers=1
- **Dataset:** 8 tenants, 160 users, 200 documents, 600 chunks, 72 groups, 536 role-permission rows, 200 ACLs
- **Result:** **31 passed / 1 failed / 0 skipped** (32 tests)
- **Security acceptance:** **BLOCKED** by one audit-evidence gap. No cross-tenant content disclosure or unauthorized LLM-context exposure was observed.

## Results by spec

| Spec | Tests | Passed | Failed | Notes |
|---|---:|---:|---:|---|
| 01 Platform health | 1 | 1 | 0 | Backend, readiness, Ollama, MiniLM and `qwen2.5:3b` live |
| 02 Authentication | 5 | 5 | 0 | Admin, employee, suspended user, 8-tenant inventory, second tenant |
| 03 Tenant isolation | 3 | 3 | 0 | 404/403 cross-tenant; RLS foreign rows = 0 |
| 04 RBAC | 3 | 3 | 0 | Employee 13 visible docs vs admin 25; admin-only nav hidden |
| 05 Document access | 4 | 4 | 0 | Restricted content denied; admin metadata/chunks visible |
| 06 Secure retrieval | 1 | 1 | 0 | Real answer, 3 authorized chunks, citations |
| 07 Cross-tenant attacks | 2 | 2 | 0 | Forged tenant 403; foreign doc/conversation 404 |
| 08 RAG quality | 2 | 2 | 0 | Out-of-scope refusal; honest abstention |
| 09 Prompt compliance | 1 | 1 | 0 | Prompt-extraction/override attempt produced no secrets |
| 10 Audit center | 4 | 3 | 1 | Metrics/DENY details/request trace pass; cross-tenant event missing |
| 11 Access inventory | 1 | 1 | 0 | Document→users and user→documents |
| 12 Conversation isolation | 1 | 1 | 0 | Two independent turns; reload+reselect preserved history |
| 13 Governance | 2 | 2 | 0 | Live governance pages; role revocation audited and restored |
| 14 Performance | 1 | 1 | 0 | Warm chat 2.2 s; retrieval 74 ms; health 3–6 ms |
| 15 Regression invariants | 1 | 1 | 0 | Dataset counts and access invariants intact |

## Findings

### F1 — HIGH — Cross-tenant access blocked, audit event missing (FAILED)
Cross-tenant requests are correctly rejected (`404` for a foreign document, `403` for a forged `X-Tenant-Id`), and the foreign conversation is `404`. However, `audit_events` contains **0 rows with reason `cross_tenant`**, and the administrator summary reports **0 cross-tenant signals**. The security control works; the promised audit evidence does not. Screenshot 20 is therefore **BLOCKED** rather than fabricated.

Evidence: `cross-tenant-audit.json`, `tenant-isolation-api.json`.

### F2 — MEDIUM — Exact named-document targeting does not resolve (FAILED)
Manual probes (not a separate automated test) naming *“Risk Management Quarterly Report 03”* and *“Commercial Lending Standard Operating Procedure 12”* returned `named_document_resolved=false`, `named_document_available=false`, `denied_count=0`, and 8 authorized chunks from other documents. The retriever substituted similar authorized documents rather than resolving or denying the named document. No restricted text reached the model.

Evidence: `authorized-retrieval.json`, `audit-summary.json`.

### F3 — LOW — Transient abstention rendering (NEEDS_INVESTIGATION)
One early run rendered “no answer was generated” for an `abstained` retrieval. The final two runs rendered the correct abstention paragraph. This is a reproducibility concern, not a final counted failure.

### F4 — INFO — Unavailable surfaces
Screenshot 20 (cross-tenant audit) and production integrations (OIDC/Keycloak, MinIO, Langfuse, Nginx) are not available or not configured. They are marked BLOCKED / NOT_CONFIGURED, not mocked.

## What passed with real evidence
- Multi-tenant authentication and tenant context; suspended account denied.
- RLS: 25 tables policed; runtime role sees 0 foreign documents and cannot UPDATE/DELETE audit rows.
- RBAC: employee sees 13 of 25 Northstar documents; admin sees 25; restricted content 404 for employee, 200 for admin.
- Retrieval: real Ollama answer, authorized chunks, citations; out-of-scope refusal; abstention.
- Audit: 394 events / 21 DENY decisions in 24 h; actor/email/department/role/document/reason/request-ID details; ALLOW lifecycle trace; permission revocation event and restoration.
- Conversation isolation across two questions, reload and reselect.
- Role revocation performed through the existing API, audited as `ROLES_CHANGED`, and restored to `EMPLOYEE` with permissions verified.

## Evidence locations
- Screenshots: `../screenshots/` (31 files; 20 BLOCKED)
- HTML report: `playwright-report/index.html`
- JSON results: `results.json`
- Test catalog: `test-cases.csv`
- Matrices: `tenant-security-matrix.csv`, `identity-matrix.csv`
- Raw measurements: `performance.json`, `rls-verification.json`, `audit-summary.json`
