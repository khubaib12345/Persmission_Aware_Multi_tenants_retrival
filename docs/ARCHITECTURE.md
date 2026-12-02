# Architecture — SecureRAG Enterprise

This document describes the components that exist in the repository, their
responsibilities, and the boundaries between them. It reflects the source tree and the
running local deployment, not an aspirational design.

---

## 1. System context

```mermaid
flowchart LR
    Employee["Employee browser"]
    Admin["Tenant administrator"]
    Web["React console<br/>Vite + TypeScript"]
    API["FastAPI application<br/>/api/v1"]
    Auth["Authentication<br/>dev JWT or OIDC/JWKS"]
    Policy["Authorization policy service"]
    DB[("PostgreSQL 16<br/>+ pgvector")]
    Storage[("Document storage<br/>local or MinIO")]
    Emb["Embedding provider<br/>MiniLM 384 or hashing fallback"]
    LLM["LLM provider<br/>Ollama qwen2.5:3b"]
    Audit["Audit + evaluation<br/>tables and views"]

    Employee --> Web
    Admin --> Web
    Web -->|"Bearer token + X-Tenant-Id"| API
    API --> Auth
    API --> Policy
    Policy --> DB
    API --> DB
    API --> Storage
    API --> Emb
    API --> LLM
    API --> Audit
```

## 2. Component responsibilities

| Component | Location | Responsibility |
|---|---|---|
| React console | `frontend/src` | Sign-in, chat, knowledge base, people and roles, permissions, audit, evaluation, system health, developer lab |
| API application | `backend/app/main.py`, `backend/app/api/routes` | HTTP surface, request context, validation, streaming chat, admin operations |
| Request context and auth | `backend/app/api/deps.py`, `backend/app/core/security.py` | Token verification, membership resolution, tenant scoping, permission dependencies |
| Policy engine | `backend/app/services/policy.py` | Loads effective subject, evaluates document ACL/classification, builds the SQL predicate |
| Retrieval | `backend/app/services/retrieval.py` | Exact document resolution, vector search with authorization predicate, re-check, retrieval event |
| Chat pipeline | `backend/app/services/chat.py` | Conversation isolation, scope handling, context assembly, streaming, citation persistence, audit stages |
| Prompt management | `backend/app/services/prompts.py` | Versioned system/answer prompts, context formatting, immutable history and activation |
| Ingestion | `backend/app/services/ingestion.py`, `parsing.py`, `chunking.py` | Upload, validation, extraction, chunking, embedding, indexing, versions, jobs |
| Storage | `backend/app/services/storage.py` | Local filesystem or MinIO object storage |
| Embeddings | `backend/app/services/embeddings.py` | Sentence-Transformers MiniLM with a recorded deterministic fallback |
| LLM | `backend/app/services/llm.py` | Ollama, OpenAI-compatible, extractive development stub, or unconfigured |
| Audit | `backend/app/services/audit.py`, `backend/app/api/routes/audit.py` | Append-only events, actor/resource snapshots, tenant-scoped views, security summary |
| Evaluation | `backend/app/services/evaluation.py`, `backend/app/api/routes/evaluations.py` | Retrieval metrics, security suite runner, SILVER case generation, run storage |
| Database schema | `backend/app/models`, `backend/alembic/versions` | 32 public tables; 25 tenant tables under RLS; migrations 0001–0008 |
| Deployment | `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `deploy/` | PostgreSQL, API, web, optional Keycloak and MinIO profiles |

## 3. Deployment topology (local)

```mermaid
flowchart TB
    subgraph Host["Local host"]
        FE["Vite dev server<br/>127.0.0.1:5173"]
        BE["Uvicorn<br/>127.0.0.1:8000"]
        OL["Ollama<br/>127.0.0.1:11434"]
        PG["Docker: pgvector/pgvector:pg16<br/>127.0.0.1:55432"]
        FS["data/storage<br/>local objects"]
    end
    Browser["Chromium"] --> FE
    FE -->|"/api proxy"| BE
    BE --> PG
    BE --> OL
    BE --> FS
