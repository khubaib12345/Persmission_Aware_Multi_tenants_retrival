# SecureRAG Enterprise — Retrieval Context Validation

## Validation before generation

- Retrieved chunk belongs to authenticated tenant (SQL `tenant_id` filter + RLS).
- Document is ACTIVE, not deleted, INDEXED.
- Chunk embedding present and model matches.
- Authorization predicate (`sql_authorization_predicate`) applied in SQL.
- Defence-in-depth policy re-check per candidate.
- Context sufficiency: permitted_count > 0 required; otherwise abstain/deny.

## Frontend panel

Retrieval Context panel now shows: Candidates, Authorized, Relevant, Denied, Sufficient,
Status, Retrieval duration, Policy, Prompt. These correspond to the specific message.

## Failure outcomes displayed

- Out-of-scope refusal
- Missing-information abstention
- Authorization denial
- (Retrieval failure surfaces as an error)
