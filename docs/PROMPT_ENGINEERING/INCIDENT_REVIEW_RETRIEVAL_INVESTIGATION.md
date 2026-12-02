# Incident Review Retrieval Investigation

## Root cause

The V2 system prompt (`rag_system` version `v2`) did **not** contain the `{context}` placeholder.
`build_messages()` in `backend/app/services/prompts.py` performs
`system_prompt.template.replace("{context}", format_context(chunks))`; because the V2
template had no `{context}` token, the authorized retrieved chunks were silently dropped
from the LLM request. The retrieval layer reported `Sufficient: yes` (8 authorized
chunks) while the model received an empty authorized context and produced the abstention
message.

A secondary issue was that retrieval returned many semantically similar documents and
the exact user-named document was not prioritized, so even after context was restored
the citation list included unrelated documents.

## Document inspection (PostgreSQL, real records)

- `northstar_finance_doc_014` (Payments Incident Review 14): ACTIVE, version 1,
  classification INTERNAL, tenant Northstar, INDEXED, 3 chunks. Chunk 0 contains the
  "Standard workflow" section with the five workflow steps.
- `northstar_finance_doc_024` (Payments Incident Review 24): ACTIVE, version 1,
  classification RESTRICTED, tenant Northstar, INDEXED, 3 chunks. Chunk 0 also contains
  a "Standard workflow" section with the same five steps.

Both documents are accessible to the TENANT_ADMIN test user. Their chunk embeddings are
present and the embedding model matches.

## Retrieval results for the exact query

Query: "Explain the standard workflow described in 'Northstar Financial Group — Payments
Incident Review 14', including the approval and review steps."

Before fix: 32 candidates, 8 authorized, 0 denied. Top result was Document 24
(similarity 0.688) followed by Document 14 (0.678). Context contained the workflow text
but was never inserted into the prompt.

After fix: exact document matching resolves Document 14 and returns only its 3 chunks;
candidate_count = 3, permitted = 3, denied = 0.

## Changes made

1. Added `{context}` (AUTHORIZED CONTEXT block) to the corrected prompt (`SYSTEM_PROMPT_V3`); the defective prompt is preserved as archived `SYSTEM_PROMPT_V2_ORIGINAL`.
2. Backfilled the defective v2 row in existing databases via `ensure_default_prompts()`.
3. Implemented exact document-title/ID resolution in `RetrievalService.search()`; when a
   document is explicitly named and authorized, only its chunks are returned.
4. Threaded named-document status through `RetrievalOutcome` and `ChatService` so
   unavailable/unauthorized named documents abstain or deny without reaching the LLM.
5. Updated the frontend Retrieval Context panel with separate metrics and a warning
   when evidence is available but the answer abstains.

## Verification

- Backend tests: 53 passed.
- Frontend typecheck and production build: pass.
- Manual Ollama run now produces the five-step workflow answer cited to Document 14 with prompt version `v3/v1`.