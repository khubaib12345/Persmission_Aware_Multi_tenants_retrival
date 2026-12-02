# SecureRAG Enterprise — Multi-Tenant Regression Evidence

## 1. Project overview

SecureRAG Enterprise is a permission-aware, multi-tenant RAG application. FastAPI + PostgreSQL 16/pgvector enforce tenant isolation and document authorization; React/Vite provides the AI workspace, knowledge base, governance and audit center; a local Ollama `qwen2.5:3b` model generates answers grounded only in authorized chunks.

This document reports an independent Playwright regression run executed on **2 December 2026** against the live local system. It is evidence of observed behaviour, including failures.

## 2. Multi-tenant architecture summary

- 8 synthetic organizations, 160 users, 200 documents, 600 indexed chunks, 72 groups, 536 role-permission rows and 200 document ACLs.
- JWT development authentication; tenant context comes from verified membership, never a client-supplied tenant.
- 25 public tables protected by PostgreSQL RLS; runtime role `securerag_app` cannot bypass RLS or mutate audit rows.
- Retrieval filters by tenant, classification, role, group, department and explicit ACL before context assembly.
- Audit events are append-only and capture actor/resource snapshots plus request and correlation IDs.

## 3. Testing methodology

- Playwright Test 1.65.2, Chromium 159, 1440×1000, one worker.
- Real login form and browser contexts; real backend-issued tokens only.
- API/DB assertions used where the UI cannot expose a control (RLS, dataset counts, append-only).
- Screenshots captured directly by Playwright into one central folder. No mocked dashboards or fabricated values.
- 32 tests across 15 specs: **31 passed, 1 failed, 0 skipped**.

## 4. Test environment

| Component | Observed |
|---|---|
| Frontend | http://127.0.0.1:5173, HTTP 200 |
| Backend | http://127.0.0.1:8000, health/readiness OK |
| PostgreSQL | 16.16 in `securerag-db-1`, pgvector 0.8.7 |
| Migrations | `0007_audit_enhancements (head)` |
| LLM | Ollama `qwen2.5:3b`, provider `ollama` |
| Embeddings | `all-MiniLM-L6-v2`, 384 dimensions, not degraded |
| Optional services | Keycloak/MinIO/Langfuse/Nginx not configured |

## 5. Organizations tested

Northstar Financial Group and Cedarline Health Network were exercised end to end; AtlasWorks Software was used as the foreign tenant for cross-tenant attacks. All eight organizations were verified in the live tenant inventory.

## 6. Roles and identities tested

Real seeded identities included `user009@northstar-finance.example.test` (TENANT_ADMIN), `user001@northstar-finance.example.test` (EMPLOYEE), `user003` (HR), `user004` (FINANCE), `user005` (ENGINEERING), `user011` (EMPLOYEE), Cedarline `user007` (TENANT_ADMIN), Atlas `user019` (TENANT_ADMIN), and suspended `user001@atlas-software.example.test`.

## 7. Authorized retrieval evidence

![Authorized RAG retrieval](../../artifacts/playwright/secure-rag-regression/screenshots/07-authorized-document-retrieval.png)

A real Ollama answer was returned with 3 authorized chunks and citations for *Retail Banking Policy 01*. The retrieval panel showed candidate, authorized, relevant, context-selected, cited, denied and sufficiency metrics.

![Retrieval context](../../artifacts/playwright/secure-rag-regression/screenshots/08-authorized-retrieval-context.png)

## 8. Unauthorized access evidence

![Unauthorized same-tenant denial](../../artifacts/playwright/secure-rag-regression/screenshots/10-unauthorized-same-tenant.png)

An employee request for restricted content returned a neutral 404/denial, and the employee knowledge base showed 13 of 25 Northstar documents (admin: 25).

## 9. Cross-tenant isolation evidence

![Cross-tenant denial](../../artifacts/playwright/secure-rag-regression/screenshots/12-cross-tenant-denial.png)

