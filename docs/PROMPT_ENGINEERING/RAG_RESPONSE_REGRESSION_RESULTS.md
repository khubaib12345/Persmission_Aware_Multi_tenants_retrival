# RAG Response Regression Results

## Automated checks

- Backend test suite: 53 passed.
- Frontend typecheck: pass.
- Frontend production build: pass.

## Manual verification

- Query naming Document 14 now returns the five-step standard workflow answer cited
  to Document 14.
- Query naming Document 24 returns the same workflow cited to Document 24.
- Unauthorized/unavailable named documents return abstention or denial without LLM
  context construction.
- Out-of-scope and ambiguous questions retain existing refusal/clarification behaviour.

## Remaining limitations

- The small local model (qwen2.5:3b) may still occasionally over-abstain on very long
  contexts; prompt wording mitigates this but does not guarantee extraction.

## Verified in this run

- Visual verification of the frontend retrieval panel performed: Candidates 3,
  Authorized 3, Relevant 3, Context-selected 3, Cited 3, Denied 0, Sufficient yes,
  Status answered, Prompt v3/v1.
- Topical-relevance sufficiency implemented: requires at least one authorized chunk with
  cosine similarity >= `retrieval_relevance_threshold` (0.25).
- Audit/observability linkage verified by request ID (`req_c424c6f462b94d59895ecd62ed84d88c`):
  retrieval event id `6ad525d4-934b-4ca8-b66a-39adb75cbd34`, citation chunk IDs, relevant
  count, context-selected count, and max similarity stored in audit metadata.