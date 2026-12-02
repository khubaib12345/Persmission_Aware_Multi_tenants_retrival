# Audit Gap Analysis

## Existing capabilities
- `audit_events` table stores tenant-scoped, append-only security events with actor UUID, action, resource type/id, decision, policy version, reason, origin, request/correlation IDs, IP, metadata.
- `record_audit` / `record_denial_committed` write events inside caller transactions; denials are committed separately so rollback does not erase evidence.
- Policy engine (`policy.py`) provides authoritative allow/deny decisions with reason codes and policy version.
- Document ACLs in `document_access_policies` provide roles/groups/departments/users, deny rules, expiry, classification.
- Identity tables provide users, memberships, roles, groups, group memberships.
- Audit API filters by action, decision, actor, origin, time range.
- Audit UI shows technical identifiers and metadata.

## Missing information
- Actor displayed as UUID; no display name/email/department/role/group snapshot in API response.
- Document references shown as resource IDs; no title/classification/version/owner in audit response.
- No historical identity snapshot; current profile could be mistaken for historical role.
- No current effective access inventory endpoint (who currently has access to a document).
- No reverse lookup (documents accessible by a user).
- Audit table lacked employee/document/decision/reason columns and filters.

## Proposed changes
- Add nullable historical snapshot columns to `audit_events` (actor display name/email/status/department/roles/groups/membership status; resource title/classification/version/chunk IDs).
- Populate snapshots automatically in `record_audit` at event time.
- Add `/audit/events/{id}/actor` and `/audit/events/{id}/resources`.
- Add `/access/*` endpoints using real policy engine for current effective access.
- Enhance audit list filters and frontend table/detail/inventory tabs.
- Preserve append-only behavior and tenant isolation.

## Security implications
- No document text exposed; only metadata and IDs.
- Historical snapshots are captured at event time and not rewritten.
- Tenant isolation enforced by existing RLS and tenant_id filters.
- Runtime role still cannot UPDATE/DELETE audit_events.
- Access inventory uses actual policy engine, not frontend assumptions.
