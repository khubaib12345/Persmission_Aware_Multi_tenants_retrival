# Message History Integrity

- History is scoped by conversation ID, tenant ID, and authenticated user.
- Only `COMPLETED` messages are included.
- Messages are ordered chronologically.
- The current user message is not duplicated in history.
- Previous assistant answers are conversation context, not authorized source evidence.