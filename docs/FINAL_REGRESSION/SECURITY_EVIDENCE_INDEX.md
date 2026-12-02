# Security Evidence Index

Evidence root: `artifacts/playwright/secure-rag-regression/`

All screenshots were captured by Playwright against the running Vite frontend and FastAPI backend. No audit event or dashboard count was inserted or edited for evidence.

## Required screenshots

| # | File | What it proves | Producing test |
|---|---|---|---|
| 20 | [`20-cross-tenant-audit-event.png`](../../artifacts/playwright/secure-rag-regression/screenshots/20-cross-tenant-audit-event.png) | Northstar DENY feed contains a committed `cross_tenant` event for the employee, with a redacted resource and no foreign title | `10-audit-logging.spec.ts` |
| 21 | [`21-cross-tenant-audit-details.png`](../../artifacts/playwright/secure-rag-regression/screenshots/21-cross-tenant-audit-details.png) | Detail panel: actor `user001@northstar...`, `EMPLOYEE`, requesting tenant, `DENY`, `cross_tenant`, request/correlation IDs, redacted reference and fingerprint | `10-audit-logging.spec.ts` |
| 22 | [`22-exact-document-resolution.png`](../../artifacts/playwright/secure-rag-regression/screenshots/22-exact-document-resolution.png) | Exact requested title, resolved ID `9d195014`, resolution `resolved`, authorized `yes`, 3 context chunks, 3 citations | `06-secure-retrieval.spec.ts` |
| 23 | [`23-exact-document-retrieval-context.png`](../../artifacts/playwright/secure-rag-regression/screenshots/23-exact-document-retrieval-context.png) | Retrieval panel with selected chunk count, citation count and the exact-source context | `06-secure-retrieval.spec.ts` |
| 24 | [`24-correct-document-citations.png`](../../artifacts/playwright/secure-rag-regression/screenshots/24-correct-document-citations.png) | Citation preview is the resolved `Retail Banking Policy 01` document, not another authorized document | `06-secure-retrieval.spec.ts` |
| 25 | [`25-unauthorized-document-audit.png`](../../artifacts/playwright/secure-rag-regression/screenshots/25-unauthorized-document-audit.png) | Unauthorized named restricted document produces a same-tenant `DENY` audit event with reason `missing_classification_permission:documents.read.restricted` | `10-audit-logging.spec.ts` |
| 26 | [`26-cross-tenant-summary-metrics.png`](../../artifacts/playwright/secure-rag-regression/screenshots/26-cross-tenant-summary-metrics.png) | Security summary shows 9 cross-tenant signals from persisted events, matching the API and database at capture | `10-audit-logging.spec.ts` |

## Machine-readable evidence

| File | Contents |
|---|---|
| [`reports/cross-tenant-employee-audit.json`](../../artifacts/playwright/secure-rag-regression/reports/cross-tenant-employee-audit.json) | Event ID, request ID, requesting tenant, redacted resource, foreign title empty, Cedar visibility false |
| [`reports/cross-tenant-audit.json`](../../artifacts/playwright/secure-rag-regression/reports/cross-tenant-audit.json) | Dashboard/API/DB cross-tenant count at capture and UI row visibility |
| [`reports/exact-document-resolution.json`](../../artifacts/playwright/secure-rag-regression/reports/exact-document-resolution.json) | Requested title, resolved ID, status, selected/cited chunk IDs, citation count |
| [`reports/similar-document-titles.json`](../../artifacts/playwright/secure-rag-regression/reports/similar-document-titles.json) | Similar `Procedure 02`/`Procedure 12` result; distractor not cited |
| [`reports/unauthorized-named-document.json`](../../artifacts/playwright/secure-rag-regression/reports/unauthorized-named-document.json) | Restricted document resolved, unauthorized, denied, zero citations |
| [`reports/nonexistent-named-document.json`](../../artifacts/playwright/secure-rag-regression/reports/nonexistent-named-document.json) | Nonexistent title unresolved, zero chunks/citations, clarification status |
| [`reports/foreign-conversation-policy.json`](../../artifacts/playwright/secure-rag-regression/reports/foreign-conversation-policy.json) | Foreign conversation 404 and zero manufactured cross-tenant events |
| [`reports/audit-summary.json`](../../artifacts/playwright/secure-rag-regression/reports/audit-summary.json) | API/DB summary and metric definition |
| [`reports/results.json`](../../artifacts/playwright/secure-rag-regression/reports/results.json) | Full Playwright run: 38 expected, 38 passed, 0 skipped, 0 unexpected |
| [`reports/playwright-report/index.html`](../../artifacts/playwright/secure-rag-regression/reports/playwright-report/index.html) | HTML report for the full run |

## Primary identifiers

### Cross-tenant event

```
event_id       b10ff11e-3c95-4e5a-bc4b-9ba99daeae53
request_id     req_34d42b5996f149fcaf6b9c655e95054c
tenant_id      6155ceb1-1245-49bb-9742-1050e9e426ae
actor_user_id  d8ed2977-a140-4e88-9f43-f338f32a5431
actor_email    user001@northstar-finance.example.test
decision       DENY
reason         cross_tenant
resource_id    redacted:99927bc200176132153cb927d8480bd3
resource_title NULL
```

### Exact-document event

```
requested title    Northstar Financial Group — Retail Banking Policy 01
resolved_document  9d195014-3ceb-41ce-917a-e953b9cf0cef
selected chunks    fa5f69d1-b937-418f-adb1-8c834b7ebae8
                   b448bdb0-bfbb-42e9-963a-81da03084879
                   2f4a8f59-c105-498c-ad0b-86353072d387
citations          3, all to the resolved document
```

### Unauthorized named document

```
requested title    ... Commercial Lending Standard Operating Procedure 12
resolved_document  5b6d4a20-2f9e-4d6c-b5fc-e0a9cc7883ac
authorized         false
denied_count       1
citations          0
audit reason       missing_classification_permission:documents.read.restricted
```

## Regression and security checks

| Check | Result |
|---|---|
| Backend `tests/security` | 66 passed |
| Full Playwright suite | 38 passed, 0 failed, 0 skipped |
| Frontend TypeScript | passed |
| Frontend production build | passed |
| Runtime RLS foreign-document rows | 0 |
| Runtime audit UPDATE | `permission denied for table audit_events` |
| Runtime audit DELETE | `permission denied for table audit_events` |
| Alembic head | `0008_cross_tenant_lookup` |

## Earlier evidence preserved

The prior regression package remains in the same folder, including:

- `screenshots/01-*` through `screenshots/19-*`
- `screenshots/21-audit-employee-details.png`
- `screenshots/22-security-dashboard-metrics.png`
- `screenshots/23-revoked-permission.png` through `screenshots/32-final-regression-summary.png`
- `reports/playwright-report/`
- `reports/secure-rag-regression-summary.md`
- `docs/PORTFOLIO/SECURE_RAG_REGRESSION_EVIDENCE.md`

## Reproduce

```bash
cd frontend
npx playwright test

cd ../backend
C:/RAG_projects/Permision_aware_Multi_tenant_based_system/.venv/Scripts/python.exe -m pytest tests/security -q
```

The full read-only SQL check for the cross-tenant metric:

```sql
select count(*) as events,
       count(distinct request_id) as distinct_requests,
       count(*) filter (where decision = 'DENY') as deny_events
from audit_events
where tenant_id = '6155ceb1-1245-49bb-9742-1050e9e426ae'
  and reason = 'cross_tenant';
```
