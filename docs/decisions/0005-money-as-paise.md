# ADR 0005: Money Stored Strictly as Integer Paise (`BIGINT`)

- **Status:** Accepted
- **Context:** IEEE-754 floating-point cannot represent decimal fractions like `0.10` or `0.20` exactly, causing silent rounding drift in financial totals.
- **Decision:** Store money as `BIGINT` minor units (paise) in PostgreSQL, Python (`Money` dataclass rejects `float` and `bool`), and JSON (`strict=True` in Pydantic). Format to INR (`₹1,23,456.50`) only in display layers.
- **Consequences:** Exact arithmetic everywhere; zero floating-point drift.
