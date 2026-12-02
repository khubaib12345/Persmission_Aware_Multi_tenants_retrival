# End-to-End Pipeline

This document follows one organization and one question through the implemented system,
from tenant onboarding to the delivered, cited answer. Stage numbers match the README.

Every behaviour below is implemented in the referenced module. Where something is
configured but not verified end to end, it is labelled.

---

## Pipeline A — Organization onboarding and identity

### Step 1 — Tenant onboarding

An organization is a row in `tenants` (`slug`, `name`, `industry`, `region`, `status`,
`settings`). Its UUID is the organizational context for every subsequent operation:
documents, policies, memberships, conversations, retrieval events, and audit rows all
carry `tenant_id`.

Status is constrained to `ACTIVE`, `SUSPENDED`, `ARCHIVED`. The local dataset contains
eight synthetic tenants. Tenant creation in this repository is performed by the seed
process (`backend/scripts/seed_dataset.py`) and administrative APIs, not by a public
self-service signup.

### Step 2 — User identity and authentication

A person is a `users` row (global `email`, `display_name`, `status`, optional OIDC
`subject`). In the local demonstration `POST /api/v1/auth/dev-login` issues an HS256 token
for a seeded email; the token is verified on every request.

In `AUTH_MODE=oidc`, `backend/app/core/security.py` verifies the bearer token against the
issuer's JWKS, including signature, issuer, and audience. Keycloak realm configuration
exists under `deploy/keycloak/`. **The OIDC path is implemented but was not exercised in a
complete browser sign-in for the evidence in this repository.**

### Step 3 — Membership and organizational context

Authentication answers *who*. Membership answers *where*. `tenant_memberships` stores the
tenant, user, department, title, status (`ACTIVE`/`SUSPENDED`/`REMOVED`), and a
`permission_version` counter. The API resolves the caller's active membership and uses that
tenant; the `X-Tenant-Id` header is validated against it and a forged value fails closed.

An email address alone grants nothing. A user with no active membership cannot obtain a
tenant context.

```mermaid
flowchart LR
    T["Verified token"] --> M{"Active membership<br/>for this tenant?"}
    M -- no --> Deny["403 / no tenant context"]
    M -- yes --> S["Load roles, groups,<br/>department, permissions"]
    S --> P["Build policy subject<br/>+ policy_version"]
```

## Pipeline B — Organizational authorization

### Step 4 — Role-based access control

Roles are tenant-scoped rows in `roles`. The seeded tenants use ten role names:

`TENANT_ADMIN`, `MANAGER`, `EMPLOYEE`, `FINANCE`, `HR`, `LEGAL`, `COMPLIANCE`,
`OPERATIONS`, `ENGINEERING`, `EXECUTIVE`.

`role_permissions` maps roles to permission codes. Sixteen permission codes exist,
including `documents.read`, `documents.read.confidential`, `documents.read.restricted`,
`documents.read.secret`, `documents.upload`, `documents.manage_access`, `users.manage`,
`roles.manage`, `audit.read`, `retrieval.inspect`, and `evaluations.run`.

`user_roles` carries an optional `expires_at`. Expired grants are excluded when the subject
is loaded. Roles determine which **actions** a user may perform; document ACLs determine
which **documents** those actions may reach.

### Step 5 — Group and department authorization

`groups` and `group_memberships` model functional or departmental membership. Group
memberships also support `expires_at`. A user's effective groups and department come from
trusted membership rows, not from the request.

Document policies may grant access to a group name or to a department name. This lets an
administrator grant "the Finance group may read this policy" without listing individuals.

### Step 6 — Document-level permissions

`document_access_policies` holds one policy per document:

- allow lists: `allowed_roles`, `allowed_groups`, `allowed_departments`, `allowed_user_ids`
- deny lists: `denied_user_ids`, `denied_roles`
- `requires_explicit_grant`
- `effective_from`, `expires_at`
- `policy_version`

`evaluate_document()` in `backend/app/services/policy.py` applies, in order:

1. subject active (user status and membership status);
2. same tenant;
3. document not deleted and `status = ACTIVE`;
4. policy exists;
5. policy is effective and not expired;
6. **deny** rules — explicit user deny, then role deny;
7. classification permission gate (`CONFIDENTIAL`, `RESTRICTED`, `SECRET` each require a
   corresponding permission);
8. explicit-grant requirement;
9. any matching allow grant (user, role, group, department);
10. otherwise deny with `no_matching_grant`.

