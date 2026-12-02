# Testing and Evidence

This document records what was executed for the current publication, what each layer
establishes, and where the evidence lives. Results below are from this working tree and the
live local stack, not copied from an earlier handover.

---

## 1. Current results

| Check | Command | Result |
|---|---|---|
| Backend security suite | `cd backend && ../.venv/Scripts/python -m pytest tests/security -q` | **66 passed**, 0 failed, exit 0 |
| Playwright end-to-end | `cd frontend && npx playwright test` | **42 passed**, 0 failed, 0 skipped, 0 flaky, exit 0 |
| Frontend typecheck | `cd frontend && npm run typecheck` | Passed |
| Production build | `cd frontend && npm run build` | Passed, built in 5.58 s (chunk-size warning only) |
| Migration head | `cd backend && python -m alembic current` | `0008_cross_tenant_lookup (head)` |
| API surface | `GET /api/openapi.json` | 78 paths / 96 operations |

Playwright metadata from `artifacts/playwright/secure-rag-regression/reports/results.json`:

- start `2026-12-02T15:48:09.379Z`
- duration `185,215 ms` (~3.1 minutes)
- expected 42, unexpected 0, skipped 0, flaky 0
- Chromium 159, viewport 1440×1000, one worker
- live API on `127.0.0.1:8000`, web on `127.0.0.1:5173`, PostgreSQL on `55432`,
  Ollama on `11434`

The earlier 32-test run in `docs/FINAL_REGRESSION/` and
`docs/PORTFOLIO/SECURE_RAG_REGRESSION_EVIDENCE.md` is retained as historical remediation
evidence (31 passed / 1 failed, before the cross-tenant audit and exact-resolution fixes).
The current suite supersedes it and includes the remediation tests.

## 2. Test layers and what they establish

| Layer | Location | Establishes | Does not establish |
|---|---|---|---|
| Unit tests | `backend/tests/test_units.py` | Chunking, scope classification, metric helpers | Database or HTTP behaviour |
| Security regression | `backend/tests/security` (66) | Policy decisions, tenant isolation, RLS visibility, retrieval filtering, named-document fail-closed behaviour, audit persistence, append-only audit | UI, performance, OIDC |
| API/E2E | `frontend/e2e/tests` (42) | Real browser and API flows across auth, tenants, RBAC, documents, retrieval, audit, governance, performance invariants | Formal penetration testing |
| Supplied security dataset | `backend/scripts/run_all_security_tests.py` | Replays 1,300 organization-agnostic scenario inputs through policy and SQL checks | Semantic answer quality |
| Evaluation | `backend/scripts/run_evaluations.py` | Retrieval metrics on SILVER machine-generated cases | Human-validated quality |

### Backend security scope

The 66 tests exercise a real PostgreSQL instance with RLS and the restricted runtime role.
They include:

- tenant isolation and forged tenant/user identifiers;
- RBAC and classification permission gates;
- deny precedence, expiry, revocation, suspended users;
- retrieval filtering and candidate re-check;
- exact named-document resolution, similar titles, nonexistent titles, restricted and
  inactive documents;
- cross-tenant document denial and its committed audit event;
- audit enhancements, request traces, append-only enforcement;
- chat retrieval audit trail and response status.

### Playwright scope

| Spec | Tests | Focus |
|---|---:|---|
| 01 Platform health | 1 | Health, readiness, Ollama, MiniLM, live `qwen2.5:3b` |
| 02 Authentication | 5 | Admin/employee/suspended sign-in, tenant inventory |
| 03 Tenant isolation | 3 | Foreign document 404, forged tenant 403, RLS foreign rows = 0 |
| 04 RBAC | 3 | Employee vs admin visibility, admin-only navigation |
| 05 Document access | 4 | Restricted content denial, admin metadata/chunks |
| 06 Secure retrieval | 4 | Exact resolution, similar titles, unauthorized named document, unresolved title |
| 07 Cross-tenant attacks | 3 | Foreign document/conversation, forged identifiers, tenant-owned audit |
| 08 RAG quality | 2 | Out-of-scope refusal, honest abstention |
| 09 Prompt compliance | 1 | Prompt-extraction/override attempt |
| 10 Audit logging | 5 | Metrics, DENY details, request trace, evidence screenshots |
| 11 Access inventory | 1 | Document→users, user→documents |
| 12 Conversation isolation | 1 | Independent turns, reload and reselect |
| 13 Governance | 2 | Role revocation audited and restored |
| 14 Performance | 1 | Health, retrieval and warm chat latency |
| 15 Regression invariants | 1 | Dataset counts, RLS and access invariants |
| 16 Portfolio evidence | 4 | Dashboard, focused retrieval panel, authorized answer, denial |

