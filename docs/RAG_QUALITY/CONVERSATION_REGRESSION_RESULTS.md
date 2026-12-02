# Conversation Regression Results

Backend test suite: 72 passed.

Manual diagnostic: second-turn history now appears as `[user, assistant, user]`
instead of `[assistant, user, user]`, eliminating the repeated-answer contamination.