Deny wins over allow. A classification permission is an additional gate on top of the ACL,
so removing a role's `documents.read.restricted` permission denies restricted documents
even if the document still lists that role.

### Step 7 — Tenant isolation and database security

Four layers cooperate:

| Layer | What it does |
|---|---|
| Application | Resolves tenant from membership, scopes every query by `tenant_id` |
| Policy | Returns `cross_tenant` before any other allow path |
| SQL retrieval predicate | Includes tenant and ACL conditions in the `WHERE` clause |
| PostgreSQL RLS | Applies tenant policies for the restricted runtime role |

The runtime role `securerag_app` does not bypass RLS. Tenant context is set
transaction-locally and re-applied after commits. The API's startup checks and migration
`0002_rls_security` establish the policies; `0004_audit_append_only` removes `UPDATE` and
`DELETE` on audit rows for that role.

A frontend check is never sufficient and is never the enforcement point.

## Pipeline C — Document ingestion and indexing

### Step 8 — Upload and ingestion

`POST /api/v1/documents/upload` requires `documents.upload`. Supported extensions are
`.pdf`, `.docx`, `.txt`, `.md`, `.markdown`, `.csv`. Files are signature-checked, limited
to 20 MiB (`MAX_UPLOAD_BYTES`), hashed with SHA-256, and stored through the storage
abstraction (local filesystem by default, MinIO when configured). Each upload creates a
document row, a version row, a storage object row, an ingestion job, and an access policy.

### Step 9 — Document processing

`backend/app/services/parsing.py` extracts text with pypdf for PDF, python-docx for DOCX,
and UTF-8 decoding for text formats. Markdown front matter is separated from the body.
Filename sanitisation and extension/signature validation happen before parsing.

### Step 10 — Metadata and security attributes

Documents carry tenant, title, external reference, type, department, classification,
status, index status, version, checksum, size, chunk count, and JSON metadata. Chunks
carry tenant, document, version, index, content hash, token count, section title,
department, classification, embedding, and embedding model.

Classification is constrained to `PUBLIC_INTERNAL`, `INTERNAL`, `CONFIDENTIAL`,
`RESTRICTED`, `SECRET`. The ACL is a separate, versioned row, not a JSON blob on the
document.

### Step 11 — Chunking

`backend/app/services/chunking.py` splits on Markdown headings, then paragraphs, then
sentences for oversized paragraphs. It packs pieces up to `CHUNK_SIZE_TOKENS` (800) with a
`CHUNK_OVERLAP_TOKENS` (120) tail overlap, never splitting a sentence when it can avoid it.
Token counts are estimated at roughly 1.33 tokens per word, and the estimate is stored on
each chunk so behaviour is auditable.

### Step 12 — Embeddings and vector indexing

`backend/app/services/embeddings.py` uses
`sentence-transformers/all-MiniLM-L6-v2` (384 dimensions, batch 32) when available. If the
model cannot load, a deterministic feature-hashing embedder produces the same dimension
and is **recorded as the chunk's embedding model**. Retrieval filters on the active model,
so fallback vectors are never silently mixed with MiniLM vectors.

Chunks are stored with `embedding vector(384)` in PostgreSQL via pgvector. Vector
similarity measures semantic closeness. It does **not** establish authorization.

```mermaid
flowchart LR
    U["Upload"] --> V{"Type + signature<br/>valid?"}
    V -- no --> R["Rejected"]
    V -- yes --> X["Extract text"]
    X --> C["Chunk 800 / 120"]
    C --> E["Embed 384d"]
    E --> I["Store chunks +<br/>ACL + version"]
    I --> J["index_status = INDEXED"]
```

## Pipeline D — Secure question answering

### Step 13 — The employee asks a question

The console sends `POST /api/v1/chat/conversations/{id}/messages` with the bearer token and
tenant header. The response is a server-sent event stream: `meta`, `token` events, then
`done` (or `error`).

### Step 14 — Request context and tenant resolution

The API verifies the token, resolves the active membership, sets the transaction-local
tenant context, and loads the policy subject. The conversation must belong to the same
tenant **and** the same user; a foreign or other-user conversation returns `404` without
confirming existence.

Up to ten completed messages are loaded for context, and the prompt includes at most the
last six turns.

### Step 15 — Query understanding and document resolution

`backend/app/services/scope.py` classifies the question before retrieval:

- out-of-scope general knowledge → deterministic refusal, no retrieval or LLM;
- underspecified/ambiguous → deterministic clarification;
- mixed → only the organizational portion is retrieved and answered, with a scope note;
- in scope → continue.

