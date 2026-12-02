# RAG Audit Trail, Observability and Evidence Traceability Regression Report

## Scope

This report documents the implementation and verification of the complete RAG request
lifecycle audit trail. The existing audit system was extended, not rebuilt. Tenant
isolation, RBAC, ACLs, RLS, and append-only audit integrity remain unchanged.

## Lifecycle stages implemented

For every chat request, correlated stages are recorded with a common request ID:

- `REQUEST_RECEIVED`
- `AUTHORIZATION_COMPLETED`
- `RETRIEVAL_COMPLETED`
- `CONTEXT_ASSEMBLED`
- `GENERATION_COMPLETED`
- `RESPONSE_VALIDATED`
- `RESPONSE_DELIVERED`

## Structured response statuses

The following statuses are recorded instead of treating every LLM response as a
successful grounded answer:

- `ANSWERED_WITH_EVIDENCE`
- `ABSTAINED_MISSING_EVIDENCE`
- `REFUSED_OUT_OF_SCOPE`
- `DENIED_UNAUTHORIZED`
- `CLARIFICATION_REQUIRED`
- `RETRIEVAL_FAILED`
- `GENERATION_FAILED`
- `CITATION_VALIDATION_FAILED`
- `CONTEXT_INSUFFICIENT`

## Admin investigation endpoint

`GET /api/v1/audit/requests/{request_id}` returns the complete lifecycle, retrieval
event, assistant message, and citation chunk IDs for a request. Access is tenant-scoped
and requires `audit.read`.

## Regression tests

Added `backend/tests/security/test_rag_audit_trail.py` with tests 01-15.

Actual result: 15 passed.

## Full suite

`pytest -rN`: 72 passed, 1 warning.

## Payments Incident Review workflow

For a Payments Incident Review workflow question, an administrator can now inspect:

- the actual document selected,
- relevant chunk IDs,
- whether those chunks entered LLM context,
- prompt version executed,
- why the assistant abstained,
- citation validation status,
- final response status.

This evidence is available through the request lifecycle endpoint and correlated audit events.
