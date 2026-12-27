# ADR 0007: IsolationForest for Unsupervised Mismatch Anomaly Scoring

- **Status:** Accepted
- **Context:** Payment reconciliation mismatches are heavily imbalanced (~4% anomalies) and rarely labelled in real bank feeds.
- **Decision:** Use a deterministic `StandardScaler` + `IsolationForest(n_estimators=200, random_state=42)` pipeline outputting normalized `[0, 1]` scores, versioned by SHA-256 content hash.
- **Consequences:** Catches subtle multi-feature anomalies (small-diff skimming, velocity bursts, lag) that naive `diff_ratio` rules miss, while remaining lightweight and reproducible.
