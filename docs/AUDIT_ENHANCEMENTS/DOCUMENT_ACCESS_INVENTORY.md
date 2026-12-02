# Document Access Inventory

## Purpose
Shows current effective access to documents based on the actual policy engine.

## Endpoints
- `GET /api/v1/access/documents` — list documents in tenant.
- `GET /api/v1/access/documents/{document_id}/users` — effective access per user.
- `GET /api/v1/access/users/{user_id}/documents` — documents accessible by a user.
- `GET /api/v1/access/documents/{document_id}/policy` — policy details.

## Calculation
- Uses `load_subject` and `evaluate_document` from the backend policy service.
- Considers account status, membership status, roles, groups, departments, classification permissions, ACL allow/deny, expiry, policy expiry, document status.
- No frontend assumptions.

## Pagination
- All list endpoints support limit/offset.
