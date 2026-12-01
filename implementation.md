# Implementation status

This file records the repair scope. Runtime details live in [architecture](docs/ARCHITECTURE.md); setup and database updates live in the [runbook](docs/PRODUCTION_RUNBOOK.md).

## Repairs implemented

| Area | Result |
| --- | --- |
| Tenant provisioning | Verified primary email, fresh organizations, no account reassignment, concurrent first-login handling |
| Widget identity | Visitor-scoped tokens, owned conversations, no shared sentinel lead or claimed-contact memory lookup |
| External tools | One chat/voice policy registry, explicit permissions, validated arguments, timeout and durable idempotency |
| Human approval | Tenant and role-scoped review queue, exact stored arguments, expiry and atomic execution claim |
| Outbound dispatch | One LiveKit SIP path carrying selected agent version and campaign metadata |
| Inbound dispatch | Shared resolver, configured active agent, unambiguous trunk, concurrent creation protection |
| Campaign capacity | Locked lead claims, shared trunk capacity, atomic calls-per-second limits, no retry of unknown outcomes |
| Widget abuse limits | Request and daily quotas, voice capacity, Redis failure blocks new reservations |
| Business outcomes | Awaited bookings and opt-outs, transfer acceptance separate from request, no fabricated calendar slots or email success |
| Dates | Tenant/lead timezone, explicit times, invalid/past/DST ambiguity rejection |
| Provider configuration | Active exact provider selection, real verification, supported options forwarded, unsupported combinations rejected |
| Chat-to-voice | Bounded owned chat history included as untrusted context |
| Memory identity | Lead-scoped retrieval, direction-aware customer number, anonymous memory consolidation blocked |
| Post-call processing | Durable ARQ jobs, heartbeat and recovery, per-call duplicate guards, no per-turn QA/consolidation |
| Knowledge retrieval | Saved score thresholds retained, bounded vector candidates, shared chat/voice retrieval, embedding validation |
| Privacy | All memory tiers and derived payloads cleared, suppression digests remain usable, remote deletion retry with pending counts |
| Recordings | Durable pending requests, egress reconciliation before retry, playback after file confirmation, encryption left unknown |
| Metrics and costs | Bounded route/method labels, usage counters preserved, unavailable cost represented by NULL |
| Runtime configuration | Required PostgreSQL/Redis endpoints and persistent signing/encryption/suppression keys |
| Structure and deployment | Shared backend package, old worker/test/migration/generated folders removed, pinned container builds and optional local media/storage profiles |

## Configuration required

Save valid AI provider accounts and select them explicitly for each agent. Realtime providers also need a text `chat_model`. Set workspace timezone and calling hours. Configure the inbound agent on each inbound trunk and SIP authentication or an existing externally managed LiveKit trunk for outbound service. Configure webhook delivery and storage before relying on recordings.

Fresh installations initialize from ORM models. Existing installations require the explicit SQL update in the runbook. Tests and migration files remain outside the codebase as requested; temporary regression checks use a restored database and isolated Redis.

External OAuth consent, real provider audio, paid carrier calls, and production network routing still require an end-to-end environment and an authorized recipient. No dummy data or fabricated success substitutes for those checks.

## Local verification

The repair was checked with 118 regression and configuration assertions using real isolated PostgreSQL/pgvector and Redis, plus actual MinIO object operations, egress webhook unit conversion, API contract checks, fresh schema creation, and restored-schema parity. Ruff, frontend typechecking, linting, and production builds validate the source. API and ARQ container readiness and voice imports/VAD loading were exercised without calling customers or paid AI endpoints.

The existing local database was backed up before its three non-destructive schema updates. Temporary validation databases and containers are removed after checks; backups remain outside the repository.
