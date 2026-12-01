# Voice Agent

A multi-tenant voice and chat application built with FastAPI, Next.js, LiveKit, PostgreSQL with pgvector, and Redis.

PostgreSQL stores application data and vector embeddings. Redis handles background jobs, quotas, caching, and live events. There is no SQLite runtime. Knowledge documents use a shared filesystem; recordings use S3-compatible storage. An explicitly configured Neo4j integration can add graph retrieval.

## Start locally

Requirements: Python 3.12, uv, Node.js 22, npm, and Docker.

1. Copy `.env.example` to `.env` and `frontend/.env.local.example` to `frontend/.env.local`.
2. Set real Clerk and LiveKit credentials. Generate persistent `ENCRYPTION_KEY`, `JWT_SECRET_KEY`, and `SUPPRESSION_HASH_KEY` values using the commands in `.env.example`. Keep these keys across restarts.
3. Match `DATABASE_URL`, `DOCKER_DATABASE_URL`, and `POSTGRES_*` credentials. The host database port is **5433**; containers connect to **postgres:5432**.
4. Start PostgreSQL and Redis:

```powershell
docker compose up -d
```

Run these from separate terminals:

```powershell
# API, from backend/
uv sync --locked --group dev --python 3.12
uv run python -m app.db.initialize
uv run uvicorn app.main:app --reload --port 8000
```

```powershell
# Background jobs, from backend/
uv run arq app.workers.arq_worker.WorkerSettings
```

```powershell
# Voice worker, from backend/
uv run python -m voice_worker.main dev
```

```powershell
# Dashboard, from frontend/
npm ci
npm run dev
```

The background worker is required for readiness, campaigns, queued ingestion, post-call processing, retention, and recording recovery. Configure AI providers in Settings, then select those saved configurations in the agent builder. Set the workspace timezone and calling window before outbound dialing.

Both Python processes read the root `.env`, then `backend/.env` if present. Process environment variables take precedence. Frontend public variables are read at build time.

`app.db.initialize` creates a fresh schema and pgvector extension. It preserves existing tables and does not upgrade their columns. Apply the explicit SQL in the [runbook](docs/PRODUCTION_RUNBOOK.md#existing-database-update) before starting this version against an existing database.

## Run the application in Docker

```powershell
docker compose --profile app up -d --build
```

This adds schema initialization, API, background worker, voice worker, and dashboard containers. Cloud LiveKit and S3 remain external unless their local profiles are enabled.

For local media and recording storage, set the internal and public endpoints described in the [runbook](docs/PRODUCTION_RUNBOOK.md), then run:

```powershell
docker compose --profile app --profile local-media --profile local-storage up -d --build
```

Do not use `docker compose down -v` to restart an installation you want to keep: that removes persistent volumes.

## Code layout

```text
backend/
  agent_core/       Shared prompts, workflow, guardrails, dates, provider constants
  app/
    api/            Authentication, HTTP routes, webhooks, WebSockets
    core/           Settings, encryption, errors, logging, metrics
    db/             Models, sessions, fresh schema initialization
    repositories/   Tenant-scoped queries
    schemas/        API validation
    services/       Application workflows and integrations
    workers/        Durable ARQ jobs and recovery
  voice_worker/     LiveKit sessions, provider adapters, voice tools, persistence
frontend/src/
  app/(app)/        Authenticated dashboard pages
  app/embed/        Visitor widget
  components/       Shared interface and feature components
  lib/              API client, types, browser utilities
  store/            Application state
deploy/             Local infrastructure build definitions
docs/               Architecture, API, data, voice, and operations
```

Keep shared agent behavior in `agent_core`, business workflows in services, and database access in repositories. The voice worker uses the same ORM models, retrieval services, and external tool policy as chat.

## Checks

From `backend/`:

```powershell
uv run ruff check app agent_core voice_worker
uv run ruff format --check app agent_core voice_worker
```

From `frontend/`:

```powershell
npm run typecheck
npm run lint
npm run build
```

Tests, migration history, generated graph artifacts, and the old standalone worker project were removed at the project owner's request. Regression checks for the repair work ran from temporary scripts against an isolated restored PostgreSQL database and Redis instance.

## Documentation

- [Architecture and call-flow diagrams](docs/ARCHITECTURE.md)
- [Voice behavior](docs/VOICE_PIPELINE.md)
- [Database design](docs/DATABASE_DESIGN.md)
- [API contracts](docs/API_DESIGN.md)
- [Deployment and operations](docs/PRODUCTION_RUNBOOK.md)
- [Implemented repair scope](implementation.md)
