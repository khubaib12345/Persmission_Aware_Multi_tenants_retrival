# Audit API Reference

## Audit
- `GET /api/v1/audit/events` — list tenant audit events with filters.
- `GET /api/v1/audit/events/{event_id}` — event detail.
- `GET /api/v1/audit/events/{event_id}/actor` — historical/current actor identity.
- `GET /api/v1/audit/events/{event_id}/resources` — associated document resources.
- `GET /api/v1/audit/security-summary` — summary metrics.

## Access inventory
- `GET /api/v1/access/documents`
- `GET /api/v1/access/documents/{document_id}/users`
- `GET /api/v1/access/users/{user_id}/documents`
- `GET /api/v1/access/documents/{document_id}/policy`

## Filters (audit events)
action, decision, actor_user_id, employee_search, department, role, document_id, document_title, classification, reason, origin, since, until, limit, offset.

## Security
- Authentication required.
- Tenant membership enforced.
- Administrator permission required for audit/access endpoints.
- Tenant isolation enforced by tenant_id and RLS.
- Append-only audit table; runtime role cannot UPDATE/DELETE.
