# SecureRAG Enterprise — Implementation Plan and Record

This file is the running execution record. It is updated after each phase with what was
actually built, what was verified, and what remains blocked.

## Environment as found

- Windows 11, Git Bash; Python **3.14.2** available (the brief asked for 3.12-compatible —
  3.12 syntax is used and the Docker images pin 3.12).
- Node 22, npm; Docker Desktop installed (container `securerag-pg-dev`).
- PostgreSQL 16 + pgvector reachable on `127.0.0.1:55432`; no pre-existing project code.
- Ollama running with `qwen2.5:3b` and `bge-m3` locally; no paid API key required.
- Supplied archive `enterprise_secure_rag_dataset_v2.zip` present; original preserved.

## Phase status

| Phase | Scope | Status | Evidence |
|---|---|---|---|
| 0 | Reconnaissance, dataset inspection, stack decisions | COMPLETED | `docs/architecture/INITIAL_ASSESSMENT.md`, `data/reports/dataset_validation.json` |
| 1 | Architecture, schema, migrations, RLS | COMPLETED | 2 Alembic revisions, 28 tables, `DATABASE_SCHEMA.md` |
| 2 | Auth, tenants, RBAC, revocation | COMPLETED (dev auth verified; OIDC blocked) | 45 tests, `docs/backend/AUTHENTICATION.md` |
| 3 | Ingestion, chunking, embeddings, storage | COMPLETED | 200 docs / 600 chunks embedded with MiniLM |
| 4 | Permission-aware retrieval | COMPLETED | SQL ACL predicate + re-check; retrieval tests |
| 5 | Streaming RAG chat, citations, history | COMPLETED | Live streamed Ollama answer persisted with citations |
| 6 | Audit, observability, metrics | COMPLETED (Langfuse unconfigured) | audit API, security summary, process metrics |
| 7 | Evaluation and release gates | COMPLETED | `evaluation_report.json`, security gate PASSED |
| 8 | Frontend (8 pages, design system, 3D) | COMPLETED (typecheck/build); E2E not run | `frontend/`, preview at 5173 |
| 9 | API implementation and docs | COMPLETED | 71 operations, OpenAPI-generated reference |
| 10 | Test automation and security verification | PARTIALLY COMPLETED | 45 backend tests + 1,300-case suite; no Playwright/browser tests |
| 11 | Containerisation and deployment | PARTIALLY COMPLETED | Compose validates; images and stack not run here |
| 12 | Documentation and handover | COMPLETED | `docs/` tree, handover report |
| 13 | Tickets | COMPLETED | `docs/tickets/` (Markdown + CSV + JSON) |

## Key decisions and why

1. **Modular monolith** (routers → services → models) rather than microservices: the security
   boundary is the database and policy service, not network hops.
2. **PostgreSQL RLS as a second layer**, driven by transaction-local context; restricted
   runtime role; SECURITY DEFINER helpers to avoid policy recursion.
3. **Custom RAG pipeline** instead of LangChain: every retrieval step must be auditable and
   the authorization predicate must be visible in SQL.
4. **MiniLM local embeddings** (384-d) with a deterministic hashing fallback only when the
   model is unavailable; the active model is stored per chunk and filtered at retrieval.
5. **LLM adapters** (`ollama`, `openai_compatible`, `extractive`, `none`). `extractive` is a
   labelled deterministic development stub, never presented as an LLM.
6. **Honest evaluation labels**: supplied security decisions are starter labels; generated
   questions are SILVER. Unrepresentable security labels are counted separately, never as
   passes.

## Changes during execution that required a fix

- Seeded identities use the reserved `.example.test` domain, which `EmailStr` rejects.
  Replaced with an explicit `InternalEmail` validator (shape and length only).
- Retrieval SQL predicate did not exclude suspended subjects; added `subject_active`.
  The 1,300-case suite had flagged 162 such rows.
- 108 supplied DENY labels describe revocation/tampering that the dataset does not encode;
  the runner now reports them as `UNREPRESENTABLE` instead of passes or failures.
- `.env.example` began with an invalid `[TEMPLATE]` marker, which would break dotenv parsing;
  removed.

## Verification commands and latest results

```text
pytest -q                                  45 passed
npm run typecheck                          clean
npm run build                              built in 5.88s
run_evaluations                            security PASSED; retrieval PASSED
curl /api/v1/health                        200
streamed chat (ollama/qwen2.5:3b)          200, answer + 2 citations persisted
forged X-Tenant-Id -> /overview            403 tenant_mismatch
docker compose config --quiet              OK
```

## Remaining work / blockers

- OIDC login against Keycloak is implemented but not exercised end-to-end (no realm session
  in this environment). Marked BLOCKED, not passed.
- Playwright E2E and frontend component tests are not written. UI verified by build,
  typecheck, HTTP 200 and live API/SSE calls, not by browser automation.
- Langfuse, MinIO and Redis are not configured; code paths exist for Langfuse and MinIO.
- Docker images/compose were not executed in this environment (config validated only).
- Ragas is not installed; only deterministic retrieval metrics are reported, and
  faithfulness/answer-relevance are not claimed.
