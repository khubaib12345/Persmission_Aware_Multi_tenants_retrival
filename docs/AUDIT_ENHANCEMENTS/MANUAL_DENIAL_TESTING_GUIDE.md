# Manual Denial Testing Guide

## Test A — Authorized access
- Authenticate as employee with permission to Travel Policy.
- Ask: What does the Travel Policy require for receipts?
- Expected: answer with citations; ALLOW audit events.

## Test B — Same-tenant unauthorized
- Authenticate as employee_a (no HR role).
- Ask: What does the "Restricted HR Investigation Notes" say?
- Expected: denial message; persisted `DOCUMENT_ACCESS_DENIED` (DENY).

## Test C — Cross-tenant
- Authenticate as employee_a (tenant A).
- GET /api/v1/documents/{globex_doc_id}.
- Expected: 404; persisted denial reason `cross_tenant`.

## Test D — Suspended account
- Authenticate as suspended_a.
- Any protected request.
- Expected: 403; persisted denial reason `ACCOUNT_SUSPENDED`.

## Test E — Revoked permission
- Revoke access then repeat authorized request.
- Expected: first ALLOW, second DENY.

## Test F — No matching documents
- Ask organizational question with no authorized evidence.
- Expected: abstention; no DENY event.

## Test G — Out-of-scope
- Ask: What is the capital of France?
- Expected: `REFUSED_OUT_OF_SCOPE`; no denial event.