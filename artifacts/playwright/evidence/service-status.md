# Service Status — SecureRAG Enterprise

Verified: 2026-12-02T14:44Z (local development host, Windows)

| Service | URL / container | Status | Actual check | Version | Dependencies | Blocker |
|---|---|---|---|---|---|---|
| Frontend (Vite dev) | http://127.0.0.1:5173 | UP | HTTP 200 | Vite 6 / React 18 | Backend proxy `/api` | None |
| Backend API | http://127.0.0.1:8000 | UP | `/api/v1/health` → `{"status":"ok"}`; `/health/ready` → database up | FastAPI, app 1.0.0 | PostgreSQL, Ollama, storage | None |
| PostgreSQL | `securerag-db-1` → host 55432 | UP | Container healthy; 32 tables; 25 tables with RLS | PostgreSQL 16.16 | Docker Desktop | None after starting Docker |
| pgvector | inside PostgreSQL | UP | extension `vector` installed | 0.8.7 | PostgreSQL | None |
| Alembic | backend/alembic | CURRENT | `0007_audit_enhancements (head)` | — | PostgreSQL | None |
| Runtime DB role | `securerag_app` | VERIFIED | Foreign-tenant documents visible under Northstar context: 0; audit UPDATE/DELETE denied | — | RLS | None |
| Redis | 127.0.0.1:6379 | AVAILABLE / UNUSED | Windows Redis service running; app reports `not_configured` | — | — | Application does not require it |
| Ollama | http://127.0.0.1:11434 | UP | `/api/tags` 200 | local server | CPU | None |
| LLM model | Ollama | UP | `qwen2.5:3b` present and used (`provider=ollama`) | qwen2.5:3b | Ollama | None |
| Embeddings | in-process | UP | `sentence-transformers/all-MiniLM-L6-v2`, dimension 384, not degraded | MiniLM-L6-v2 | Python deps | None |
| Object storage | local filesystem | UP | `data/storage` reachable | local backend | Disk | None |
| Keycloak / OIDC | — | NOT_CONFIGURED | `/health` reports `oidc_configured:false` | — | — | No realm/container configured |
| MinIO | — | NOT_CONFIGURED | Not running; storage backend is `local` | — | — | Optional profile not started |
| Langfuse | — | DISABLED | `langfuse.status=disabled` | — | — | Optional observability not configured |
| Nginx | — | NOT_RUNNING | Vite dev proxy used for `/api` | — | — | Compose web proxy not started |

## Notes
- Docker Desktop was stopped at the start of the run; it was started to bring up the existing `securerag-db-1` container. No database data was reset.
- The live seed matches the handover: 8 tenants, 160 users, 200 documents, 600 chunks, 72 groups, 536 role-permission rows, 200 document ACL rows.
- No secrets, connection strings or tokens are included in this evidence.
