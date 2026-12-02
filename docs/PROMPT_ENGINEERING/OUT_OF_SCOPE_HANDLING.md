# SecureRAG Enterprise — Out-of-Scope Handling

## Policy

Questions unrelated to organizational documents, policies, procedures, or internal
business knowledge are refused by the application before any LLM call.

Refusal text (exact):

"I'm designed to assist with questions about your organization's documents, policies,
procedures, and internal knowledge. I can't provide general-purpose answers outside
that scope. Please ask a question related to your organization's information."

## Implementation

- `assess_scope()` in `backend/app/services/scope.py` classifies the question using
  organizational keywords and out-of-scope phrases.
- `ChatService.prepare_turn()` returns a `direct_response` for out-of-scope questions;
  `stream_turn()` emits it as a token and finalizes without invoking the provider.
- No retrieval is performed for out-of-scope questions.
- Previous conversation context cannot turn an out-of-scope question into an in-scope one.

## Verification

- "What is the capital of France?" → refusal, no "Paris", 0 chunks, no LLM call.
- Same result in a fresh conversation and after an organizational question.
