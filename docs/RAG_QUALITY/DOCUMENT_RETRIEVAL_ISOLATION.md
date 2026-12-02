# Document Retrieval Isolation

- Explicitly named documents are resolved independently per request.
- Retrieval uses the current question, not prior assistant answers.
- Unauthorized or missing documents produce truthful denial or abstention.
- Citations belong only to the current assistant message.