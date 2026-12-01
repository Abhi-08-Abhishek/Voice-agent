# Database design

PostgreSQL with pgvector is the application database. SQLAlchemy models in `backend/app/db/models` define the schema. `app.db.initialize` creates a fresh installation; the [runbook](PRODUCTION_RUNBOOK.md#existing-database-update) contains the explicit update for older installations.

## Tables

| Model module | Tables |
| --- | --- |
| `agent` | `agents`, `agent_versions`, `agent_knowledge_sources`, `agent_tool_permissions` |
| `call` | `call_jobs`, `call_sessions`, `transcript_segments`, `call_recordings`, `call_outcomes`, `call_qualifications`, `tool_executions`, `call_usage_metrics`, `call_appointments` |
| `crm` | `leads`, `consent_records`, `suppression_list`, `campaigns`, `campaign_leads`, `callback_schedules` |
| `identity` | `organizations`, `users`, `audit_events` |
| `knowledge` | `knowledge_sources`, `knowledge_documents`, `knowledge_chunks`, `faq_cache_entries` |
| `memory` | `lead_memory_profiles`, `lead_memory_semantics`, `lead_memory_episodics`, `lead_memory_deals` |
| `provider` | `provider_configurations`, `telephony_trunks` |

## Ownership and integrity

Tenant-owned records carry `organization_id`; repositories and mutation services must filter it before using a supplied ID. Foreign keys preserve relationships, and UUIDs identify entities. Application timestamps use UTC. Organization and lead timezone settings control calling windows and date interpretation.

Agent versions retain a call's selected provider models, workflow, and prompt configuration. A unique LiveKit room identifies one call. Transcript sequence allocation locks that call. Campaign enrollment and tool execution have durable idempotency constraints, so concurrent workers cannot silently duplicate a claimed attempt or external write.

Provider credentials are encrypted with the persistent Fernet key. Widget visitor claims are stored separately from verified leads. Existing legacy password columns are preserved as historical schema data; dashboard authentication uses Clerk.

## Retrieval and memory

`knowledge_chunks.embedding` and memory/FAQ vector columns use pgvector. Embeddings are validated for the configured 1536-dimensional storage. Retrieval selects bounded vector candidates within the tenant and source links before lexical reranking. A configured Neo4j graph provider is an optional integration, not a replacement application database.

Memory has profile, semantic, episodic, and deal tables. Lead identity takes precedence over phone matching. Anonymous visitors do not load or consolidate an existing lead's memory. FAQ responses are version-scoped and invalidated when source content changes.

## Unknown and deleted data

A NULL `measured_cost_usd` means actual cost is unavailable. A NULL `is_encrypted` means storage encryption has not been verified. Neither is replaced by a success-shaped default.

Recording metadata may exist before egress starts. `egress_id` is assigned after LiveKit confirms the recording; playback waits for file metadata. `deleted_at` hides erased recordings immediately. A nonempty storage key on a deleted row means object deletion is still pending; the key is cleared only after storage confirms absence.

Erasure redacts related call evidence, all memory tiers, tool payloads, appointment contacts, and related audit payloads. Suppression entries retain keyed per-tenant digests so an opt-out still matches the original number. `data_erased` and `data_expired` prevent background jobs and late voice writes from restoring removed content. Database backups and external provider data need their own retention process.