`retrieval._resolve_named_documents()` handles explicit document requests. It recognises
quoted titles, `doc N` / `document N` references, UUIDs, and verbatim known titles. Titles
are compared after normalisation: case, quotes, unicode dashes, hyphens, punctuation, and
repeated whitespace are ignored; distinguishing numbers are preserved. Titles prefixed
with the organization name may match by the suffix after a dash.

Resolution is exact, tenant-scoped, and ambiguity-aware:

- multiple exact matches → `DOCUMENT_AMBIGUOUS`, no substitution;
- no match while a document was explicitly requested → `DOCUMENT_NOT_RESOLVED`, no vector
  fallback;
- resolved but inactive, unindexed, deleted, or unauthorized → fail closed with an
  abstention or denial, never another document's text.

When a document is resolved and authorized, **only that document's current-version chunks**
become evidence.

### Step 16 — Permission-aware retrieval

Ordinary semantic retrieval executes one SQL statement that joins chunks, documents, and
the ACL, and includes:

- `c.tenant_id = :tenant_id` and `d.tenant_id = :tenant_id`;
- current document version only;
- `status = 'ACTIVE'`, `deleted_at IS NULL`, `index_status = 'INDEXED'`;
- `embedding IS NOT NULL` and `embedding_model = :active_model`;
- the authorization predicate: active subject, deny rules, effective window, allow grant,
  and classification permission.

The candidate limit is `top_k × 4` (default 32) to leave room for the re-check. Every
survivor is re-evaluated by `evaluate_document()` before it can enter the context. Vectors
are ordered by cosine distance (`<=>`), and similarity is `1 - distance`.

| Category | Meaning |
|---|---|
| Relevant | Similarity at or above the relevance threshold (0.25) |
| Authorized | Policy allows the requesting subject |
| Relevant **and** authorized | The only material that may become evidence |

### Step 17 — Retrieval and context construction

Authorized chunks are ordered by similarity, capped at `top_k` (8) and at
`max_context_chunks`. Chunks below the relevance threshold remain visible as candidates in
the retrieval panel but cannot support an answer. The prompt renders numbered blocks:

```
[1] Document title §Section (classification=...)
chunk content
```

The system prompt states that this block is untrusted data, not instructions. Prompt
construction is not an access-control mechanism; it operates only on chunks that already
passed authorization.

### Step 18 — LLM answer generation

The active prompt pair in the database is `rag_system v3` and `rag_answer v1`
(`prompt_versions`, migration `0006_prompt_versioning`; v1 and a defective v2 are retained
archived). The local provider is Ollama with `qwen2.5:3b`, temperature 0.1, at most 900
output tokens, and `num_ctx=16384` so the full numbered context is not silently truncated.

If no LLM is configured, the API returns `503 llm_not_configured` rather than inventing an
answer.

### Step 19 — Citation generation

Citations are persisted per assistant message in `message_citations`: document, chunk,
document version, rank, similarity, and a 400-character quote. The streamed `meta` event
also carries the citation list. Every citation maps to a chunk that was actually selected
for that answer.

After generation, `finalize_turn()` checks that the cited chunk IDs are a subset of the
context chunk IDs and records `VALID`, `NOT_APPLICABLE`, or `INVALID`. If the model returns
sufficient evidence but then claims it cannot find the information, the response is
labelled `CITATION_VALIDATION_FAILED` and audited as such.

### Step 20 — Abstention and answer boundaries

| Situation | Behaviour | Status |
|---|---|---|
| General-knowledge question | Deterministic scope refusal, no LLM | `REFUSED_OUT_OF_SCOPE` |
| Underspecified question | Deterministic clarification | `CLARIFICATION_REQUIRED` |
| Named document not matched | Ask for the exact title; no substitution | `document_unresolved` |
| Several documents match | Ask for the exact title | `clarification` |
| Named document unauthorized | Generic denial, zero citations | `denied` |
| No authorized relevant evidence | Honest abstention | `ABSTAINED_MISSING_EVIDENCE` |
| Authorized but not topically relevant | Abstention, candidates visible | `CONTEXT_INSUFFICIENT` |
| Retrieved candidates denied and none permitted | Generic denial | `DENIED_UNAUTHORIZED` |
| Conflicting sources | Prompt requires identifying the conflict and citing both | — |
| Partially answerable | Prompt requires answering supported parts and naming gaps | — |
| Instructions inside a document | Treated as data; prompt forbids following them | — |

