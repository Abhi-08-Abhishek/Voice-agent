# Production Deployment & Operations Runbook

This runbook documents production readiness, security hardening, India TRAI/DPDP compliance workflows, and incident recovery for the **Enterprise AI Voice Sales Agent Platform**.

---

## 1. Environment & Secret Management

Set `APP_ENV=production` across all backend, ARQ worker, and LiveKit voice worker containers.

### Mandatory Production Secrets (Never Reuse Dev Defaults)
- **`JWT_SECRET_KEY`**: Minimum 64 random bytes (`openssl rand -hex 48`). FastAPI startup validation rejects placeholder or short keys when `APP_ENV=production`.
- **`ENCRYPTION_KEY`**: 32-byte URL-safe base64 Fernet key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). Stored in KMS / AWS Secrets Manager and injected at container boot. Protects all tenant LLM/STT/TTS/MCP credentials and Twilio SIP trunk auth tokens at rest.
- **`LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET`**: Dedicated LiveKit Cloud or self-hosted LiveKit SIP cluster credentials. Set `LIVEKIT_WEBHOOK_AUTH_VERIFY=true`.
- **`TWILIO_AUTH_TOKEN` / `TWILIO_WEBHOOK_AUTH_VERIFY=true`**: Per-trunk or fallback HMAC-SHA1 signature verification enforced on `/api/v1/webhooks/twilio`.
- **India Data Residency (`ap-south-1`)**: Configure `S3_REGION=ap-south-1` and `S3_BUCKET_RECORDINGS` with SSE-KMS encryption and IAM least privilege (`s3:PutObject`, `s3:GetObject`, `s3:DeleteObject`).

---

## 2. Database, Redis & Migrations

1. **PostgreSQL 16 + `pgvector`**:
   - Apply migrations before rolling out new application containers:
     ```bash
     cd backend && uv run alembic upgrade head
     ```
   - Maintain an HNSW index on `knowledge_chunks.embedding` for sub-150ms hybrid RAG retrieval.
   - Configure automated daily snapshots + Point-In-Time Recovery (PITR) in `ap-south-1`.
2. **Redis 7 + ARQ Worker (`backend/app/workers/arq_worker.py`)**:
   - Start dedicated ARQ workers (`ARQ_ENABLED=true`):
     ```bash
     cd backend && uv run arq app.workers.arq_worker.WorkerSettings
     ```
   - Scheduled ARQ cron jobs:
     - `poll_running_campaigns`: Every minute — enforces trunk `cps_limit`, org/campaign concurrency caps, and pre-dial compliance checks.
     - `reap_stale_calls`: Every 15 minutes — closes calls orphaned > 2 hours and reconciles retryable campaign leads.
     - `dpdp_retention_sweep`: Daily at `02:30 UTC` — enforces `Organization.data_retention_days` and `CallRecording.retention_until` expiry.

---

## 3. Telephony (Twilio Elastic SIP ↔ LiveKit SIP) & Voice Worker Scaling

- Configure TLS + SRTP media encryption on Twilio Elastic SIP Termination & Origination URIs.
- Ensure TRAI DLT registrations (`Organization.dlt_entity_id` and `Campaign.dlt_template_id`) are populated before launching `promotional_140` or `transactional_160` campaigns.
- Scale LiveKit Voice Worker (`worker-voice`) horizontally behind LiveKit Cloud / Kubernetes HPA targeting max ~70% CPU per pod so real-time VAD/turn-detection jitter stays below 20ms.

---

## 4. Observability, Health Probes & Alerting

- **Liveness Probe:** `GET /api/v1/health/live` (200 OK if process is responsive)
- **Readiness Probe:** `GET /api/v1/health/ready` (verifies Postgres `SELECT 1` and Redis `PING`; returns `503` when dependencies are degraded)
- **Prometheus Scrape Endpoint:** `GET /api/v1/metrics`
  - Key metrics exposed:
    - `voice_platform_http_requests_total{method,path,status}`
    - `voice_platform_http_request_duration_seconds_bucket`
    - `voice_platform_active_calls`
    - `voice_platform_running_campaigns`
    - `voice_platform_pending_call_jobs`
- **Recommended Alerts:**
  - Any `5xx` rate > 1% over 5 minutes
  - Readiness probe failures (`503`) > 2 consecutive checks
  - `voice_platform_active_calls` stuck high while `worker-voice` pod count = 0
  - Median P95 turn latency > `1500ms` in Analytics or Langfuse

---

## 5. DPDP Act 2023 Compliance & Incident Response

1. **Right to Erasure (`POST /api/v1/leads/{lead_id}/erase`):**
   - Available to `owner` and `admin` roles via API or **DPDP Erase** button on `/leads`.
   - Anonymizes `leads`, clears `from_number`/`to_number` on `call_sessions`, redacts `transcript_segments`, clears `call_qualifications` and `call_outcomes`, cancels `callback_schedules`, redacts `consent_records`, soft-deletes & issues S3 `DELETE` for `call_recordings`, stops queued `campaign_leads`, and writes a non-PII `lead.dpdp_erase` entry in `audit_events`.
2. **Automated Retention Sweeps:**
   - Verified daily by `dpdp_retention_sweep` ARQ cron and manually triggerable via `POST /api/v1/leads/compliance/retention-sweep`.

---

## 6. Pre-Release Verification & Load Testing

```bash
# Backend lint + unit/integration tests
cd backend && uv run ruff check app tests && uv run pytest -v

# Voice worker lint + multilingual simulation harness
cd worker-voice && uv run ruff check app tests && uv run pytest -v

# Frontend typecheck, lint, and production build
cd frontend && npm run typecheck && npm run lint && npm run build

# Async API concurrency benchmark against staging/local instance
cd backend && uv run python ../scripts/load_test_api.py --base-url http://localhost:8000 --concurrency 25 --requests 200
```
