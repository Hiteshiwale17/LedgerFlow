# ADR 0008: Chronological Time-Based Train/Test Split

- **Status:** Accepted
- **Context:** Payment fraud patterns and amounts drift over time; random splitting leaks future records into training.
- **Decision:** Train strictly on the oldest 70% by timestamp, choose threshold on the training split only, and evaluate on the newest 30% (`assert max(train_ts) < min(test_ts)`).
- **Consequences:** Mirrors real production deployment where future data is never available during training.
