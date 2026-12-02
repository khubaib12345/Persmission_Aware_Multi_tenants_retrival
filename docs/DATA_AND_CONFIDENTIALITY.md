# Test Data, Privacy, and Evaluation Disclosure

## 1. The dataset is fictional

Every organization, person, department, group, document, access rule, conversation, and
audit event in this repository's demonstration data is **synthetic**. The data was
generated to reproduce the *structure* of an enterprise document estate — tenants,
departments, roles, groups, classifications, ACL combinations, and security scenarios —
not to represent any real organization.

The seeded tenants are fictional companies:

| Tenant | Industry |
|---|---|
| Northstar Financial Group | financial services |
| Cedarline Health Network | healthcare |
| HarborPoint Logistics | logistics |
| Meadowbrook Learning | education |
| Orbit Retail Holdings | retail |
| Redwood & Finch Legal | legal services |
| SummitGrid Energy | energy |
| AtlasWorks Software | technology |

Employees use reserved `.example.test` addresses and display names such as "Test User
1-009". Documents are generated policy-style text and explicitly state that they are
fictional test material.

The illustrative public-sector agency scenario in the README (departments, regional
offices, NDMA as a type reference) is a **hypothetical explanation of the design**. It is
not a customer, deployment, or data source. No agency documents, logos, employee
identities, or confidential records are included.

## 2. What is in the running local database

Verified by querying the local PostgreSQL instance used for the evidence run:

| Item | Count |
|---|---:|
| Tenants | 8 |
| Users | 160 |
| Tenant memberships | 160 |
| Roles (10 names per tenant) | 80 |
| Permission codes | 16 |
| Role-permission assignments | 536 |
| Groups | 72 |
| Group memberships | 192 |
| Documents | 200 |
| Document access policies (ACLs) | 200 |
| Indexed chunks | 600 |
| Conversations | 98 |
| Messages | 202 |
| Message citations | 442 |
| Audit events | 2,188 |
| Public base tables | 32 |
| Tables under RLS | 25 |

Document classifications are evenly distributed: 50 each of `PUBLIC_INTERNAL`,
`INTERNAL`, `CONFIDENTIAL`, and `RESTRICTED` (no `SECRET` documents are seeded).
Document departments are Operations, Finance, People, Legal, Compliance, Engineering,
Sales, and Customer Support (24 documents each, 32 for People).

Document titles follow patterns such as
`<Tenant> — Retail Banking Policy 01` and
`<Tenant> — Commercial Lending Standard Operating Procedure 12`. The numeric suffixes
create deliberately similar titles so that exact resolution and substitution behaviour can
be tested.

**Generated versus ingested:** the generator can produce source documents, chunk text, and
embeddings, but the figures above are the rows **actually present in the local database**,
not generator capacity. Screenshots show these seeded rows, not a mock API.

## 3. How the data is produced

- `backend/scripts/seed_dataset.py` creates tenants, users, memberships, roles,
  permissions, groups, documents, ACLs, chunks, and embeddings for the local
  demonstration.
- The extracted source dataset is kept under
  `data/raw/enterprise_secure_rag_dataset_v2/` so the seed is reproducible.
- `scripts/` contains dataset inspection and reference-document generators.
- Uploaded document bytes are stored under `data/storage/` (ignored by Git).

The seed is designed to create meaningful negative cases: an employee who can read
`INTERNAL` documents but not `RESTRICTED` ones, similar titles with different
classifications, cross-tenant document IDs, forgery targets, and a revoked role.

## 4. Evaluation data: SILVER, SECURITY, and no GOLDEN

| Kind | What it is | Count | Claim allowed |
|---|---|---|---|
| SILVER | Machine-generated single-document questions and relevance labels, created from the synthetic corpus, one dataset per tenant | 15 cases per tenant dataset (120 case rows across 8 tenants) | Retrieval metrics on machine-generated labels only |
| SECURITY | Supplied organization-agnostic starter dataset of security scenarios, replayed through the policy engine and SQL visibility checks | 1,300 input cases | Control coverage for the listed scenarios |
| GOLDEN | Human-reviewed, adjudicated benchmark | **None** | No human-validated quality claim |

The evaluation service records provenance and the UI labels runs accordingly. Generated,
unreviewed cases are never described as human-validated golden data.

Metrics implemented include precision@k, recall@k, hit rate, reciprocal rank, nDCG, a
lexical grounding score, and latency percentiles. Because the labels are SILVER, these
numbers demonstrate that the evaluation pipeline works; they are not published as evidence
of production answer quality.

## 5. Confidentiality statement

> This public repository contains synthetic demonstration data only. Real organizational
> documents, employee information, and confidential business records are not included.
> Because of confidentiality, privacy, and organizational access restrictions, real
> organizational data and its internal performance or testing results cannot be published
> here. The system has instead been demonstrated and tested using synthetic data designed
> to reproduce realistic enterprise structures, document relationships, role assignments,
> authorization conditions, and security scenarios.

Synthetic results do not prove identical performance on real enterprise data. Synthetic
testing is useful for validating architecture and controlled security scenarios; it does
not replace independent testing with an organization's approved real-world dataset.

## 6. What was deliberately excluded from the public repository

- `.env` files and any real credentials, API keys, JWT secrets, or database passwords.
- Local database backups (`data/backups/`), service logs (`data/logs/`,
  `backend-dev.log`, `frontend-dev.log`).
- Uploaded document bytes (`data/storage/`).
- Playwright traces, which can contain request payloads.
- Machine-specific paths, caches, virtual environments, and `node_modules`.
- Any personal information beyond fictional seeded identities.

Screenshots were inspected before publication. They contain synthetic names, emails,
tenant names, document titles, IDs, policy versions, and request IDs only. No session
token, password, API key, or environment value is visible. Evidence images were not edited
to change results; the selected files are the captures produced by the Playwright run.

## 7. Limitations of synthetic evidence

- Document text is generated policy prose, so it is cleaner and more uniform than real
  enterprise documents (no scanned PDFs, tables with merged cells, or multilingual
  content).
- The corpus is small (200 documents, 600 chunks), so latency and recall numbers are
  indicative, not production-scale.
- The security dataset is organization-agnostic and supplied; passing it shows the
  implemented controls behave as specified for those scenarios, not that every possible
  attack is covered.
- The local model (`qwen2.5:3b`) is small and CPU-hosted; answer quality is bounded by that
  choice.
- No real customer, regulator, or auditor has reviewed this system or its results.
