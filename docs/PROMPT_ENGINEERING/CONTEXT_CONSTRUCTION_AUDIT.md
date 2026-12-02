# Context Construction Audit

## Context assembly path

1. `ChatService.prepare_turn()` loads conversation history (last 10 completed messages).
2. Scope assessment (`assess_scope`) classifies the question.
3. `RetrievalService.search()` returns authorized `RetrievedChunk` objects.
4. `build_messages()` in `prompts.py` renders `format_context(chunks)` into the system
   prompt via `template.replace("{context}", ...)`.
5. History turns (last 6) are appended, then the user question.

## Defect found

The V2 system prompt template lacked the `{context}` token, so `replace()` was a no-op
and the authorized context never reached the LLM. The UI still reported
`Sufficient: yes` because sufficiency is computed from `permitted_count`, not from the
actual prompt payload.

## Diagnostic fields now exposed

- Retrieved chunk IDs, document IDs, titles, section headings
- Authorization status and denial reasons
- Relevant scores
- Context character/token count
- Context sufficiency decision
- Prompt version
- Model/provider
- Named-document resolution status

## Safeguards

- Context is built only from policy-verified chunks.
- Tenant and ACL predicates remain in the retrieval SQL.
- Diagnostic data is limited to content the inspecting administrator is authorized to
  view; no unrestricted debugging endpoint exposing confidential text was added.