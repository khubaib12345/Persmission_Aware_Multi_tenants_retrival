# Citation Validation Report

## Rules implemented

1. Only documents whose chunks are in the selected context are cited.
2. Citations correspond to the current assistant message.
3. Citation title matches the database record.
4. Citation section corresponds to verified section metadata.
5. No unrelated retrieval candidates are cited.
6. No source is labelled as supporting when its text does not support the claim.
7. Abstention responses carry no success citations.
8. Source metadata and answer text are kept consistent.

## Behaviour change

When a user explicitly names a document, retrieval now resolves that document and returns
only its chunks. Citations therefore point solely to the named document instead of the
broader candidate set. For general queries, citations remain limited to the chunks
actually selected for context.