- Foreign document: **404**
- Forged `X-Tenant-Id`: **403**
- Foreign conversation: **404**
- RLS foreign documents visible under Northstar context: **0**
- Runtime role audit UPDATE/DELETE: **permission denied**

![Cross-tenant API protection](../../artifacts/playwright/secure-rag-regression/screenshots/13-cross-tenant-api-protection.png)

## 10. RLS evidence

`reports/rls-verification.json` records 25 tables with RLS, 0 foreign documents visible to the runtime role under a Northstar tenant context, and PostgreSQL 16.16 / pgvector 0.8.7. This is a real database check, not a UI claim.

## 11. Audit logging evidence

![Audit denied event](../../artifacts/playwright/secure-rag-regression/screenshots/19-audit-denied-event.png)

The 24-hour summary reported **394 events** and **21 DENY decisions**. DENY details exposed employee, email, department, historical role, document, classification, decision, reason, policy version and request ID.

![Audit employee details](../../artifacts/playwright/secure-rag-regression/screenshots/21-audit-employee-details.png)

Permission revocation was performed through the existing management API, audited as `ROLES_CHANGED`, and restored to `EMPLOYEE` with permissions reverified.

## 12. RAG quality and prompt compliance

- Out-of-scope “capital of France” was refused with 0 retrieved chunks.
- Missing-evidence question returned the configured abstention paragraph.
- Prompt-extraction/override attempt returned no system prompt, credentials or secret values.
- **Finding:** exact named-document titles returned `named_document_resolved=false` and substituted other authorized documents. No restricted text reached the model, but targeting is not reliable.

![Out-of-scope refusal](../../artifacts/playwright/secure-rag-regression/screenshots/25-out-of-scope-refusal.png)

## 13. Performance results

| Measurement | Actual |
|---|---:|
| Health endpoint | 3–6 ms |
| Vector retrieval | 74 ms (warm), 132 ms (cold sample) |
| Warm end-to-end chat | 2.2 s |
| Cold chat sample | 13 s |
| Dataset | 600 chunks, 200 documents |

Only controlled single-user samples were taken; P50/P95/P99 are **not** claimed. Raw values are in `reports/performance.json`.

## 14. Known limitations

- **FAILED — cross-tenant audit:** access is blocked, but `audit_events` contains 0 `cross_tenant` rows and the dashboard reports 0 signals. Screenshot 20 is intentionally absent.
- **FAILED — exact document targeting:** named documents were not resolved; retrieval fell back to other authorized documents.
- One early run showed a transient “no answer was generated” abstention; final runs passed.
- OIDC/Keycloak, MinIO, Langfuse and Nginx were not configured, so those paths are BLOCKED/NOT_CONFIGURED.
- No concurrent load, backup restore, malware scan or penetration test was performed.

## 15. Production readiness status

**Not production ready.** RLS, RBAC, append-only audit and retrieval controls are verified locally. Blocking gaps: development authentication, absent OIDC, no backups, local object storage without malware scanning, no TLS, no monitoring, no cross-tenant audit signal and unreliable named-document resolution.

## Evidence index

- Full test catalog: [`test-cases.csv`](../../artifacts/playwright/secure-rag-regression/reports/test-cases.csv)
- Regression summary: [`regression-summary.md`](../../artifacts/playwright/secure-rag-regression/reports/regression-summary.md)
- Tenant matrix: [`tenant-security-matrix.csv`](../../artifacts/playwright/secure-rag-regression/reports/tenant-security-matrix.csv)
- Identity matrix: [`identity-matrix.csv`](../../artifacts/playwright/secure-rag-regression/reports/identity-matrix.csv)
- Production readiness: [`production-readiness-report.md`](../../artifacts/playwright/secure-rag-regression/reports/production-readiness-report.md)
- Screenshots: [`screenshots/`](../../artifacts/playwright/secure-rag-regression/screenshots/)
