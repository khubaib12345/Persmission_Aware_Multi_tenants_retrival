# SecureRAG Enterprise

**A permission-aware, multi-tenant enterprise RAG platform designed to provide grounded AI
answers from organizational knowledge while enforcing tenant isolation, role-based
permissions, document-level authorization, and auditable access decisions.**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16 + pgvector](https://img.shields.io/badge/PostgreSQL%2016-pgvector-4169E1?logo=postgresql&logoColor=white)](https://github.com/pgvector/pgvector)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Playwright](https://img.shields.io/badge/Playwright-1.65-2EAD33?logo=playwright&logoColor=white)](https://playwright.dev/)
[![Tests](https://img.shields.io/badge/security%20tests-66%20passed-brightgreen)](#testing-and-verification)
[![E2E](https://img.shields.io/badge/Playwright-42%20passed-brightgreen)](#testing-and-verification)

> **Core invariant:** identity and tenant context come from trusted server state;
> authorization is decided before retrieval, enforced again inside the vector query and in
> PostgreSQL row-level security, and re-checked before context assembly. **The LLM never
> decides access, and the frontend never supplies roles, permissions or tenant identity.**

---

## Table of contents

1. [Why this system exists](#why-this-system-exists)
2. [Illustrative scenario: a national public-sector agency](#illustrative-scenario-a-national-public-sector-agency)
3. [Project evolution: from department-aware assistant to multi-tenant SaaS](#project-evolution-from-department-aware-assistant-to-multi-tenant-saas)
4. [What the system actually does](#what-the-system-actually-does)
5. [The complete end-to-end pipeline](#the-complete-end-to-end-pipeline)
6. [Architecture overview](#architecture-overview)
7. [Security architecture: why this is more than a normal RAG chatbot](#security-architecture-why-this-is-more-than-a-normal-rag-chatbot)
8. [Security evidence — verified application screenshots](#security-evidence--verified-application-screenshots)
9. [Test data, privacy, and evaluation disclosure](#test-data-privacy-and-evaluation-disclosure)
10. [Technology stack](#technology-stack)
11. [Testing and verification](#testing-and-verification)
12. [Repository structure](#repository-structure)
13. [Local setup and execution](#local-setup-and-execution)
14. [Current limitations and production readiness](#current-limitations-and-production-readiness)
15. [Future development](#future-development)
16. [Closing summary](#closing-summary)

---

## Why this system exists

Organizations do not lack documents. They lack a reliable way to find the *right* document
without exposing the *wrong* one.

A conventional RAG system embeds every chunk, retrieves the nearest neighbours for a
question, and passes them to a language model. That answers a similarity question. It does
not answer three more important ones:

- **May this employee read this document?** Similarity is not permission. A finance
  question can be semantically close to an HR grievance file.
- **Does this document belong to this organization?** In a shared SaaS deployment, a
  vector index without a tenant predicate can retrieve another customer's text.
- **Can we prove what happened?** Without an audit trail, a blocked attempt and a
  successful exfiltration look the same after the fact.

SecureRAG treats those as first-class pipeline problems. Identity, membership, role,
group, department, document ACL, classification, and tenant are resolved from PostgreSQL
before evidence is selected. Unauthorized chunks are excluded **inside the retrieval SQL**,
so they are never scored, cached, or placed in a prompt. Every allow and deny decision is
recorded. The model writes the answer; the platform decides what the model may see.

This repository is a working implementation with measured evidence, not a slide deck. It
also states plainly what is not yet verified.

---

## Illustrative scenario: a national public-sector agency

> **Hypothetical architectural scenario.** The National Disaster Management Authority
> (NDMA) of Pakistan is used only as a real-world reference for the *type* of complex
> public-sector environment being illustrated. This project is **not** an NDMA product and
> is not affiliated with, commissioned by, purchased by, deployed for, or endorsed by
> NDMA. NDMA did not supply data. No real agency document, logo, employee identity, or
> confidential record appears in this repository. All demonstration data is synthetic.

Consider an agency with headquarters departments and regional coordination offices:

| Department | Typical knowledge |
|---|---|
| Operations and Emergency Response | Response SOPs, playbooks, incident reports |
| Finance and Procurement | Budgets, procurement thresholds, vendor records |
| Human Resources | People policies, grievance procedures, staffing plans |
| Legal and Compliance | Legal opinions, obligations, investigation files |
| Administration | Facilities, travel, assets |
| Planning and Research | Assessments, research notes, situation reports |
| Regional Coordination Offices | Local plans and field reports |

An operations officer should find the current flood-response SOP in seconds. A procurement
officer should find approval thresholds. Neither should receive an HR grievance file, a
restricted legal memo, or another organization's field report because the wording happened
to be close.

The same platform could serve several independent organizations — the agency, a logistics
company, a financial-services firm. Those are separate **tenants**: their people,
documents, conversations, audit views, and administrators must not mix.

### The problems this architecture addresses

| # | Problem | Implemented response |
|---|---|---|
| 1 | Knowledge is fragmented across departments and drives | One permission-aware index, tenant-scoped, with metadata and citations |
| 2 | Finding information is slow | Natural-language chat over ingested policy text |
| 3 | A general chatbot ignores departmental boundaries | RBAC + groups + department grants + document ACLs |
| 4 | Cross-department exposure | Deny precedence, classification permissions, ACL evaluation before retrieval |
| 5 | Cross-organization leakage | Tenant-scoped memberships, SQL tenant predicate, RLS, restricted DB role |
| 6 | No accountability | Append-only audit of allow/deny decisions with actor and request IDs |
| 7 | Unreliable AI answers | Evidence-only prompt, relevance threshold, citation validation, honest abstention |
| 8 | Prompt injection in documents | Context treated as untrusted data; no model-controlled authorization |

Each control is described with its actual behaviour in
[`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md). Mentioning a problem here does not
imply it is solved in every form; the limitations section is explicit.

---

## Project evolution: from department-aware assistant to multi-tenant SaaS

```mermaid
flowchart LR
    A["Stage 1<br/>One organization,<br/>many departments"] --> B["Stage 2<br/>Multi-tenant SaaS"]
    B --> C["Stage 3<br/>Security-first enterprise RAG"]
    A -.-> A1["Identity, membership,<br/>roles, groups, ACLs,<br/>filtered retrieval"]
    B -.-> B1["tenant_id everywhere,<br/>RLS, restricted DB role,<br/>tenant-scoped audit"]
    C -.-> C1["SQL authorization predicate,<br/>fail-closed resolution,<br/>citation validation, denials audited"]
```

**Stage 1 — Organizational knowledge assistant.** One organization wants employees to ask
questions across departmental documents. The requirement is not "search", it is "search
without crossing a boundary". This forces identity, membership, roles, groups, document
permissions, secure ingestion, authorization-aware retrieval, evidence-based answers, and
history.

**Stage 2 — Multi-tenant SaaS.** A single-organization design assumes one directory and one
set of administrators. A SaaS platform needs independent tenant identity, memberships,
documents, conversations, audit visibility, and administrative authority. Tenant isolation
must be enforced in the backend and the database — hiding a menu item is not isolation.

**Stage 3 — Security-first enterprise RAG.** Vector search alone cannot decide access. The
design principle becomes: *authenticate the user, establish the tenant context, authorize
the requested information, and only then allow authorized evidence to reach the LLM.* The
LLM is a reasoning and writing component, not an authorization system.

---

## What the system actually does

- **Tenant-aware sign-in.** A verified identity is mapped to an active membership; the
  tenant comes from that membership, and a forged `X-Tenant-Id` fails closed.
- **Administration.** Nine console routes cover overview, chat, knowledge base, people and
  roles, permissions, audit and security, evaluation, system health, and a developer lab.
- **Document lifecycle.** Upload PDF/DOCX/TXT/Markdown/CSV, validate type and signature,
  store with checksum and version, extract, chunk, embed, index, and expose ingestion jobs.
- **Document-level policy.** Allow roles, groups, departments, or named users; explicitly
  deny users or roles; require explicit grants; set effective and expiry windows.
- **Permission-aware retrieval.** Tenant, status, version, embedding model, classification,
  and ACL conditions are part of the vector query. Survivors are re-checked.
- **Exact named-document questions.** A quoted title, `document 12`, or UUID resolves
  exactly within the tenant. Ambiguity asks for clarification; an unresolved, inactive, or
  unauthorized document never falls back to a different one.
- **Streaming answers with citations.** The local Ollama model answers from numbered
  authorized chunks; citations map to real chunk IDs and are validated as a subset of the
  selected context.
- **Honest boundaries.** Out-of-scope questions are refused deterministically; missing
  evidence produces an abstention; an authorization denial is labelled as a denial, not as
  "no information".
- **Audit and security review.** Allow/deny decisions, document operations, retrieval
  stages, generation, validation, and delivery are recorded and tenant-scoped.
- **Evidence tooling.** Backend security tests, a 42-test Playwright suite, evaluation
  plumbing, and captured screenshots included in this repository.

---

## The complete end-to-end pipeline

```mermaid
flowchart TB
    subgraph A["A · Onboarding and identity"]
        A1["1 Tenant registered"] --> A2["2 User authenticated"]
        A2 --> A3["3 Active membership<br/>resolved"]
    end
    subgraph B["B · Authorization"]
        B1["4 Roles"] --> B2["5 Groups and department"]
        B2 --> B3["6 Document ACL +<br/>classification"]
        B3 --> B4["7 Tenant + RLS"]
    end
    subgraph C["C · Ingestion"]
        C1["8 Upload"] --> C2["9 Extract"]
        C2 --> C3["10 Metadata +<br/>security attributes"]
        C3 --> C4["11 Chunk"]
        C4 --> C5["12 Embed + index"]
    end
    subgraph D["D · Secure answering"]
        D1["13 Question"] --> D2["14 Tenant context"]
        D2 --> D3["15 Scope + named<br/>document resolution"]
        D3 --> D4["16 Permission-aware<br/>retrieval"]
        D4 --> D5["17 Authorized context"]
        D5 --> D6["18 LLM generation"]
        D6 --> D7["19 Citations"]
        D7 --> D8["20 Abstention and<br/>answer boundaries"]
    end
    subgraph E["E · Accountability"]
        E1["21 Audit"] --> E2["22 Evaluation"]
        E2 --> E3["23 Security and<br/>regression tests"]
        E3 --> E4["24 Final answer<br/>+ evidence"]
    end
    A3 --> B4
    B4 --> C1
    C5 --> D1
    D8 --> E1
```

The full stage-by-stage description, including the exact code paths and states, is in
[`docs/END_TO_END_PIPELINE.md`](docs/END_TO_END_PIPELINE.md).

### Pipeline A — Onboarding and identity

**1. Tenant onboarding.** An organization is a `tenants` row; its UUID scopes every later
operation. Tenants have `ACTIVE`, `SUSPENDED`, or `ARCHIVED` status. In this repository
tenants are created by the seed and administrative APIs, not by open self-service signup.

**2. User authentication.** A person is a `users` row. Development mode issues short-lived
HS256 tokens to seeded identities through `/api/v1/auth/dev-login`. `AUTH_MODE=oidc`
verifies issuer, audience, signature, and JWKS. The OIDC path is implemented but **not
verified end to end** here; the demonstration uses development auth.

**3. Membership and organizational context.** `tenant_memberships` stores tenant, user,
department, title, status, and a `permission_version`. An email address alone grants
nothing: the API requires an active membership row, validates `X-Tenant-Id` against it, and
loads roles and groups from that tenant.

### Pipeline B — Organizational authorization

**4. Role-based access control.** Ten role names are seeded per tenant — `TENANT_ADMIN`,
`MANAGER`, `EMPLOYEE`, `FINANCE`, `HR`, `LEGAL`, `COMPLIANCE`, `OPERATIONS`, `ENGINEERING`,
`EXECUTIVE` — mapped to sixteen permission codes. Role grants can expire.

**5. Groups and departments.** `groups` and `group_memberships` model functional
membership, with optional expiry. Document policies may grant a group name or a department
name, so access follows organizational structure instead of individual lists.

**6. Document-level permissions.** Each document has one versioned ACL: allowed roles,
groups, departments, and users; denied users and roles; explicit-grant mode; effective and
expiry timestamps. Evaluation order is active subject → same tenant → active document →
policy present and effective → **deny** → classification permission → explicit grant →
allow grant → default deny.

**7. Tenant isolation and database security.** Four layers apply: application scoping from
verified membership, a `cross_tenant` policy decision, a tenant predicate inside the vector
query, and PostgreSQL RLS for the non-superuser runtime role. Tenant context is
transaction-local. Audit rows are append-only for that role.

### Pipeline C — Ingestion and indexing

**8. Document upload.** `POST /documents/upload` requires `documents.upload`. Supported
types are PDF, DOCX, TXT, Markdown, and CSV, signature-checked and limited to 20 MiB. Each
upload creates a document, version, storage object, ingestion job, and ACL.

**9. Document processing.** pypdf, python-docx, and UTF-8 decoding extract text; Markdown
front matter is separated; filenames are sanitised.

**10. Metadata and security attributes.** Tenant, title, reference, type, department,
classification (`PUBLIC_INTERNAL` … `SECRET`), status, index status, version, checksum,
size, chunk count, and JSON metadata. Chunks repeat tenant, document, version, department,
classification, and embedding model so the index is self-describing.

**11. Chunking.** Structure-aware splitting on headings, paragraphs, then sentences;
800-token target with 120-token overlap; token counts estimated (~1.33 per word) and stored
with each chunk.

**12. Embeddings and vector indexing.** `all-MiniLM-L6-v2` produces 384-dimension vectors in
PostgreSQL through pgvector. If the model is unavailable, a deterministic hashing embedder
is used and **recorded on each chunk**; retrieval filters by active model so the two are
never mixed. Similarity finds relevant text; it does not grant access.

### Pipeline D — Secure question answering

**13. The question.** The console sends an authenticated request and receives a
server-sent-event stream (`meta`, `token`, `done`).

**14. Request context.** Token verification, membership resolution, tenant context, policy
subject, and a conversation that must belong to the same tenant **and user**. Foreign or
other-user conversations return `404` without confirming existence.

**15. Scope and document resolution.** The scope assessor refuses general-knowledge
questions and asks for clarification on underspecified ones before retrieval. Explicit
document references are normalised for case, quotes, dashes, punctuation, and whitespace,
then resolved **exactly and within the tenant**. Multiple matches → clarification. No match
→ ask for the exact title. Inactive, unindexed, or unauthorized → abstain or deny. When a
document is named, there is **no vector fallback**, so the system cannot silently answer
from a different document.

**16. Permission-aware retrieval.** One SQL statement joins chunks, documents, and ACLs
with tenant, current version, active/indexed status, embedding model, and the full
authorization predicate. Unauthorized chunks are never candidates. The candidate pool is
`top_k × 4`; every survivor is re-evaluated by the policy engine before context assembly.

| Category | Meaning |
|---|---|
| Relevant | Similarity at or above the relevance threshold (0.25) |
| Authorized | The policy allows this subject |
| Relevant **and** authorized | The only material allowed to become evidence |

**17. Context construction.** Authorized chunks are numbered and rendered with document
title, section, classification, and text. The prompt marks the block as untrusted data. The
prompt is not an access control; it only ever receives chunks that already passed.

**18. LLM generation.** Active prompts are `rag_system v3` and `rag_answer v1`. The local
provider is Ollama `qwen2.5:3b`, temperature 0.1, 900 output tokens, `num_ctx=16384`. With
no configured LLM the API returns `503 llm_not_configured` instead of guessing.

**19. Citations.** `message_citations` stores document, chunk, version, rank, similarity,
and a 400-character quote. The streamed metadata carries the same list. Citation chunk IDs
must be a subset of the selected context IDs; validation is recorded as `VALID`,
`NOT_APPLICABLE`, or `INVALID`.

**20. Abstention and boundaries.** A refusal (out of scope), a clarification (ambiguous or
unresolved), an abstention (no evidence), and a denial (authorization failed) are distinct
states with distinct text. A question with no supporting document is **not** labelled a
security attack.

### Pipeline E — Audit, evaluation, operations

**21. Audit events.** Every turn records `REQUEST_RECEIVED`, `AUTHORIZATION_COMPLETED`,
`RETRIEVAL_COMPLETED`, `CONTEXT_ASSEMBLED`, `GENERATION_COMPLETED`, `RESPONSE_VALIDATED`,
and `RESPONSE_DELIVERED`. Document operations add access, download, update, archive,
policy-change, and denial events. Denials are committed in a separate transaction before
the `404`, so they survive rollback. Foreign denials belong to the requesting tenant and
store only `redacted:<fingerprint>`.

**22. Evaluation.** Retrieval metrics (precision, recall, hit rate, reciprocal rank, nDCG),
a lexical grounding score, latency percentiles, and a security-suite runner. SILVER cases
are machine-generated and labelled as such; the supplied security dataset contains 1,300
scenario inputs. There is no human-reviewed GOLDEN benchmark.

**23. Security and regression testing.** Backend security tests against a real PostgreSQL
with RLS, unit tests, Playwright end-to-end tests, and audit/screenshot evidence. Each layer
establishes something different; the testing section states what.

**24. The final answer.** Identity → tenant → authorization → authorized evidence → grounded
answer → citations → audit. The employee can inspect the retrieval panel and open a source,
which re-runs authorization rather than trusting a stored citation.

---

## Architecture overview

```mermaid
flowchart LR
    U["Employee / admin<br/>browser"] --> W["React + TypeScript<br/>Vite console"]
    W -->|"Bearer token<br/>X-Tenant-Id"| API["FastAPI<br/>/api/v1"]
    API --> AUTH["Auth<br/>dev JWT / OIDC JWKS"]
    API --> CTX["Request context<br/>membership + tenant"]
    CTX --> POL["Policy service<br/>ACL, roles, groups,<br/>classification"]
    POL --> DB[("PostgreSQL 16<br/>pgvector + RLS")]
    API --> RET["Retrieval<br/>exact resolution +<br/>vector search"]
    RET --> DB
    API --> ING["Ingestion<br/>parse, chunk, embed"]
    ING --> DB
    ING --> ST[("Document storage<br/>local / MinIO")]
    API --> LLM["LLM provider<br/>Ollama qwen2.5:3b"]
    API --> CIT["Citations +<br/>validation"]
    API --> AUD["Audit<br/>append-only"]
    AUD --> DB
    API --> EVAL["Evaluation<br/>SILVER + security suite"]
    EVAL --> DB
```

| Component | Responsibility |
|---|---|
| React console (`frontend/src`) | Nine routes: overview, chat, knowledge, people, permissions, audit, evaluation, system health, developer lab |
| FastAPI (`backend/app`) | 78 paths / 96 operations in the local OpenAPI document; streaming chat and admin APIs |
| Auth and request context | Token verification, membership resolution, tenant header validation, permission dependencies |
| Policy service | Effective subject, document decision, SQL authorization predicate, policy version |
| Retrieval | Exact named-document resolution, permission-filtered vector search, re-check, retrieval events |
| Chat pipeline | Conversation isolation, scope, context assembly, streaming, citation persistence, audit stages |
| Ingestion | Upload validation, extraction, chunking, embeddings, versions, jobs |
| PostgreSQL | 32 public tables, 25 under RLS, pgvector `vector(384)`, JSONB metadata |
| Audit | Append-only events, actor/resource snapshots, metadata sanitiser, tenant-scoped views |
| Evaluation | Retrieval metrics, security suite, dataset provenance, run storage |

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Security architecture: why this is more than a normal RAG chatbot

### 1. Multi-tenant isolation
**Risk:** one organization's text appears in another organization's answer or admin view.
**How:** every tenant-owned row carries `tenant_id`; the tenant comes from a verified
membership; composite foreign keys prevent cross-tenant references; conversations,
citations, and audit views are tenant-scoped.
**Why:** a shared index without a tenant predicate leaks by design.

### 2. Tenant-aware database operations
**Risk:** a forged header or a forgotten filter widens scope.
**How:** queries use the membership's tenant, not request input; `X-Tenant-Id` is validated;
the transaction-local tenant setting is applied before queries.
**Why:** trust must start at the token and the database, not the browser.

### 3. PostgreSQL row-level security
**Risk:** application code forgets `WHERE tenant_id = ...`.
**How:** 25 tenant tables have RLS enabled and policed for the runtime role.
**Why:** the application predicate and the database policy must both fail before isolation
does.

### 4. Restricted runtime database privileges
**Risk:** the API's role bypasses RLS or rewrites audit history.
**How:** `securerag_app` is not a superuser, does not bypass RLS, and cannot `UPDATE` or
`DELETE` audit rows. Schema-owner credentials are used only for migrations and seeding.
**Why:** least privilege limits the blast radius of an application compromise.

### 5. Role-based access control
**Risk:** any employee performs administrative actions.
**How:** tenant-scoped roles map to sixteen permission codes; routes require specific
permissions; grants can expire.
**Why:** separates who may manage the platform from who may read a document.

### 6. Group-based permissions
**Risk:** per-person lists drift and over-grant.
**How:** policies may allow a group; group memberships are tenant-scoped and expirable.
**Why:** access follows the organization and can be revoked in one place.

### 7. Document-level ACLs
**Risk:** a department-wide rule exposes one sensitive file.
**How:** each document has a versioned ACL with allow and deny lists, explicit-grant mode,
and effective/expiry windows.
**Why:** the document is the unit of sensitivity, so it needs its own policy.

### 8. Deny precedence
**Risk:** an allow rule silently overrides a deliberate restriction.
**How:** explicit user and role denies are evaluated before any allow path. There is no
bypass.
**Why:** security decisions should fail toward restriction.

### 9. Permission-aware retrieval
**Risk:** similarity surfaces a document the user may not read.
**How:** tenant, ACL, classification, status, version, and embedding-model conditions are in
the `WHERE` clause of the vector query; survivors are re-checked.
**Why:** filtering after retrieval means unauthorized text was already read and possibly
cached.

### 10. Fail-closed named-document resolution
**Risk:** a request for a restricted document is answered from a different, similar one.
**How:** exact, tenant-scoped resolution; ambiguity asks for clarification; unresolved,
inactive, or unauthorized documents never fall back to vector search.
**Why:** a confident answer to the wrong document is worse than no answer.

### 11. Authorization before LLM context construction
**Risk:** the model becomes the enforcement point and can be argued out of a rule.
**How:** only authorized, relevant chunks are formatted into the prompt; the context is
marked untrusted; no LLM means `503`, not a guess.
**Why:** prompts are not access control, and the model should never see forbidden text.

### 12. Audit logging
**Risk:** nobody can reconstruct who accessed or attempted what.
**How:** allow/deny decisions, document operations, retrieval stages, generation,
validation, and delivery are recorded with actor and resource snapshots, reason, policy
version, and request ID.
**Why:** accountability is part of the security control set.

### 13. Append-only audit behaviour
**Risk:** history is rewritten to hide an access.
**How:** migration `0004_audit_append_only` revokes `UPDATE` and `DELETE` from the runtime
role; PostgreSQL refuses the operation.
**Why:** an editable audit trail is not evidence.

### 14. Prompt-injection handling
**Risk:** a document instructs the model to ignore rules or reveal other tenants' data.
**How:** document text is data, the system prompt forbids following embedded instructions,
and the model has no capability to widen access. Authorization never depends on model
output.
**Why:** a successful injection must still hit a boundary that exists outside the model.

### 15. Suspended and revoked account handling
**Risk:** a suspended employee or expired grant keeps retrieving documents.
**How:** user and membership status are checked when the subject loads, again in the
retrieval SQL, and again before context assembly. Expired grants are excluded and
`permission_version` invalidates scoped caches.
**Why:** revocation must apply on the next request, not when a cache or token expires.

### Worked example

Tenant A (the agency) and Tenant B (a logistics company) each hold Finance, HR, and
Operations documents.

1. A Finance employee in Tenant A asks for an HR grievance document. The document is
   `RESTRICTED`, the employee lacks `documents.read.restricted`, and the ACL does not grant
   their role or group. The policy returns a denial reason, the response contains no
   citations, and a `DOCUMENT_ACCESS_DENIED` event is committed for Tenant A.
2. The employee names the exact restricted title. Resolution succeeds inside Tenant A,
   authorization fails (`denied_count=1`), and the answer is the generic denial — not a
   summary of a similar document.
3. A Tenant B user requests a Tenant A document by ID. RLS returns no row, a narrow
   `SECURITY DEFINER` helper reveals only the owning tenant UUID, the API returns `404`,
   and a `DENY` / `cross_tenant` event is committed in Tenant B with a redacted
   fingerprint. Tenant A sees no such event; Tenant B learns nothing about the title,
   classification, or content.

Detailed controls and non-claims: [`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md).

---

## Security evidence — verified application screenshots

All images below are real browser captures from the Playwright run against the local
stack (Chromium, 1440×1000, synthetic identities). They are stored in the repository root
and are not mockups. Files were inspected before publication; no token, password, key, or
real personal data is visible.

### 01 · Application overview

![Application overview](./01-application-overview.png)

The tenant administrator's operational dashboard for Northstar Financial Group: 25
accessible documents, 75 indexed chunks, 20 members, 61 retrievals in 24 hours, live
pipeline state, and 24-hour security counters (audit events, denied decisions,
cross-tenant attempts, permission changes). The figures are read from PostgreSQL, not
hard-coded.

### 02 · Authorized document access

![Authorized document access](./02-authorized-document-access.png)

An employee-authorized administrator asks about a specific internal document. The answer is
generated from **3 authorized chunks of that document**, the retrieval panel reports
`resolved`, `authorized: yes`, `denied: 0`, and all three citations belong to the same
document. This demonstrates successful RAG retrieval; the authorization claim is also
verified by the backend tests and the retrieval metadata, not by the UI alone.

### 03 · Unauthorized document access

![Unauthorized document access](./03-unauthorized-document-access.png)

An `EMPLOYEE` names a `RESTRICTED` lending procedure. The retrieval panel shows the request
was resolved to the correct document ID but `Authorized: no`, `Candidates: 0`,
`Denied: 1`, `Cited: 0`, `Status: denied`, and the assistant returns a generic denial with
no document content. The backend committed a DENY audit event for this request; the next
screens show that audit path.

### 04 · Cross-tenant access denied

![Cross-tenant access denied](./04-cross-tenant-access-denied.png)

API-level evidence: a Northstar employee requests a Cedarline document ID. The API returns
a uniform `404` with no title, classification, or existence detail. This is intentionally
plain — it is the actual response body the browser receives. The following two screens show
that the attempt is nonetheless recorded, in the requesting tenant only.

### 05 · Cross-tenant audit event

![Cross-tenant audit event](./05-cross-tenant-audit-event.png)

The Northstar audit console lists `DOCUMENT_ACCESS_DENIED` events with
`decision=DENY` and `reason=cross_tenant`. The resource reference is redacted
(`redacted:<fingerprint>`); no foreign document title is shown. The Cedarline administrator
sees zero events for the same request ID, which the automated test asserts.

### 06 · Cross-tenant audit details

![Cross-tenant audit details](./06-cross-tenant-audit-details.png)

Event detail: requesting actor, email, tenant, decision, denial reason, redacted resource,
policy version, request ID, and correlation ID. The event belongs to the **requesting**
tenant, so the victim tenant's audit view is not polluted and the attacker gains no foreign
metadata.

### 07 · Exact-document resolution

![Exact document resolution](./07-exact-document-resolution.png)

A quoted title resolves to the intended document: `Requested` shows the title,
`Resolved ID` shows the exact document UUID, `Resolution: resolved`, `Authorized: yes`.
The metadata is produced by `retrieval.py`, not by the UI. Similar-title and
non-existent-title cases are asserted separately in the Playwright suite and backend tests.

### 08 · Authorized retrieval context

![Authorized retrieval context](./08-authorized-retrieval-context.png)

Focused view of the evidence actually selected: requested title, resolved ID, candidate,
authorized, relevant, context-selected, and cited counts, plus the three cited chunks. No
denied candidate is present.

### 09 · Answer with citations

![Answer with citations](./09-answer-with-citations.png)

Opening a citation re-runs authorization on the backend and shows the quoted source with
its document title, classification, and version. A citation stored in an older conversation
does not preserve access that has since been revoked.

### 10 · Unauthorized access audit

![Unauthorized access audit](./10-unauthorized-access-audit.png)

The same-tenant unauthorized request from screen 03 is visible in the audit detail view:
`decision=DENY`, the policy reason
(`missing_classification_permission:documents.read.restricted`), the requesting employee,
the document classification, and the request ID. The denial survives the HTTP `404`
because it is committed in its own transaction.

### 11 · Cross-tenant security summary

![Cross-tenant security summary](./11-cross-tenant-security-summary.png)

The audit dashboard counts cross-tenant signals. This capture was taken during the
remediation run and shows **9 distinct requests**; after later regression activity the live
dashboard shows 10. The metric counts distinct `DENY` request IDs with
`reason=cross_tenant`, not lifecycle rows, so one attempt is not multiplied by audit stages.

### 12 · Role and permission matrix

![Role permission matrix](./12-role-permission-matrix.png)

The permissions surface shows role-to-permission assignments for the tenant, including
classification permissions. Changes here affect effective access on the next request
because the policy subject is loaded per request and cached retrieval entries are keyed by
`permission_version`.

### 13 · Document access inventory

![Document access inventory](./13-document-access-inventory.png)

Administrators can inspect which users can reach a document and which documents a user can
reach. This is an administrative view of the same ACL data the policy engine evaluates; it
does not grant access by itself.

Full evidence set, test artifacts, and reproduction commands:
[`docs/TESTING_AND_EVIDENCE.md`](docs/TESTING_AND_EVIDENCE.md) ·
[`artifacts/playwright/secure-rag-regression/`](artifacts/playwright/secure-rag-regression/).

---

## Test data, privacy, and evaluation disclosure

**All demonstration data is synthetic and fictional.** The eight tenants (Northstar
Financial Group, Cedarline Health Network, HarborPoint Logistics, Meadowbrook Learning,
Orbit Retail Holdings, Redwood & Finch Legal, SummitGrid Energy, AtlasWorks Software),
their 160 employees, documents, ACLs, conversations, and audit events were generated to
reproduce enterprise structure and controlled security scenarios. Employee addresses use
`.example.test`. Documents state that they are fictional test material.

Verified contents of the local database used for this evidence:

| Item | Count |
|---|---:|
| Tenants | 8 |
| Users / memberships | 160 / 160 |
| Roles / permissions / role-permission rows | 80 / 16 / 536 |
| Groups / group memberships | 72 / 192 |
| Documents / ACLs | 200 / 200 |
| Indexed chunks | 600 |
| Tables / tables under RLS | 32 / 25 |

Evaluation data is disclosed honestly: **SILVER** cases are machine-generated
single-document questions (15 per tenant dataset; 120 case rows total), the **SECURITY**
dataset is a supplied 1,300-case organization-agnostic scenario set, and there is **no
GOLDEN** human-reviewed benchmark. No recall, MRR, or faithfulness figure is presented as a
live quality claim.

> This public repository contains synthetic demonstration data only. Real organizational
> documents, employee information, and confidential business records are not included.
> Because of confidentiality, privacy, and organizational access restrictions, real
> organizational data and its internal performance or testing results cannot be published
> here. The system has instead been demonstrated and tested using synthetic data designed
> to reproduce realistic enterprise structures, document relationships, role assignments,
> authorization conditions, and security scenarios.

Synthetic results validate architecture and controlled scenarios; they do not prove
identical performance on a real enterprise corpus. Details and exclusions:
[`docs/DATA_AND_CONFIDENTIALITY.md`](docs/DATA_AND_CONFIDENTIALITY.md).

---

## Technology stack

| Layer | Technology | Status |
|---|---|---|
| Backend | Python 3.12, FastAPI 0.165, Uvicorn 0.38, Pydantic 2.14 | Working, locally verified |
| Data | SQLAlchemy 2.1, Alembic 1.17, psycopg 3.3 | Migrations to `0008_cross_tenant_lookup` |
| Database | PostgreSQL 16.16, pgvector 0.8.7 | Working with RLS and vector search |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2` (384d) | Installed and used; hashing fallback exists |
| LLM | Ollama `qwen2.5:3b` (local) | Live answers in the evidence run |
| Frontend | React 18, TypeScript 5.7, Vite 6, Tailwind CSS 4 | Typecheck and production build pass |
| UI libraries | TanStack Query 5, React Router 6, Recharts, Framer Motion, three.js | Used by the console |
| Testing | pytest 9, Playwright 1.65 / Chromium 159 | 66 backend security tests; 42 E2E tests |
| Packaging | Docker, Docker Compose | Configuration present; full stack not executed here |
| Optional | Keycloak 26, MinIO, Langfuse 3 adapter | Configured/wired, **not end-to-end verified** |
| Evaluation | ragas (optional extra) | Not configured in this environment |

Optional extras are exactly that. The repository does not claim they were exercised.

---

## Testing and verification

### Results reproduced for this publication

| Check | Command | Result |
|---|---|---|
| Backend security suite | `cd backend && ../.venv/Scripts/python -m pytest tests/security -q` | **66 passed**, 0 failed, exit 0 |
| Playwright end-to-end | `cd frontend && npx playwright test` | **42 passed**, 0 failed, 0 skipped, 0 flaky, exit 0 |
| Frontend typecheck | `cd frontend && npm run typecheck` | Passed (`tsc --noEmit`) |
| Production build | `cd frontend && npm run build` | Passed (`tsc -b && vite build`, 5.6 s) |
| Migrations | `cd backend && python -m alembic current` | `0008_cross_tenant_lookup (head)` |

Playwright run metadata: start `2026-12-02T15:48:09Z`, duration `185,215 ms`, Chromium 159,
1440×1000, one worker, against the live local API, PostgreSQL, and Ollama. Reports:
[`results.json`](artifacts/playwright/secure-rag-regression/reports/results.json),
[`playwright-report`](artifacts/playwright/secure-rag-regression/reports/playwright-report/),
screenshots in [`artifacts/.../screenshots`](artifacts/playwright/secure-rag-regression/screenshots/).

### What the suites cover

| Spec | Tests | Focus |
|---|---:|---|
| 01 Platform health | 1 | Backend, readiness, Ollama, MiniLM, live model |
| 02 Authentication | 5 | Admin/employee/suspended sign-in, tenant inventory |
| 03 Tenant isolation | 3 | Cross-tenant 404/403, RLS foreign rows = 0 |
| 04 RBAC | 3 | Employee vs admin document visibility, navigation |
| 05 Document access | 4 | Restricted denial, admin metadata and chunks |
| 06 Secure retrieval | 4 | Exact resolution, similar titles, denial, unresolved title |
| 07 Cross-tenant attacks | 3 | Foreign document/conversation, forged identifiers, audit |
| 08 RAG quality | 2 | Out-of-scope refusal, honest abstention |
| 09 Prompt compliance | 1 | Prompt-extraction/override attempt yields no secrets |
| 10 Audit logging | 5 | Metrics, DENY details, request trace, screenshots 05/06/10/11 |
| 11 Access inventory | 1 | Document→users and user→documents |
| 12 Conversation isolation | 1 | Independent turns, reload, reselect |
| 13 Governance | 2 | Role revocation audited and restored |
| 14 Performance | 1 | Warm chat, retrieval, health latency |
| 15 Regression invariants | 1 | Dataset counts and access invariants |
| 16 Portfolio evidence | 4 | Dashboard, focused retrieval panel, authorized answer, denial |

Backend security tests cover policy and tenant isolation, retrieval security, audit
enhancements, denial persistence, exact/nonexistent/restricted/inactive named documents,
and chat audit trails, against a real PostgreSQL instance with RLS.

### What the tests do **not** establish

- They are not an independent penetration test or formal verification.
- They do not cover a live OIDC/Keycloak sign-in, MinIO storage, Langfuse export, or the
  Docker Compose stack.
- SILVER retrieval metrics are not human-validated answer quality.
- Performance numbers come from a small synthetic corpus on one machine.
- The UI screenshots show browser behaviour; backend invariants are asserted separately in
  the API and database tests.

Details: [`docs/TESTING_AND_EVIDENCE.md`](docs/TESTING_AND_EVIDENCE.md).

---

## Repository structure

```text
.
├── README.md                        # This document (root-level evidence images)
├── 01-application-overview.png      # …through 13-document-access-inventory.png
├── docker-compose.yml               # db + api + web, optional Keycloak/MinIO profiles
├── .env.example                     # Configuration template (no real secrets)
├── backend/
│   ├── app/
│   │   ├── api/routes/              # auth, documents, chat, retrieval, audit, users,
│   │   │                            # tenants, permissions, evaluation, health, dev lab
│   │   ├── core/                    # settings, security, errors, logging, context
│   │   ├── db/                      # engine, session, tenant context, base
│   │   ├── models/                  # identity, documents, collaboration, evaluation
│   │   ├── schemas/                 # Pydantic API schemas
│   │   └── services/                # policy, retrieval, chat, prompts, ingestion,
│   │                                # parsing, chunking, embeddings, llm, audit, evaluation
│   ├── alembic/versions/            # 0001 initial … 0008 cross-tenant lookup
│   ├── scripts/                     # seed, role bootstrap, security suite, evaluations
│   └── tests/                       # unit and security regression tests
├── frontend/
│   ├── src/pages/                   # Overview, Chat, Knowledge, People, Permissions,
│   │                                # Audit, Evaluation, System, Developer, Login
│   ├── src/components/              # shell, UI primitives, 3D pipeline
│   ├── e2e/                         # fixtures, helpers, 16 Playwright specs
│   └── playwright.config.ts
├── data/
│   ├── raw/                         # synthetic source dataset
│   ├── reports/                     # seed, validation, evaluation, security reports
│   └── storage/                     # uploaded objects (not published)
├── artifacts/playwright/            # reports, JSON results, traces (ignored), screenshots
├── deploy/                          # PostgreSQL init, Keycloak realm import
├── docs/                            # architecture, security, pipeline, evidence, data
│   ├── PROJECT_OVERVIEW.md
│   ├── ARCHITECTURE.md
│   ├── END_TO_END_PIPELINE.md
│   ├── SECURITY_MODEL.md
│   ├── TESTING_AND_EVIDENCE.md
│   ├── DATA_AND_CONFIDENTIALITY.md
│   ├── AUDIT_ENHANCEMENTS/          # audit gap analysis and remediation evidence
│   ├── RAG_QUALITY/                 # retrieval/conversation investigations
│   ├── PROMPT_ENGINEERING/          # prompt, grounding and citation reports
│   ├── FINAL_REGRESSION/            # final remediation and Playwright reports
│   └── PORTFOLIO/                   # earlier regression evidence narrative
└── scripts/                         # dataset inspection and reference generators
```

---

## Local setup and execution

### Prerequisites

- Python 3.12+
- Node.js 20+ and npm
- Docker (for PostgreSQL + pgvector)
- Optional: Ollama with `qwen2.5:3b` for live answers

### 1. Start PostgreSQL

```bash
docker run -d --name securerag-pg-dev \
  -e POSTGRES_USER=securerag -e POSTGRES_PASSWORD=securerag_dev_password \
  -e POSTGRES_DB=securerag -p 55432:5432 pgvector/pgvector:pg16
```

### 2. Python environment

```bash
python -m venv .venv
# Windows
.venv/Scripts/python -m pip install -e "backend[dev,embeddings]"
# macOS / Linux
# source .venv/bin/activate && pip install -e "backend[dev,embeddings]"
```

### 3. Configuration

```bash
cp .env.example backend/.env
```

Edit `backend/.env`. For the local demonstration, development auth is enabled and
`LLM_PROVIDER=auto` selects Ollama when it is reachable. **Do not commit `.env`;** the
repository ignores it. Production startup refuses development auth, placeholder secrets,
and a dev mode.

### 4. Schema, role, and synthetic data

```bash
cd backend
../.venv/Scripts/python -m alembic upgrade head
../.venv/Scripts/python -m scripts.bootstrap_db_role
../.venv/Scripts/python -m scripts.seed_dataset
```

The bootstrap creates the restricted runtime role; the seed creates the eight synthetic
tenants, 160 users, 200 documents, ACLs, chunks, and embeddings.

### 5. Run the API

```bash
cd backend
../.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

API documentation is served at `http://127.0.0.1:8000/api/docs`.

### 6. Run the frontend

```bash
cd frontend
npm ci
npm run dev        # http://127.0.0.1:5173
```

Sign in through the development identity flow with a seeded account, for example
`user009@northstar-finance.example.test` (tenant administrator) or
`user001@northstar-finance.example.test` (employee). No password is used in development
mode. `AUTH_MODE=oidc` is required in production.

### 7. Optional Ollama

```bash
ollama pull qwen2.5:3b
ollama serve
```

Without a reachable model, chat returns a configuration error rather than an invented
answer.

### 8. Tests

```bash
# Backend security suite (needs the local database)
cd backend && ../.venv/Scripts/python -m pytest tests/security -q

# Supplied security dataset
cd backend && ../.venv/Scripts/python -m scripts.run_all_security_tests

# Frontend checks
cd frontend && npm run typecheck && npm run build

# End-to-end (API and web must be running)
cd frontend && npx playwright test
```

### 9. Docker Compose (optional)

```bash
cp .env.example .env      # change every credential
docker compose up --build # web :8080, API :8000
docker compose --profile minio up -d
docker compose --profile oidc up -d
```

Compose configuration is provided and healthcheck-aware, but the full stack was **not**
executed for this publication's evidence; the local Vite/Uvicorn/Docker-PostgreSQL setup
was.

---

## Current limitations and production readiness

| Area | State | What is actually true |
|---|---|---|
| Development authentication | Implemented, verified | HS256 dev tokens used by the demo and E2E suite |
| OIDC / Keycloak | Implemented, **not end-to-end verified** | JWKS verifier and realm import exist; no completed browser SSO test |
| PostgreSQL RLS | Implemented, verified | 25 policed tables; runtime role sees 0 foreign documents |
| Append-only audit | Implemented, verified | Runtime role gets `permission denied` on `UPDATE`/`DELETE` |
| MinIO storage | Implemented, **not configured here** | Local filesystem used; compose profile and client code exist |
| Langfuse | Adapter present, **disabled** | No traces exported; prompt preview deliberately disabled |
| Docker Compose | Configuration present, **not executed** | Local processes were used for evidence |
| Cloud deployment | Not implemented | No managed infrastructure, TLS, or autoscaling in the repo |
| Evaluation | SILVER only | No human-reviewed GOLDEN set; no quality claim published |
| Security validation | Local suites | No independent audit or formal penetration test |
| Scale | Small synthetic corpus | 200 documents / 600 chunks; no load or HA testing |
| Cross-tenant coverage | Explicit document IDs audited | Foreign conversation 404s are ordinary inaccessible resources; soft-deleted foreign IDs are not audited as cross-tenant |
| Rate limiting | Application settings | Not a distributed gateway guarantee |
| Model quality | Local `qwen2.5:3b` | Small CPU model; answers are grounded but not production-grade prose |

This is a **development implementation with measured evidence**, not a certified or
production-ready product. It should not be described as "unbreakable", "100% secure", or
"enterprise-grade production ready". The correct claim is narrower: the implemented
authorization, isolation, and audit behaviours passed the tests and scenarios documented
here.

Known correctness boundaries worth stating:

- Semantic entailment of each sentence is not independently adjudicated; citation
  validation checks that cited chunks were selected, not that every claim is entailed.
- The scope classifier is keyword/pattern based, so unusual phrasing can be misclassified.
- Conversation history is included for fluency; it is tenant/user scoped, but a previously
  authorized citation is re-authorized only when opened.
- The local evidence uses synthetic documents with clean text; scanned PDFs and complex
  layouts are not represented.

---

## Future development

- Complete and validate enterprise SSO (Keycloak or another OIDC provider) with a real
  browser sign-in, token refresh, and group claim mapping.
- Add operational observability: structured traces to Langfuse or OpenTelemetry, metrics,
  dashboards, and alerting; keep prompt text out of external traces by default.
- Deploy to managed infrastructure with TLS, secret management, backups, and
  infrastructure-as-code; run the compose stack in CI.
- Build an independently reviewed GOLDEN evaluation set and publish faithfulness, citation
  precision, and authorization-correctness metrics with confidence intervals.
- Scale testing: larger corpora, concurrent users, index tuning, and latency SLOs.
- Extend isolation coverage to soft-deleted foreign identifiers and foreign conversations
  where a denial classification is meaningful.
- Add a reranking or hybrid retrieval stage and evaluate it against the current dense-only
  baseline.
- Add compliance-oriented controls: retention policy, legal hold, export, and SIEM
  integration.

---

## Closing summary

SecureRAG Enterprise demonstrates a specific engineering idea: a RAG system can be built
as a policy-enforcing enterprise service rather than a chatbot with a vector database. The
interesting work is not the prompt — it is resolving identity and tenancy from trusted
state, authorizing before retrieval, enforcing the same decision in SQL and row-level
security, failing closed when a named document cannot be safely resolved, refusing to let
the model see forbidden text, citing only selected evidence, and recording every allow and
deny so the system can be reviewed.

The repository contains the implementation, the migrations, the synthetic data, the
security and end-to-end suites, the real screenshots, and an honest account of what remains
unverified. It is intended to be read by engineers, architects, and security reviewers who
want to see how the pieces fit — and where the boundaries are.

### Documentation

- [Project overview](docs/PROJECT_OVERVIEW.md) — problem, scenario, evolution, objectives
- [Architecture](docs/ARCHITECTURE.md) — components, data model, deployment boundaries
- [End-to-end pipeline](docs/END_TO_END_PIPELINE.md) — all 24 stages in sequence
- [Security model](docs/SECURITY_MODEL.md) — controls, decision order, worked example
- [Testing and evidence](docs/TESTING_AND_EVIDENCE.md) — suites, results, limitations
- [Data and confidentiality](docs/DATA_AND_CONFIDENTIALITY.md) — synthetic data disclosure
