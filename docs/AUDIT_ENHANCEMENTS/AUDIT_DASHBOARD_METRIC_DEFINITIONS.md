# Audit Dashboard Metric Definitions

- `total_events`: count of `audit_events` for tenant in window.
- `denials`: count of `audit_events` with `decision='DENY'`.
- `cross_tenant_attempts`: count of `audit_events` with reason in (`cross_tenant`, `tenant_membership_invalid`).
- `auth_failures`: count of `audit_events` with action in (`LOGIN_FAILED`, `AUTHENTICATION_FAILED`, `TENANT_SWITCH_DENIED`).
- `permission_changes`: count of policy/role/group change actions.
- `retrieval.requests`: count of `retrieval_events`.
- `retrieval.denied_candidates`: sum of `retrieval_events.denied_count` (explicitly evaluated denials only).
- `retrieval.avg_duration_ms`: average `retrieval_events.duration_ms`.

Out-of-scope and no-result requests are recorded as `NONE` decisions and excluded from denial counts.