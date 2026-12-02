# Authorization Denial Event Flow

## Chat path
1. `REQUEST_RECEIVED` (ALLOW) recorded.
2. `AUTHORIZATION_COMPLETED` (ALLOW if active, else DENY + committed + raise).
3. Scope assessment; out-of-scope/ambiguous never reaches retrieval.
4. Retrieval executes with tenant/ACL SQL filters.
5. If named document denied or zero permitted with denied candidates:
   - `DOCUMENT_ACCESS_DENIED` (DENY) per denied document, or `CHAT_RETRIEVAL_DENIED` (DENY).
6. `RETRIEVAL_COMPLETED`, `CONTEXT_ASSEMBLED`, `RESPONSE_DELIVERED` recorded.
7. Denied resources never reach LLM context.

## Document API path
1. Cross-tenant: committed `DOCUMENT_ACCESS_DENIED` reason `cross_tenant`, then 404.
2. Same-tenant ACL denial: committed `DOCUMENT_ACCESS_DENIED` with policy reason, then 404.
3. Allowed: `DOCUMENT_ACCESSED` (ALLOW).

## Authentication path
- Unknown user: `AuthenticationError`, no tenant audit.
- Suspended user: committed `AUTHORIZATION_DENIED` reason `ACCOUNT_SUSPENDED`.

## Persistence
- Denial rows use `record_denial_committed` (separate committed transaction) when the request transaction rolls back.
- Chat in-session denials commit with the turn.