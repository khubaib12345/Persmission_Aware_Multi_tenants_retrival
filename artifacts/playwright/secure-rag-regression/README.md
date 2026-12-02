# SecureRAG Enterprise — Playwright Regression Evidence

This bundle contains genuine Chromium evidence captured by Playwright against the running local application on 2026-12-02. It uses the real seeded PostgreSQL dataset, real RLS, the real policy engine, real MiniLM embeddings and a real local `qwen2.5:3b` Ollama model.

## Headline result

- **32 tests:** 31 passed, 1 failed, 0 skipped (135.1 s)
- **Security acceptance: BLOCKED** — cross-tenant access is blocked, but no `cross_tenant` audit event is persisted.
- **No critical disclosure observed:** foreign documents remained concealed and unauthorized text never entered LLM context.

## Contents

```
screenshots/                 31 real browser screenshots (01–19, 21–32; 20 BLOCKED)
reports/playwright-report/   Playwright HTML report
reports/results.json         Machine-readable run results
reports/test-cases.csv       32-row test catalog with status and evidence
reports/regression-summary.md / .json
reports/tenant-security-matrix.csv
reports/identity-matrix.csv
reports/service-status.md
reports/production-readiness-report.md
reports/performance.json     Actual measured latencies
reports/rls-verification.json
reports/audit-summary.json
reports/cross-tenant-audit.json
traces/                      Failure traces (local only; may contain request data)
run-metadata.json
```

## Rerun

```bash
# services (already configured in this workspace)
docker start securerag-db-1
cd backend && ../.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
cd frontend && npm run dev
ollama serve

# suite
cd frontend
npx playwright test
npx playwright show-report ../artifacts/playwright/secure-rag-regression/reports/playwright-report
```

Run one spec:

```bash
cd frontend && npx playwright test e2e/tests/03-tenant-isolation.spec.ts
```

## Findings

1. **HIGH — cross-tenant audit gap:** foreign document → 404, forged tenant header → 403, but 0 `cross_tenant` audit rows / dashboard signals.
2. **MEDIUM — named-document targeting:** exact titles returned `named_document_resolved=false` and substituted other authorized documents.
3. **LOW — transient abstention rendering:** one early run showed “no answer was generated”; final runs rendered the correct abstention.

## Safety

All screenshots use synthetic organizations and identities. No tokens, passwords, cookies, `.env` values or document bodies are included. Failure traces are retained locally but excluded from the public gallery because Playwright traces can contain request data.
