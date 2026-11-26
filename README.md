# Enterprise AI Voice Sales Agent Platform

Production-grade multi-tenant AI Voice Sales Agent platform powered by **LiveKit Agents (`1.x`)**, **Twilio Elastic SIP**, **FastAPI**, **PostgreSQL (`pgvector`)**, **Redis (`ARQ`)**, **Streaming STT/TTS (Sarvam AI, Deepgram, Cartesia, ElevenLabs)**, and **Next.js**.

## Documentation

- Master Specification & Phased Plan: [implementation.md](implementation.md)
- System Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Voice Pipeline & Latency Strategy: [docs/VOICE_PIPELINE.md](docs/VOICE_PIPELINE.md)
- Database Design: [docs/DATABASE_DESIGN.md](docs/DATABASE_DESIGN.md)
- API Contracts: [docs/API_DESIGN.md](docs/API_DESIGN.md)
- Production Deployment & Compliance Runbook: [docs/PRODUCTION_RUNBOOK.md](docs/PRODUCTION_RUNBOOK.md)

## Quick Start (Phases 0–6)

1. **Start infrastructure (PostgreSQL + pgvector, Redis, MinIO):**
   ```bash
   docker compose up -d
   ```

2. **Configure environment variables:**
   ```bash
   cp .env.example .env
   # Fill JWT_SECRET_KEY, ENCRYPTION_KEY (Fernet), LIVEKIT_* credentials, and optional TWILIO_* / S3_* settings for PSTN SIP & recordings
   ```

3. **Run database migrations & start FastAPI backend (`backend/`):**
   ```bash
   cd backend
   uv sync --python 3.12
   uv run alembic upgrade head
   uv run uvicorn app.main:app --reload --port 8000
   ```

4. **Optional: Start the ARQ background worker (`backend/`) when `ARQ_ENABLED=true`:**
   ```bash
   cd backend
   uv run arq app.workers.arq_worker.WorkerSettings
   ```

5. **Start the LiveKit Voice Agent worker (`worker-voice/`):**
   ```bash
   cd worker-voice
   uv sync --python 3.12
   uv run python -m app.main dev
   ```

6. **Start the Next.js SaaS dashboard (`frontend/`):**
   ```bash
   cd frontend
   cp .env.local.example .env.local
   npm install
   npm run dev
   ```

7. **Run lint & automated tests:**
   ```bash
   cd backend && uv run ruff check app tests && uv run pytest -v
   cd worker-voice && uv run ruff check app tests && uv run pytest -v
   cd frontend && npm run typecheck && npm run lint && npm run build
   ```