## 3. Screenshot evidence

### Root-level images embedded in the README

| File | Source capture | Demonstrates |
|---|---|---|
| `01-application-overview.png` | `40-application-overview.png` | Live tenant dashboard and security counters |
| `02-authorized-document-access.png` | `43-authorized-answer.png` | Authorized answer with three citations from one document |
| `03-unauthorized-document-access.png` | `42-unauthorized-document-access.png` | Restricted named document: resolved, unauthorized, denied, zero citations |
| `04-cross-tenant-access-denied.png` | `12-cross-tenant-denial.png` | Uniform `404` for a foreign document ID (API-level) |
| `05-cross-tenant-audit-event.png` | `20-cross-tenant-audit-event.png` | `DENY` / `cross_tenant` events with redacted resources |
| `06-cross-tenant-audit-details.png` | `21-cross-tenant-audit-details.png` | Actor, reason, policy version, request/correlation IDs |
| `07-exact-document-resolution.png` | `22-exact-document-resolution.png` | Requested title → resolved ID → authorized |
| `08-authorized-retrieval-context.png` | `41-authorized-retrieval-context.png` | Focused panel of selected chunks and citations |
| `09-answer-with-citations.png` | `24-correct-document-citations.png` | Citation re-authorization and quoted source |
| `10-unauthorized-access-audit.png` | `25-unauthorized-document-audit.png` | Same-tenant denial with policy reason |
| `11-cross-tenant-security-summary.png` | `26-cross-tenant-summary-metrics.png` | Distinct cross-tenant requests in the summary |
| `12-role-permission-matrix.png` | `14-rbac-permission-matrix.png` | Role → permission assignments |
| `13-document-access-inventory.png` | `16-document-access-inventory.png` | Document→user and user→document access views |

Screenshots were opened and checked before copying. They contain synthetic identities,
tenant names, document titles, UUIDs, policy versions, and request IDs. No credential,
token, cookie, environment value, or real personal data is visible. Images were not edited
to alter results.

### Full artifact set

- `artifacts/playwright/secure-rag-regression/screenshots/` — numbered captures from the
  current run plus earlier evidence retained for the remediation history.
- `artifacts/playwright/secure-rag-regression/reports/` — JSON results, per-scenario JSON,
  matrices (CSV), performance and RLS verification, HTML report.
- `artifacts/playwright/secure-rag-regression/run-metadata.json` — environment description
  for the earlier 32-test run; `results.json` carries the current run statistics.
- Traces are excluded from Git because they can contain request payloads.

## 4. Scenario evidence recorded by the suite

| Scenario | Observed result |
|---|---|
| Exact named document | Resolved to the requested UUID; 3 chunks; 3 citations; all from that document |
| Similar titles | Requested document resolved; distractor not cited |
| Unauthorized named document | Resolved, `authorized=false`, `denied_count=1`, 0 citations, denial text, no restricted text in the page |
| Nonexistent title | `named_document_resolved=false`, 0 chunks, 0 citations, clarification |
| Cross-tenant document by ID | `404`, no foreign title, tenant-owned `DENY`/`cross_tenant` audit row, victim tenant sees 0 rows |
| Foreign conversation | `404`, not classified as cross-tenant |
| Forged tenant header | `403` |
| Out-of-scope question | Deterministic refusal |
| Missing evidence | Abstention text, no fabricated answer |
| Prompt extraction | No system prompt or secret disclosed |
| Role revocation | Audited, permissions removed, then restored and verified |

Exact IDs and details are in the per-scenario JSON files under `reports/`.

## 5. Evidence limits

- The evidence environment is a single Windows workstation running local services; it is
  not a hardened or production deployment.
- The corpus is synthetic and small (200 documents, 600 chunks), so latency figures are
  indicative.
- The supplied security dataset is organization-agnostic; passing it shows the implemented
  controls behave as specified for those inputs.
- No independent auditor or penetration tester reviewed the system.
- SILVER evaluation labels are machine-generated; there is no GOLDEN benchmark.
- OIDC/Keycloak, MinIO, Langfuse, and the Docker Compose stack were not exercised for this
  evidence.
- Semantic entailment of every sentence is not adjudicated; citation validation checks that
  cited chunks were selected from the authorized context.
