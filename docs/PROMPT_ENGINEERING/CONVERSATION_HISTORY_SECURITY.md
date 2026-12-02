# SecureRAG Enterprise — Conversation History Security

## Rules enforced

1. Previous assistant responses are not source documents.
2. Historical user claims are not verified facts.
3. Prior citations do not auto-authorize source access.
4. Follow-up questions trigger fresh retrieval + authorization.
5. Previous document references are re-authorized before reuse.
6. Out-of-scope questions are not answered using earlier context.
7. History remains tenant- and user-scoped (conversation ownership enforced).

## Implementation

- `prepare_turn()` loads only the owning user's completed turns for that conversation.
- Out-of-scope/mixed/abstention paths do not reuse prior answers as evidence.
- `build_messages()` includes history only for in-scope generation; direct responses bypass
  the LLM entirely.
- New turns always run retrieval with current authorization.
