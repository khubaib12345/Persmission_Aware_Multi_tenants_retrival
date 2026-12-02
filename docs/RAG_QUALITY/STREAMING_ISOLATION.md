# Streaming Isolation

- Each assistant response uses a separate request ID and assistant message ID.
- Streamed text is reset at the start of every request.
- Late or stale SSE events cannot overwrite a new response.
- Switching conversations clears stream state and loads that conversation's messages.