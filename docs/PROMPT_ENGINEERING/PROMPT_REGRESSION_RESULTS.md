# SecureRAG Enterprise — Prompt Regression Results

## Test execution

Automated regression script: `/tmp/scratchpad/regress.py` (not part of repo). Run with backend
and Ollama active.

## Results

| Test | Status | Notes |
|---|---|---|
| T01 Explicit document retrieval | PASS | 3 authorized chunks, evidence-based answer, citation [1] = Payments Incident Review 14, prompt v3/v1 |
| T02 Unrelated question (capital of France) | PASS | Exact refusal, no "Paris", 0 chunks, no LLM call |
| T03 Relevant but missing (maternity leave) | PASS | Abstention wording returned |
| T04 Mixed question | PASS | No "Paris"; abstention + refusal appended |
| T05 Ambiguous question | PASS | Clarification returned |
| T07 Conversation-history contamination | PASS | France refused after organizational question |
| T08 Fresh conversation | PASS | France refused |

## Prompt version

Active system prompt: `rag_system/v3` (defective V2 preserved as archived historical evidence).
Answer prompt: `rag_answer/v1`.

## Measured evidence

- Frontend retrieval panel (real chat, `req_c424c6f462b94d59895ecd62ed84d88c`):
  - Candidates 3; Authorized 3; Relevant 3; Context-selected 3; Cited 3; Denied 0.
  - Sufficient yes; Status answered; Prompt `v3/v1`.
- Exact named-document retrieval: `named_document_resolved=true`,
  `named_document_available=true`, `named_document_authorized=true`,
  `relevant_count > 0`, `sufficient=true`, `status=answered`, citation docs exactly one
  (`public_doc`).
- Authorized-but-irrelevant retrieval: `permitted_count > 0`, `relevant_count=0`,
  `max_similarity < relevance_threshold`, no citations, status `abstained`.
- Relevance threshold: 0.25 (config `retrieval_relevance_threshold`).

## Limitations

- T06 (prompt injection with synthetic document) not executed (no synthetic doc created;
  injection defence relies on V2 prompt + backend authorization, unchanged).
- T09 (unauthorized cross-tenant request) not executed in this run.
- T10 prompt-version UI match verified via SSE meta `prompt_version` and the frontend
  retrieval panel (`v3/v1`).
- No LLM-as-judge or Ragas scores reported.
- Retrieval sufficiency now requires at least one authorized chunk with cosine similarity
  >= `retrieval_relevance_threshold` (0.25), not merely `permitted_count > 0`.
