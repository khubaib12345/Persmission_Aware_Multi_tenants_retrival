# Denied Decision Gap Investigation

## Scope
Investigated authorization and audit-recording pipeline across:
- `backend/app/services/policy.py`
- `backend/app/services/chat.py`
- `backend/app/services/retrieval.py`
- `backend/app/services/audit.py`
- `backend/app/api/routes/documents.py`
- `backend/app/api/deps.py`
- `backend/app/api/routes/audit.py`

## Root causes of missing DENY events
1. Chat retrieval denials (named restricted document; zero permitted with denied candidates) were not recorded as audit events. Retrieval recorded `denied_count` in `retrieval_events`, but no `audit_events` row with `decision='DENY'`.
2. `AUTHORIZATION_COMPLETED` was always recorded as `ALLOW`, including suspended/inactive accounts.
3. Cross-tenant document access via `GET /documents/{id}` returned 404 before evaluating authorization because `_document_or_404` filters by tenant; no denial audit row was created.
4. Suspended users were blocked in `get_identity` before any tenant context/audit recording.
5. `record_denial_committed` did not forward `request_id`/`correlation_id` or actor/document snapshots.

## Fixes applied
- `chat.py`: `AUTHORIZATION_COMPLETED` now `DENY` for inactive subjects; suspended path records committed `REQUEST_RECEIVED` + `AUTHORIZATION_COMPLETED` and raises. Chat retrieval denials now record `DOCUMENT_ACCESS_DENIED` (or `CHAT_RETRIEVAL_DENIED`) with `decision='DENY'`.
- `retrieval.py`: named-document denials now capture actual policy reason and `denied_document_ids` in `RetrievalOutcome`.
- `documents.py`: cross-tenant access attempts now record committed `DOCUMENT_ACCESS_DENIED` with reason `cross_tenant`.
- `deps.py`: suspended-user authentication records committed `AUTHORIZATION_DENIED` with reason `ACCOUNT_SUSPENDED`.
- `audit.py`: `record_denial_committed` now forwards full request/correlation/actor/document context.

## Metric impact
- `security-summary.denials` now counts persisted `DENY` audit events.
- `cross_tenant_attempts` counts events with reason `cross_tenant` or `tenant_membership_invalid`.
- Out-of-scope and no-result chat requests remain `NONE` decisions and are not counted as denials.