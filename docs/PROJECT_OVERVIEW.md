# Project Overview — SecureRAG Enterprise

SecureRAG Enterprise is a permission-aware, multi-tenant retrieval-augmented generation
(RAG) platform for internal organizational knowledge. Employees ask natural-language
questions; the platform answers only from documents the requesting user is authorized to
read, inside the tenant they are authenticated into, and records the access decision.

This document explains the problem, the intended users, the operating scenario, and why
the architecture evolved the way it did. For component detail see
[`ARCHITECTURE.md`](ARCHITECTURE.md), for the request lifecycle see
[`END_TO_END_PIPELINE.md`](END_TO_END_PIPELINE.md), and for controls see
[`SECURITY_MODEL.md`](SECURITY_MODEL.md).

---

## 1. The problem

Organizations accumulate policies, procedures, reports, and operational manuals across
departments, shared drives, and document systems. Three things are true at once:

1. **Finding information is slow.** Employees either search manually or ask colleagues.
2. **The information is not uniformly shareable.** HR, Finance, Legal, and restricted
   operational material have different audiences.
3. **A generic AI assistant ignores those boundaries.** Vector similarity finds text that
   *looks relevant*; it says nothing about whether the asker may read it.

A conventional RAG pipeline embeds chunks, retrieves the nearest neighbours, and passes
them to a language model. That design answers the relevance question and silently skips
the authorization question. When several organizations share one deployment, it also
skips the tenant question: a query in Tenant A could retrieve Tenant B's text if the
vector index is shared without a tenant predicate.

The result is an assistant that is useful precisely because it searches everything, and
unsafe for the same reason.

## 2. What SecureRAG changes

Authorization is decided **before** retrieval and enforced **during** retrieval:

- The caller is authenticated and mapped to an active membership in one tenant.
- Roles, groups, department, and the document's access policy produce an explicit
  allow/deny decision.
- The retrieval SQL embeds that policy as a predicate, so an unauthorized chunk is never
  a candidate — it is not scored, cached, logged as content, or placed in a prompt.
- Surviving candidates are re-evaluated by the policy service before context assembly.
- The LLM receives only the authorized, relevant chunks. It never decides access.
- Tenant isolation is enforced again by PostgreSQL row-level security under a restricted
  runtime role.
- Allowed and denied document access, retrieval, generation, and validation are audited.

The LLM is a writing and reasoning component, not a security boundary.

## 3. Who this is for

| Role | What they need | What the platform provides |
|---|---|---|
| Employee | Ask a question and trust the answer | Grounded answers with citations, or an honest abstention |
| Department manager | Find their team's procedures | Role/group/department grants scoped to their tenant |
| Tenant administrator | Manage people, roles, documents, policies | Admin surfaces for memberships, ACLs, ingestion, audit |
| Security / compliance reviewer | Prove who accessed what and why | Tenant-scoped audit trail with allow/deny reasons |
| Platform engineer | Run and evaluate the system | Health, metrics, evaluation runs, regression suites |
| Architect / recruiter | Understand the design quickly | This documentation plus real screenshots and test evidence |

## 4. Illustrative operating scenario: a national public-sector agency

> **This scenario is hypothetical.** It exists to explain the design. The National
> Disaster Management Authority (NDMA) of Pakistan is named only as a real-world reference
> for the *type* of multi-department public-sector environment being illustrated.
> This project is **not** an NDMA product. NDMA did not commission, purchase, deploy,
> endorse, or supply data for it. No real agency documents, logos, employee identities, or
> confidential information are used anywhere in this repository.

Consider an agency with headquarters departments and regional coordination offices:

- **Operations and Emergency Response** — SOPs, response playbooks, incident reports
- **Finance and Procurement** — budgets, procurement rules, vendor records
- **Human Resources** — people policies, grievance procedures, staffing plans
- **Legal and Compliance** — legal opinions, compliance obligations, investigations
- **Administration** — facilities, travel, asset management
- **Planning and Research** — assessments, research notes, situation reports
- **Regional Coordination Offices** — local plans and field reports

An operations officer should find the current flood-response SOP in seconds. A finance
officer should find procurement thresholds. Neither should receive an HR grievance file or
a restricted legal memo simply because the wording of the question was semantically close.

The same agency may also participate in a shared platform serving other organizations —
for example a logistics company and a financial-services firm. Those organizations are
separate tenants. Their documents, people, audit views, and conversations must not mix.

## 5. Why a single-organization design is not enough

A department-aware assistant assumes one organization, one directory, and one set of
administrators. A SaaS platform must additionally isolate:

- tenant identity and lifecycle;
- memberships, roles, and groups per tenant;
- documents, chunks, embeddings, and ACLs per tenant;
- conversations and citations per tenant and per user;
- audit visibility per tenant;
- administrative authority, which stops at the tenant boundary.

Departmental authorization answers *"may this employee read this document inside their
organization?"*. Tenant isolation answers *"may this organization see this other
organization's data at all?"*. They are different controls and are enforced at different
layers.

## 6. Evolution of the design

| Stage | Scope | New requirement | Control added |
|---|---|---|---|
| 1 | One organization, many departments | Answers must respect departmental boundaries | Identity, membership, roles, groups, document ACLs, permission-filtered retrieval |
| 2 | Multi-tenant SaaS | One deployment serves independent organizations | `tenant_id` everywhere, tenant-scoped memberships, RLS, restricted DB role, tenant-scoped audit and conversations |
| 3 | Security-first enterprise RAG | Similarity is not permission; the LLM is not a guard | SQL authorization predicate, policy re-check, fail-closed named-document resolution, citation validation, honest abstention, cross-tenant denial auditing |

The third stage is the important architectural shift: security is a property of the
pipeline, not of the prompt.

## 7. Capabilities that exist in the repository

- Development JWT authentication and an OIDC/JWKS verifier (OIDC configured, not
  end-to-end verified).
- Tenant membership resolution from verified server state; forged tenant headers fail
  closed.
- RBAC with ten role names per tenant, sixteen permission codes, expiring role grants.
- Group memberships with expiry, department grants, document-level ACLs with explicit
  deny rules, explicit-grant policies, effective-from and expiry windows.
- Ingestion of PDF, DOCX, TXT, Markdown, and CSV with signature validation, checksums,
  versioning, and storage abstraction (local filesystem or MinIO).
- Structure-aware, token-bounded chunking and 384-dimension MiniLM embeddings in
  pgvector, with a deterministic hashing fallback that is recorded per chunk.
- Permission-filtered vector retrieval with candidate re-check and a scoped cache.
- Exact named-document resolution with ambiguity detection and no substitution fallback.
- Streaming chat over a local Ollama model with citations tied to real chunk IDs.
- Scope assessment, abstention, and security-denial separation.
- Append-only audit for the runtime role; tenant-scoped views; cross-tenant denial
  evidence with a redacted foreign reference.
- Evaluation plumbing (SILVER machine-generated cases and a supplied security dataset),
  security regression tests, Playwright end-to-end tests, and captured evidence.
- React/TypeScript console with nine routes including a developer testing lab that is
  disabled outside development.

## 8. Engineering objective

The objective is not "an AI chatbot over documents". It is a demonstration that a RAG
system can be built as a **policy-enforcing enterprise service**: identity and tenancy
resolved from trusted state, authorization applied before evidence reaches the model,
isolation enforced in the database as well as the application, denials recorded without
leaking the protected resource, and claims bounded by what the tests actually show.
