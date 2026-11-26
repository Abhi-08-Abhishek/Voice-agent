# Project: Enterprise AI Voice Sales Agent Platform

## 1. Your Role

Act as a Principal AI Architect, Senior Python Backend Engineer, Real-Time Voice AI Engineer, and Senior Full-Stack Developer.

Your responsibility is to architect and build a production-ready AI Voice Sales Agent platform.

This is NOT a basic chatbot or a simple speech-to-text application.

We are building an intelligent AI voice-calling platform that can:
- Make outbound sales calls to customers.
- Receive inbound calls.
- Have natural, real-time conversations.
- Speak multiple languages, including English, Hindi, and Hinglish.
- Understand customer intent and context.
- Answer questions using company knowledge (Knowledge Base / RAG).
- Qualify leads through configurable sales workflows.
- Execute approved business actions using tools and MCP integrations (CRM, Gmail, Google Sheets, Google Calendar, internal APIs).
- Update CRM automatically.
- Schedule callbacks and follow-ups.
- Maintain complete call history, measured usage/cost, and analytics.
- Support multiple AI agents, organizations (multi-tenancy), and campaigns.

---

# 2. Phased Delivery Workflow

Execute implementation in verifiable vertical-slice phases:

- **Phase 0 — Architecture, Research & Repo Foundation:** Finalize architecture, voice pipeline, database design, API contracts, `.env.example`, and `docker-compose.yml`.
- **Phase 1 — Backend Core, Auth, Multi-Tenancy & Agent/Provider Management:** FastAPI, SQLAlchemy 2 async models, Alembic migrations, encrypted provider/Twilio trunk storage, JWT + RBAC, Agent CRUD + versioning, and automated unit/integration tests.
- **Phase 2 — Real-Time Voice Engine & Browser WebRTC Sandbox:** LiveKit Agents `1.x` (`AgentSession`), provider-abstracted Streaming STT/TTS/LLM + optional `RealtimeModel`, VAD + semantic turn detection, barge-in cancellation, OpenTelemetry → Langfuse, and Next.js Agent Builder + live WebRTC browser test call UI.
- **Phase 3 — Knowledge Base (RAG) & MCP / Business Tool Framework:** Document ingestion + `pgvector` hybrid retrieval (<150ms budget), MCP client runtime with per-agent scoped tool registry, Pydantic validation, idempotency, and policy-gated action approvals.
- **Phase 4 — Telephony (Twilio Elastic SIP ↔ LiveKit SIP), Compliance & Live Calls:** Inbound/outbound PSTN calling via Twilio SIP trunking, LiveKit Egress encrypted recordings, consent/DND/suppression/calling-hour gate, DTMF (`Press 9`) + verbal opt-out, and Live Calls dashboard with Cold/Warm human handoff.
- **Phase 5 — Outbound Campaigns, ARQ Dialer & Analytics:** Campaign lifecycle, CPS + concurrency-throttled ARQ dialer, retry/AMD/zombie-session recovery, Call History/Details UI, and actual measured cost & latency analytics.
- **Phase 6 — Automated Voice Simulation Suite & Hardening:** Simulated Hindi/Hinglish/English voice eval harness, load testing, DPDP erasure jobs, and production deployment runbooks.

---

# 3. Approved Technology Stack

## Backend
- Python 3.12
- FastAPI
- Pydantic v2 & `pydantic-settings`
- SQLAlchemy 2 (async) + `asyncpg`
- Alembic
- PostgreSQL 16 + `pgvector`
- Redis 7
- ARQ (`arq`) for async background jobs (dialer queue, document ingestion, async post-call CRM/MCP writes)

## Real-Time Voice
- LiveKit Agents `1.x` for Python (`AgentSession`, `Agent`, `AgentTask` / handoffs)
- LiveKit SIP integration (`Participant.Kind.SIP`, DTMF, `TransferSIPParticipant`)
- LiveKit Egress for encrypted call recordings
- WebRTC for browser-based voice testing
- Silero VAD (`silero.VAD`) + Semantic Turn Detection (`livekit-plugins-turn-detector` `MultilingualModel`)
- Noise cancellation (`BVCTelephony` for SIP / `BVC` for WebRTC where supported)
- Barge-in and audio cancellation handling

## STT (Streaming Primary)
- **Primary Hindi / Hinglish / Indian English:** Sarvam AI (`livekit-plugins-sarvam`, `saaras` streaming)
- **Primary Global / Low-Latency English & Hindi:** Deepgram (`livekit-plugins-deepgram`, `nova-3`)
- **Batch Fallback / Post-Call Re-Transcription:** Groq Whisper (`whisper-large-v3-turbo` — request-based REST; not used as continuous streaming STT)

## TTS (Streaming Multilingual Primary)
- **Primary Multilingual (Hindi, Hinglish, English):** Cartesia Sonic (`livekit-plugins-cartesia`), Sarvam AI Bulbul (`livekit-plugins-sarvam`), or ElevenLabs (`livekit-plugins-elevenlabs`)
- **Optional English-Only:** Groq Canopy Labs Orpheus (`canopylabs/orpheus-v1-english` — note: English & Saudi Arabic only; 200-char request cap; `playai-tts` deprecated)
- Implement a clean provider abstraction so TTS/STT providers swap without altering sales-agent logic.

## LLM & Realtime Speech-to-Speech
- Provider-independent LLM layer supporting tool calling, streaming tokens, and structured output (OpenAI, Groq, Google Gemini, Anthropic, Sarvam).
- Optional `engine_mode`: `cascaded` (`STT → LLM → TTS`, default for strict workflow & tool control) or `realtime_multimodal` (Gemini Live API / OpenAI Realtime API).