```

Optional compose profiles add Keycloak (`--profile oidc`) and MinIO (`--profile minio`).
They are configuration, not verified deployments in this repository's evidence.

## 4. Data model

```mermaid
erDiagram
    TENANTS ||--o{ TENANT_MEMBERSHIPS : has
    USERS ||--o{ TENANT_MEMBERSHIPS : joins
    TENANTS ||--o{ ROLES : defines
    ROLES ||--o{ ROLE_PERMISSIONS : grants
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : referenced
    TENANT_MEMBERSHIPS ||--o{ USER_ROLES : assigned
    ROLES ||--o{ USER_ROLES : included
    TENANTS ||--o{ GROUPS : defines
    GROUPS ||--o{ GROUP_MEMBERSHIPS : includes
    TENANT_MEMBERSHIPS ||--o{ GROUP_MEMBERSHIPS : member
    TENANTS ||--o{ DOCUMENTS : owns
    DOCUMENTS ||--|| DOCUMENT_ACCESS_POLICIES : governed_by
    DOCUMENTS ||--o{ DOCUMENT_VERSIONS : versions
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : chunked_into
    DOCUMENTS ||--o{ INGESTION_JOBS : processed_by
    TENANTS ||--o{ CONVERSATIONS : scopes
    CONVERSATIONS ||--o{ MESSAGES : contains
    MESSAGES ||--o{ MESSAGE_CITATIONS : cites
    DOCUMENT_CHUNKS ||--o{ MESSAGE_CITATIONS : referenced
    TENANTS ||--o{ AUDIT_EVENTS : records
    TENANTS ||--o{ RETRIEVAL_EVENTS : records
```

Key schema facts verified against the running database:

- **32** public base tables.
- **25** tables have row-level security enabled and policed.
- Documents carry `tenant_id`, `title`, `external_ref`, `department`, `classification`,
  `status`, `index_status`, `current_version`, `checksum_sha256`, `chunk_count`,
  `metadata_json`, `deleted_at`.
- Chunks carry `tenant_id`, `document_id`, `document_version`, `chunk_index`, `content`,
  `content_hash`, `token_count`, `section_title`, `department`, `classification`,
  `embedding` (`vector(384)`), `embedding_model`.
- ACL rows carry allow lists (roles, groups, departments, users), deny lists (users,
  roles), `requires_explicit_grant`, `effective_from`, `expires_at`, `policy_version`.

Composite foreign keys such as `(document_id, tenant_id)` prevent a chunk or ACL from
referencing a document in another tenant.

## 5. Request path

```mermaid
sequenceDiagram
    participant U as User
    participant W as React console
    participant A as FastAPI
    participant D as PostgreSQL / RLS
    participant P as Policy service
    participant L as Ollama

    U->>W: Ask a question
    W->>A: POST /chat/conversations/{id}/messages
    A->>D: Verify token subject + active membership
    A->>D: Apply tenant context (transaction-local)
    A->>P: Load roles, groups, permissions
    A->>D: Resolve named document (tenant-scoped)
    A->>D: Vector search with ACL/tenant predicate
    D-->>A: Authorized candidate chunks only
    A->>P: Re-evaluate every candidate document
    A->>A: Relevance threshold + context assembly
    A->>L: Question + numbered authorized context
    L-->>A: Streamed answer
    A->>D: Persist citations, audit stages
    A-->>W: SSE events (meta, tokens, done)
```

## 6. Authentication boundary

Two modes exist and are selected by `AUTH_MODE`:

- **`dev`** — the API issues short-lived HS256 tokens to seeded identities through
  `/api/v1/auth/dev-login`. This is the mode used by the local demonstration and the
  Playwright suite. It is refused in production by configuration validation.
- **`oidc`** — bearer tokens are verified against an OIDC issuer's JWKS with audience and
  issuer checks. A Keycloak realm import and compose profile exist. The verifier is
  implemented; a complete browser sign-in against a live Keycloak was **not** executed
  for this repository's evidence.

An email address is never sufficient to obtain tenant access. The tenant comes from an
active `tenant_memberships` row for the verified subject, and the `X-Tenant-Id` header is
checked against that membership.

## 7. Database privilege boundary

- `securerag` (schema owner) is used by Alembic, seeding, and evaluation setup.
- `securerag_app` is the runtime role: not a superuser, does not bypass RLS, and cannot
  `UPDATE` or `DELETE` audit rows (migration `0004_audit_append_only`).
- Tenant context is transaction-local: `set_config('app.tenant_id', ..., true)`.
- Migration `0008_cross_tenant_lookup` adds `app_document_tenant_id(uuid)`, a
  `SECURITY DEFINER` function that returns **only the owning tenant UUID** for a document
  ID, executable only by `securerag_app`, so a cross-tenant attempt can be audited without
  granting table visibility.

## 8. Technology stack

| Layer | Technology | Verified use |
|---|---|---|
| API | Python 3.12, FastAPI 0.165, Uvicorn 0.38 | 78 paths / 96 operations in the local OpenAPI document |
| Validation | Pydantic 2.14, pydantic-settings | Settings and request/response schemas |
| Data | SQLAlchemy 2.1, Alembic 1.17, psycopg 3.3 | ORM, migrations 0001–0008 |
| Database | PostgreSQL 16.16, pgvector 0.8.7 | Vector search, RLS, JSONB metadata |
| Embeddings | sentence-transformers 5.2 (`all-MiniLM-L6-v2`, 384d) | 600 indexed chunks in the local dataset |
| LLM | Ollama `qwen2.5:3b` | Live streamed answers in the evidence run |
| Frontend | React 18, TypeScript 5.7, Vite 6, Tailwind CSS 4 | Nine routes, typecheck and production build |
| UI data | TanStack Query 5, React Router 6, Recharts, Framer Motion, three.js | Live data loading and the pipeline visual |
| Testing | pytest 9, Playwright 1.65 (Chromium) | Security suite and end-to-end regression |
| Packaging | Docker, Docker Compose | Configuration present; full stack not executed for evidence |
| Optional | Keycloak 26, MinIO, Langfuse 3 adapter | Configured or wired, not verified end to end |

## 9. Architectural boundaries and non-goals

- The repository is a **single-node development/demonstration deployment**. It is not a
  high-availability or multi-region design.
- Retrieval is dense-vector search plus an authorization predicate. There is no separate
  cross-encoder reranker or hybrid BM25 blend in the active path.
- Evaluation metrics are retrieval-oriented and computed against SILVER machine-generated
  labels; they are not a human-reviewed golden benchmark.
- The LLM is local and small by design so the demonstration runs offline; answer quality
  reflects that model.
- Cloud infrastructure, a managed secrets service, and an external SIEM are out of scope.
