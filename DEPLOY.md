# Deploying LedgerFlow

This guide prepares you to deploy LedgerFlow to a free-tier managed cloud host (**Render**, **Railway**, or **Fly.io**). Free-tier limits change often — **always verify current limits on the host's pricing page** before deploying.

## Option A: Render (Single Web Service + Managed PostgreSQL)

1. Push this repository to GitHub (confirm `.env` is **not** committed).
2. In Render, create a **PostgreSQL 16** database (**New → PostgreSQL**). Copy its **Internal Database URL**.
3. Create a **Web Service** (**New → Web Service**) pointing at your GitHub repo.
   - Render detects **`render.yaml`** automatically, or select **Runtime: Docker** (`./Dockerfile`).
4. Set the Environment Variables below:

| Variable | Value | Notes |
|---|---|---|
| `DATABASE_URL` | `<Render Internal Database URL>` | `postgres://` is auto-converted to `postgresql+asyncpg://` |
| `WORKER_EMBEDDED` | `true` | Runs the worker inside the API container on single-service hosts |
| `ADMIN_KEY` | `<strong-random-string>` | Locks Simulator, DLQ replay, ingestion & reconciliation writes |
| `ENVIRONMENT` | `production` | Structured JSON logs |
| `ENABLE_DOCS` | `false` | Optional: disable `/docs` in production |
| `CORS_ORIGINS` | `https://your-service.onrender.com` | Lock CORS to your own origin |
| `SIMULATOR_MAX_RATE` | `100` | Protects free-tier CPU/DB |
| `SIMULATOR_MAX_SECONDS` | `120` | Caps public demo runs |
| `RATE_LIMIT_PER_SECOND` | `25` | Token-bucket protection on `POST /v1/events` |
| `LOG_FORMAT` | `json` | Structured JSON logs |
| `LOG_LEVEL` | `INFO` | Standard level |

5. Deploy! The container entrypoint automatically runs `alembic upgrade head` before starting `uvicorn`.
6. Once live, open the service **Shell** tab and seed demo data once:
   ```bash
   ledgerflow seed-demo --count 1000
   ```
   *(Cold-start note: free web services sleep after inactivity; the first request can take 30–60s to wake up while the UI shows **Reconnecting** and falls back to 5s polling until SSE resumes.)*

## Option B: Fly.io (Separate `api` + `worker` Process Groups)

1. Install `flyctl` and run `fly launch --no-deploy` (uses `fly.toml`).
2. Attach Fly Postgres (`fly postgres create` → `fly postgres attach <db>`).
3. Set secrets (`fly secrets set ADMIN_KEY=<strong-random-string> CORS_ORIGINS=https://<app>.fly.dev`).
4. Run `fly deploy` (launches `api` and `worker` process groups using the same Docker image with `WORKER_EMBEDDED=false`).
5. Seed once: `fly ssh console -C "ledgerflow seed-demo --count 1000"`.

## Post-Deploy Verification Checklist

- [ ] Dashboard loads cleanly at `https://<your-url>/` (light and dark mode both readable).
- [ ] `GET /health` returns `200 {"status":"ok", ...}`.
- [ ] `GET /ready` returns `200 {"status":"ready","database":"connected"}`.
- [ ] `GET /docs` behaves according to `ENABLE_DOCS` (`404` if `false`).
- [ ] **Simulator** page shows the **locked** banner without `X-Admin-Key`; entering the key via the lock icon unlocks it.
- [ ] Seeded events, balanced ledger (`DEBIT = CREDIT`), reconciliation run, anomaly baseline table, and drift cards are all visible.
- [ ] Run `ledgerflow doctor` in the host shell — all 8 checks show `PASS`.
