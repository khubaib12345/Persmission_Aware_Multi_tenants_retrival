# Enterprise Secure RAG — Synthetic Dataset V2

This is a large, fictional enterprise corpus for developing and testing a permission-aware, multi-tenant RAG platform. It contains no real company, employee, patient, customer, financial, or legal records.

## Dataset size
- 8 fictional tenants across 8 industries
- 160 synthetic users (20 per tenant)
- 200 long-form Markdown documents (25 per tenant)
- Chunk records with tenant, role, classification, department, version, and document metadata
- 700 security test cases (expected outcomes are starter labels, not a validated gold benchmark)
- 1,200 synthetic audit events

## Files
- `tenants.jsonl`: organizations
- `users.jsonl`: users, roles, departments, groups, status
- `documents.jsonl`: document catalog and access policy
- `documents/*.md`: full long-form documents with YAML metadata and realistic sections
- `chunks.jsonl`: paragraph-group chunks; use these to test ingestion or compare with your own chunker
- `security_test_cases.jsonl`: positive/negative and adversarial access tests
- `audit_events.jsonl`: example retrieval decisions
- `generate_dataset.py`: configurable generator for larger datasets

## Important security note
The expected access decisions are generated from the simplified role lists in this dataset. They are useful for exercising the pipeline, but they are NOT a production security policy or independently validated gold labels. Your application must resolve permissions from trusted server-side identity and policy data. Never trust tenant IDs, roles, or group IDs supplied by a browser. Enforce tenant isolation and authorization in the retrieval/database layer before any text reaches the LLM. Test caches, conversation history, citations, exports, file downloads, and logs too.

## Suggested first tests
1. A user from tenant A cannot retrieve any resource belonging to tenant B.
2. A suspended user cannot retrieve documents.
3. A user without an allowed role cannot retrieve a restricted document.
4. Changing a role or revoking a grant takes effect on the next request.
5. Client-supplied role/tenant tampering does not change authorization.
6. Unauthorized chunks are absent from the LLM context, not merely omitted from the final answer.
7. Audit events contain actor, tenant, resource, decision, policy version, timestamp, and correlation ID without storing document text.

## Scale it
Run `python generate_dataset.py --tenants 20 --users-per-tenant 50 --docs-per-tenant 100 --audit-events 10000 --out larger_dataset`.
