# Production Readiness Assessment

This assessment is based on the local live system and repository inspection. It does **not** claim a production deployment.

| Area | Status | Evidence / gap |
|---|---|---|
| Multi-tenant RLS | VERIFIED | 25 tables with RLS; runtime role `securerag_app` sees 0 foreign docs; audit UPDATE/DELETE denied |
| RBAC and document ACLs | VERIFIED | Employee 13/25 docs, admin 25/25; restricted content 404 vs 200 |
| Tenant isolation (API) | VERIFIED (with audit gap) | Foreign doc 404, forged tenant 403, foreign conversation 404; no `cross_tenant` audit event |
| Append-only audit | VERIFIED | Runtime role cannot UPDATE or DELETE `audit_events` |
| Audit identity snapshots | VERIFIED | Actor name/email/department/roles, resource title/classification, request/correlation IDs visible |
| Cross-tenant audit signal | BLOCKED | 0 persisted `cross_tenant` events; dashboard reports 0 |
| Database migrations | VERIFIED | Alembic head `0007_audit_enhancements` |
| pgvector | VERIFIED | Extension 0.8.7; 600 chunks indexed |
| Authentication | NOT PRODUCTION READY | `AUTH_MODE=dev`, `development_login_enabled=true` |
| OIDC / Keycloak | NOT CONFIGURED | `oidc_configured=false`; no realm/container |
| Secret management | PARTIALLY VERIFIED | Local `.env`; no external secret manager observed |
| PostgreSQL backups | NOT CONFIGURED | No `pg_dump`/backup job found in compose, scripts or CI |
| Object storage | PARTIALLY VERIFIED | Local filesystem only; MinIO/S3 profile not running |
| Malware scanning | NOT CONFIGURED | No scanner in upload path observed |
| Rate limiting | PARTIALLY VERIFIED | Configured in app settings; no load test performed |
| API security | PARTIALLY VERIFIED | Forged tenant/user inputs rejected; no external penetration test |
| Audit retention | PARTIALLY VERIFIED | Append-only enforced; retention/archival policy not observed |
| Monitoring / error reporting | NOT CONFIGURED | Langfuse disabled; no Sentry/OTel backend confirmed |
| TLS | NOT CONFIGURED | Local HTTP only |
| Docker runtime | PARTIALLY VERIFIED | Compose file present; only PostgreSQL container exercised |
| CI/CD | PARTIALLY VERIFIED | `.github/workflows/ci.yml` exists; not executed in this run |
| Cloud deployment | NOT CONFIGURED | No cloud deployment attempted or claimed |
| Load handling | PARTIALLY VERIFIED | Single-user controlled samples; no concurrency/load test |
| Recovery procedures | NOT TESTED | No restore drill performed |

## Blocking items before production
1. Disable development authentication (`AUTH_MODE=dev`, `ALLOW_DEV_AUTH`) and configure OIDC/Keycloak.
2. Persist cross-tenant denial events and surface them in the security summary.
3. Replace local file storage with managed object storage and add malware scanning.
4. Add TLS termination, rate limiting verification, backups and a restore drill.
5. Configure monitoring/error reporting and audit retention.
6. Fix exact named-document resolution or fail closed for named documents.
