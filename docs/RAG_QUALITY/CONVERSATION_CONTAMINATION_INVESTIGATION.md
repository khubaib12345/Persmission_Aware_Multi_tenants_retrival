# Conversation Contamination Investigation

## Root cause

History rows were loaded with `ORDER BY created_at DESC` and then reversed in Python.
When two messages in the same turn shared the same `created_at` timestamp, the
database tie-break was unspecified. The reversal then produced
`[assistant, user]` instead of `[user, assistant]`.

As a result, the LLM received the previous assistant answer immediately before
the current user question, which caused the model to repeat or continue the
earlier answer instead of answering the new question.

## Fix

- Load history in ascending time order.
- Stabilize ties so `USER` precedes `ASSISTANT` within a turn.
- Set explicit `created_at` values when creating user and assistant messages.
- Preserve chronological order in `build_messages`.

No tenant isolation, RBAC, RLS, or document ACL changes were made.