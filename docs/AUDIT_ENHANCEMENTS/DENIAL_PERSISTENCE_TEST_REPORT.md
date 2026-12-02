# Denial Persistence Test Report

## Automated tests
- `backend/tests/security/test_rag_audit_trail.py` (15 cases) passed.
- `backend/tests/security/test_rag_regression.py` (4 cases) passed.
- `backend/tests/security` full suite passed (all cases).
- `backend/tests/test_units.py` passed.

## Verified behaviors
- Same-tenant ACL denial (restricted HR doc) returns `DENIED_UNAUTHORIZED` and persisted denial event survives.
- Cross-tenant document access returns 404 and persisted denial event with reason `cross_tenant`.
- Suspended user returns 403 and persisted denial event with reason `ACCOUNT_SUSPENDED`.
- Out-of-scope questions do not create denial events.
- Runtime role append-only restrictions remain intact.