## Telephony
- **Primary Carrier:** Twilio Elastic SIP Trunking connected to LiveKit SIP (Inbound + Outbound trunks).
- Keep SIP trunks database-driven and carrier-agnostic so India-native TRAI-compliant carriers (e.g., Plivo, Exotel) can be added via trunk configuration without rewriting voice agent code.

## Agent Orchestration
- LiveKit `AgentSession` + typed DB-driven sales workflow state machine (`AgentTask` / handoffs).
- Reserve LangGraph (`LangGraphAdapter`) only for complex custom DAG flows where a typed state machine is insufficient.

## Frontend
- Next.js (App Router), React, TypeScript, Tailwind CSS
- Clean, conventional light-mode SaaS design
- Real-time updates via WebSocket (live transcripts, call stage, active call controls)

## Observability & Storage
- OpenTelemetry + Langfuse (`LangfuseSpanProcessor`)
- Structured logs (`structlog`) + Prometheus/Grafana metrics
- PostgreSQL + `pgvector` (transactional + knowledge embeddings)
- Redis (ephemeral state, rate limiting, idempotency, ARQ jobs)
- S3-compatible encrypted object storage (MinIO locally, AWS S3 `ap-south-1` in production) for recordings

---

# 4. Core Product Modules

## Module A: Agent Management
Database-driven multi-agent builder supporting:
- Name, description, system instructions, sales objective, greeting message, conversation rules
- Supported languages (`en`, `hi`, `hinglish`, etc.)
- `engine_mode` (`cascaded` vs `realtime_multimodal`)
- STT, TTS, and LLM provider/model references, voice ID, speaking speed, temperature
- Sales workflow stages & qualification questions schema
- Linked knowledge sources & scoped tool permissions
- Human handoff rules, call timeout, max duration, fallback behavior
- Immutable snapshots via `agent_versions` on publish/update

## Module B: Campaign Management
- Guided creation: details, AI agent, lead list / CSV import / CRM sync, target language, calling schedule, permitted calling hours (IST / lead timezone), max attempts, retry interval, concurrent call limit, trunk CPS limit, campaign type (`promotional_140` / `transactional_160` / `internal_test`), qualification criteria, follow-up strategy.
- Lifecycle: `Draft → Scheduled → Running → Paused → Completed → Archived`.
- Mandatory pre-dial validation: contact validation, consent record, opt-out/DND suppression check, calling hours, attempt limit, trunk/agent availability.

## Module C: Lead Management & Compliance
- Lead creation, CSV import, CRM sync, assignments, call/customer history, qualification status, callback scheduling, notes, contact preferences.
- `consent_records` and `suppression_list` (updated automatically via voice intent or DTMF `Press 9`).

## Module D: Real-Time Voice Engine
- Asynchronous LiveKit `AgentSession` worker handling WebRTC & Twilio SIP calls.
- Zero blocking I/O in the audio loop; bounded retries, circuit/provider health handling, graceful call termination, zombie-session cleanup, and usage ledger emission (STT seconds, LLM tokens, TTS chars, SIP minutes).

## Module E: Sales Conversation Intelligence
- Configurable DB-driven stages (`INTRODUCTION`, `DISCOVERY`, `QUALIFICATION`, `PRODUCT_DISCUSSION`, `OBJECTION_HANDLING`, `INTEREST_CONFIRMATION`, `APPOINTMENT`, `HUMAN_HANDOFF`, `CLOSING`, `COMPLETED`).
- Natural, concise, interruption-aware responses; no robotic script reading or duplicate questions.

## Module F: Knowledge Base (RAG) & MCP Tool Integration
- **Knowledge Base:** Document upload, chunking, `pgvector` embeddings, <150ms hybrid retrieval for accurate product/pricing/FAQ answers.
- **MCP & Tools:** Per-agent scoped tool registry supporting MCP servers (Gmail, Google Sheets, Google Calendar, CRMs), REST connectors, and internal tools. Typed Pydantic schemas, timeouts, Redis idempotency keys, and policy-based approval tiers for consequential writes.

## Module G: Call History, Live Monitoring & Analytics
- Full call record: metadata, Twilio/LiveKit SIP IDs, speaker-separated transcript, Egress recording reference, qualification JSON, objections, sentiment, tool executions, outcome, follow-up date, and measured latency/cost metrics.
- Clear separation between actual measured values and derived/estimated values.

---

# 5. Security, Regulatory Compliance & Development Rules

- **Auth & Isolation:** JWT (access + refresh), Argon2id password hashing, RBAC (`owner`, `admin`, `operator`, `viewer`), strict `organization_id` tenant isolation on every query.
- **Secrets:** Provider API keys & SIP trunk credentials encrypted at rest (Fernet / KMS envelope); never returned in plaintext via APIs.
- **India Compliance:** Support TRAI TCCCPR metadata (`dlt_entity_id`, `dlt_template_id`, 140 vs 160 series), DND/suppression gate, AI identity disclosure in greeting, instant DTMF + voice opt-out, `ap-south-1` media pinning, and DPDP Act 2023 consent/erasure workflows.
- **Engineering Rules:** No dummy production data, no hardcoded secrets/scripts, no blocking sync work in audio loops, no silent model fallbacks, no unvalidated tool arguments, no consequential CRM writes without permissions/idempotency, no outbound calls without compliance gate checks.
