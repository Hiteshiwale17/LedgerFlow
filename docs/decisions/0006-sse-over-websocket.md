# ADR 0006: Server-Sent Events (SSE) over WebSocket

- **Status:** Accepted
- **Context:** The dashboard only needs unidirectional live pushes (server → browser) for KPIs and recent event statuses.
- **Decision:** Use SSE (`sse-starlette`) backed by a single shared `StreamBroadcaster` loop instead of one DB loop per client. Client uses exponential reconnect plus a 5s polling fallback.
- **Consequences:** Simpler than WebSockets, works cleanly over standard HTTP proxies, and cleans up disconnected subscribers automatically.