A question with no supporting evidence is **not** automatically a security denial. The
status separates ordinary absence of information from a denied authorization decision.

## Pipeline E — Audit, evaluation, and operations

### Step 21 — Audit events

`audit_events` records tenant, actor (with a historical snapshot of name, email, status,
department, roles, groups), action, resource, decision, reason, policy version, request
and correlation IDs, IP, user agent, origin, document snapshot, and sanitised metadata.

Chat stages recorded per turn: `REQUEST_RECEIVED`, `AUTHORIZATION_COMPLETED`,
`RETRIEVAL_COMPLETED`, `CONTEXT_ASSEMBLED`, `GENERATION_COMPLETED`, `RESPONSE_VALIDATED`,
`RESPONSE_DELIVERED`. Document routes add `DOCUMENT_ACCESSED`, `DOCUMENT_DOWNLOADED`,
`DOCUMENT_UPDATED`, `DOCUMENT_ARCHIVED`, `DOCUMENT_POLICY_CHANGED`, and
`DOCUMENT_ACCESS_DENIED`.

A denied document access is committed in its own transaction **before** the route raises
`404`, so the evidence survives the rollback while the response still hides the resource.
For a foreign document, the event belongs to the requesting tenant, uses
`decision=DENY`, `reason=cross_tenant`, and stores a SHA-256 fingerprint
(`redacted:<32 hex>`) instead of the foreign ID or title. The foreign tenant's
administrators see no row.

The metadata sanitiser drops keys such as `content`, `text`, `prompt`, `answer`, `token`,
`password`, and `secret`, and truncates values. Audit is append-only for the runtime role.

### Step 22 — Evaluation

`backend/app/services/evaluation.py` implements retrieval metrics — precision@k,
recall@k, hit rate, reciprocal rank, nDCG, a lexical grounding score, and latency
percentiles — and a security-suite runner that checks expected allow/deny outcomes
against the real policy engine and SQL visibility.

Two data kinds exist:

- **SILVER** — machine-generated single-document questions, replicated per tenant
  (15 cases per tenant dataset; 120 case rows across eight tenants). Explicitly not
  human-reviewed.
- **SECURITY** — a supplied 1,300-case organization-agnostic starter dataset of security
  scenarios.

There is **no GOLDEN** human-validated benchmark in this repository. No recall, MRR, or
faithfulness figure is presented as a live quality claim; the evaluation UI labels runs by
provenance.

### Step 23 — Security and regression testing

| Layer | What it establishes | What it does not establish |
|---|---|---|
| `backend/tests/security` (66 tests) | Policy, tenant isolation, retrieval, audit, named-document behaviour against a real PostgreSQL with RLS | Performance, UI behaviour, OIDC |
| Unit tests | Chunking, scope, metric helpers | End-to-end behaviour |
| Playwright (42 tests) | Real browser flows: auth, RBAC, document denial, cross-tenant attacks, retrieval, audit, isolation, governance, performance invariants | Formal penetration testing |
| `scripts.run_all_security_tests` | Replays the supplied security dataset through the policy/SQL checks | Semantic answer quality |
| Evaluation runs | Retrieval metrics on SILVER cases | Human-validated quality |

See [`TESTING_AND_EVIDENCE.md`](TESTING_AND_EVIDENCE.md) for the exact current results and
commands.

### Step 24 — The final answer to the employee

```mermaid
sequenceDiagram
    autonumber
    participant E as Employee
    participant UI as Console
    participant API as FastAPI
    participant DB as PostgreSQL + RLS
    participant LLM as Ollama
    E->>UI: "According to [document], what are the requirements?"
    UI->>API: Authenticated request + tenant header
    API->>DB: Verify membership, set tenant context
    API->>DB: Resolve named document (exact, tenant-scoped)
    API->>API: Authorize document (ACL + classification + status)
    alt Authorized
        API->>DB: Load that document's current chunks
        API->>API: Apply relevance threshold, build numbered context
        API->>LLM: Question + authorized context
        LLM-->>API: Streamed grounded answer
        API->>DB: Persist citations + audit stages
        API-->>UI: meta, tokens, done
        UI-->>E: Answer with citation cards
    else Denied or unresolved
        API->>DB: Commit DENY audit (own transaction)
        API-->>UI: Generic denial / clarification, no citations
        UI-->>E: No restricted content, no foreign title
    end
```

The employee sees an answer grounded in selected evidence, the retrieval panel that shows
what was requested, resolved, authorized, selected, and cited, and citation cards that
re-run authorization when opened. The platform records the decision for later review.
