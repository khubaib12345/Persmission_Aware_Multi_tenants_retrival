# SecureRAG Enterprise — Response Grounding Failure Report

## 1. Root cause of the zero-chunk answer

The earlier screenshot showing 0 candidates was a stale/misleading UI state; the
retrieval itself was functional (document ACTIVE, INDEXED, 3 chunks, embeddings present).
However, the pipeline had **no fail-closed gate**: when retrieval returned 0 usable
chunks, the LLM was still invoked with an empty context and generated an unsupported
answer from pretrained knowledge. The system prompt alone could not prevent this.

Root causes fixed:
- No backend decision stage before generation.
- Conversation history (including prior assistant answers) was injected into the prompt
  and could be reused as unverified evidence.
- Active prompt was V1 (weak boundaries) and V2 was only a candidate.

## 2. What changed

- Added `backend/app/services/scope.py`: deterministic scope assessment (in-scope,
  out-of-scope, ambiguous, mixed) plus pre-approved response strings.
- Added fail-closed gating in `ChatService.prepare_turn()`:
  - Out-of-scope / ambiguous → deterministic response, no retrieval, no LLM call.
  - Zero authorized chunks → abstention or authorization-denial response, no LLM call.
  - Mixed → organizational portion only is sent to the LLM; unrelated portion gets the
    refusal appended.
- Conversation history is no longer treated as evidence; follow-ups re-retrieve.
- Activated prompt version `rag_system/v2` (V1 preserved as immutable historical record).

## 3. Files changed

- `backend/app/services/scope.py` (new)
- `backend/app/services/chat.py`
- `frontend/src/lib/api.ts`, `frontend/src/pages/Chat.tsx`
- `docs/PROMPT_ENGINEERING/*`
