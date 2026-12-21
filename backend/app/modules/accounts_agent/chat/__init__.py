"""The Accounts Agent's conversational assistant (OpenAI).

It EXPLAINS what the deterministic Accounts Agent has recorded and what approved documents say. It decides nothing and
changes nothing: the model is given a fixed set of read-only functions that run through the same backend services and
permission checks as the app's own screens, and no function that writes. See docs/ACCOUNTS_AGENT_ASSISTANT.md."""
