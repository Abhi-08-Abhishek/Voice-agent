# System Architecture

## 1. Runtime Topology (Modular Monolith + Purpose-Built Workers)

To avoid microservice overhead while isolating real-time audio from HTTP request handling and outbound dialer spikes, the platform uses **three backend processes** sharing domain models and configuration, plus a Next.js SaaS frontend:

```mermaid
flowchart TB
    User["SaaS User (Next.js Dashboard)"] -->|REST / WebSocket| API["FastAPI Control Plane"]
    BrowserCaller["Browser Sandbox (WebRTC)"] <-->|Audio| LK["LiveKit Server (WebRTC + SIP)"]
    PSTN["Customer PSTN Phone"] <-->|SIP / RTP| Twilio["Twilio Elastic SIP Trunk"]
    Twilio <-->|SIP Trunk| LK

    LK <-->|Audio + Events| Worker["LiveKit Voice Agent Worker (AgentSession)"]
    LK -->|Audio Egress| S3["Encrypted Object Storage (S3 / MinIO)"]

    API <--> PG["PostgreSQL 16 + pgvector"]
    API <--> Redis["Redis 7 (Cache / Idempotency / ARQ)"]
    Worker <--> PG
    Worker <--> Redis

    ARQ["ARQ Background Worker (Dialer / RAG / Post-Call MCP)"] <--> PG
    ARQ <--> Redis
    ARQ -->|Dispatch Outbound Call| LK

    Worker -->|OTel Traces| Langfuse["Langfuse + OTel Collector"]
    Worker -->|RAG Query| PG
    Worker -->|Scoped Tools| MCP["External MCP Servers (CRM / Gmail / Sheets / Calendar)"]
```

## 2. Component Responsibilities

1. **FastAPI Control Plane (`backend/`)**
   - JWT auth, Argon2id hashing, RBAC (`owner`, `admin`, `operator`, `viewer`), and organization tenant isolation.
   - CRUD APIs for Agents (with `agent_versions`), Encrypted Provider Credentials, Twilio SIP Trunks, Knowledge Bases, Leads, Campaigns, Call History, and Analytics.
   - LiveKit WebRTC token issuance for browser testing (`/api/v1/sandbox/session`).
   - WebSocket hub fanning out live transcript segments & stage changes from Redis Pub/Sub to the Live Calls UI.
   - Verified Twilio & LiveKit webhook ingestion.

2. **LiveKit Voice Agent Worker (`worker-voice/` — Phase 2)**
   - Runs `livekit-agents >= 1.x` (`AgentSession`).
   - Loads DB-driven `AgentVersion` + `TelephonyTrunk` + decrypted provider credentials on session start.
   - Executes real-time audio pipeline: VAD, semantic turn detection, streaming STT → LLM / Workflow → streaming TTS, and barge-in cancellation.
   - Executes fast read tools (RAG search, calendar availability) in-call and enqueues slow consequential writes (Gmail, Google Sheets, CRM sync) onto ARQ with idempotency keys.

3. **ARQ Background Worker (`backend/app/workers/arq_worker.py` — Phase 3/5)**
   - Launched via `uv run arq app.workers.arq_worker.WorkerSettings` cleanly reusing domain models, cipher, and ingestion services.
   - **Knowledge Ingestion:** Parses uploaded docs, chunks text, generates embeddings, and upserts into `knowledge_chunks` (`pgvector`).
   - **Campaign Dialer:** Evaluates calling windows, consent, DND/suppression, attempt caps, and SIP trunk CPS limits before invoking LiveKit SIP outbound calls.
   - **Post-Call Processor & Reaper:** Persists outcomes, executes async MCP/CRM updates, and reaps stale/orphaned active call records.

4. **Next.js Frontend (`frontend/` — Phase 2+)**
   - Clean light-mode SaaS dashboard built with App Router, React, TypeScript, and Tailwind CSS.

## 3. Twilio Elastic SIP ↔ LiveKit SIP Integration

- LiveKit acts as the WebRTC/SIP media bridge; Twilio terminates PSTN numbers.
- **Inbound Calls:** Twilio number → Twilio Elastic SIP Trunk Origination → LiveKit Inbound Trunk + Dispatch Rule → assigns room & dispatches `AgentSession` with `Participant.Kind.SIP` metadata (`sip.phoneNumber`, `sip.callID`).
- **Outbound Calls:** ARQ Dialer validates compliance gate → creates `CallSession` → calls LiveKit `CreateSIPParticipant` using `TelephonyTrunk` config → Twilio Elastic SIP Termination → customer phone.
- **Human Handoff:**
  - *SIP Transfer:* `TransferSIPParticipant` (cold or warm transfer to human agent PSTN/SIP URI).
  - *Browser Takeover:* Supervisor joins the LiveKit room from the Live Calls dashboard via WebRTC.
- **Recordings:** LiveKit Egress records room audio directly to S3/MinIO (`SSE-S3` / KMS encrypted), storing only metadata + presigned playback URLs in `call_recordings`.

## 4. Security & India Regulatory Boundaries

- **Secrets:** Provider API keys & Twilio Auth Tokens encrypted with `ENCRYPTION_KEY` (Fernet locally; KMS envelope ready for production). Never exposed in plaintext via API or logs.
- **Tenant Isolation:** Every business table includes `organization_id`; all repository queries enforce `organization_id == current_user.organization_id`.
- **India Compliance (`ap-south-1`):**
  - Pin LiveKit media nodes, S3 buckets, and SIP regional endpoints to India (`ap-south-1` Mumbai) when serving Indian `+91` PSTN traffic.
  - Pre-call compliance gate checks explicit `consent_records`, `suppression_list`, IST/lead-timezone calling hours, and `campaign_type` (`promotional_140`, `transactional_160`, `internal_test`) + `dlt_entity_id`.
  - Agents disclose AI identity in greetings and honor instant opt-out via voice intent or DTMF `Press 9`.
  - DPDP Act 2023 support: retention windows and PII redaction/erasure tasks on leads, transcripts, and recordings.
