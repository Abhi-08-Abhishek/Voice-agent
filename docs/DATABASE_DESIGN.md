# Database Design

All tables use **UUID primary keys**, **UTC timezone-aware timestamps** (`created_at`, `updated_at`), **foreign-key constraints**, and **strict `organization_id` tenant isolation** on every tenant-scoped entity.

## 1. Bounded Contexts & Tables

### A. Identity & Governance
- `organizations`: Tenant root (`id`, `name`, `slug`, `plan_tier`, `dlt_entity_id`, `default_timezone`, `data_retention_days`, `is_active`).
- `users`: Tenant members (`id`, `organization_id`, `email`, `full_name`, `password_hash`, `role` [`owner|admin|operator|viewer`], `is_active`, `last_login_at`).
- `audit_events`: Immutable security/admin action log (`id`, `organization_id`, `actor_user_id`, `action`, `resource_type`, `resource_id`, `metadata_json`, `ip_address`, `created_at`).

### B. Providers & Telephony
- `provider_configurations`: Encrypted AI/MCP credentials (`id`, `organization_id`, `name`, `category` [`stt|tts|llm|realtime|mcp|crm`], `provider_key`, `encrypted_credentials`, `credentials_hint`, `config_json`, `is_default`, `is_active`).
- `telephony_trunks`: Twilio / BYOC SIP trunk config (`id`, `organization_id`, `name`, `carrier` [`twilio|plivo|exotel|custom_sip`], `direction` [`inbound|outbound|both`], `sip_domain`, `livekit_trunk_id`, `caller_id`, `caller_id_series` [`standard|140|160`], `cps_limit`, `max_concurrent_calls`, `encrypted_auth_json`, `is_active`).

### C. AI Agents & Configuration
- `agents`: Logical voice agent (`id`, `organization_id`, `name`, `slug`, `description`, `status` [`draft|active|paused|archived`], `active_version_id`, `deleted_at`).
- `agent_versions`: Immutable published snapshots (`id`, `agent_id`, `organization_id`, `version_number`, `engine_mode` [`cascaded|realtime_multimodal`], `system_instructions`, `sales_objective`, `greeting_message`, `conversation_rules_json`, `supported_languages`, `stt_provider_id`, `stt_model`, `tts_provider_id`, `tts_model`, `voice_id`, `speaking_speed`, `llm_provider_id`, `llm_model`, `temperature`, `workflow_stages_json`, `qualification_schema_json`, `handoff_rules_json`, `call_timeout_seconds`, `max_duration_seconds`, `fallback_behavior_json`, `is_published`).
- `agent_knowledge_sources`: M2M link between `agents` and `knowledge_sources` with retrieval config (`top_k`, `min_score`).
- `agent_tool_permissions`: Per-agent scoped tool rules (`id`, `agent_id`, `organization_id`, `provider_config_id`, `tool_name`, `approval_policy` [`auto|confirm_verbal|require_human|disabled`], `allowed_args_schema_json`, `timeout_ms`, `is_enabled`).

### D. Knowledge Base (RAG)
- `knowledge_sources`: Logical knowledge collection (`id`, `organization_id`, `name`, `description`, `source_type` [`pdf|txt|markdown|url|faq`], `embedding_model`, `status`).
- `knowledge_documents`: Uploaded files (`id`, `organization_id`, `knowledge_source_id`, `filename`, `storage_key`, `content_hash`, `chunk_count`, `status`, `error_message`).
- `knowledge_chunks`: Vector chunks (`id`, `organization_id`, `knowledge_source_id`, `document_id`, `chunk_index`, `content`, `metadata_json`, `embedding` [`pgvector Vector(1536)` on PostgreSQL]).

### E. Leads, Consent & Campaigns
- `leads`: Customer prospects (`id`, `organization_id`, `external_crm_id`, `full_name`, `phone_e164`, `email`, `company`, `preferred_language`, `timezone`, `status`, `custom_fields_json`, `notes`, `deleted_at`). Unique index on `(organization_id, phone_e164)` where not deleted.
- `consent_records`: Verifiable opt-in history (`id`, `organization_id`, `lead_id`, `phone_e164`, `channel`, `consent_type`, `granted`, `source`, `proof_reference`, `recorded_at`, `expires_at`).
- `suppression_list`: DND & instant opt-outs (`id`, `organization_id`, `phone_e164`, `reason` [`user_voice_opt_out|dtmf_opt_out|trai_dnd|manual|bounced`], `source_call_id`, `suppressed_at`).
- `campaigns`: Outbound calling campaigns (`id`, `organization_id`, `agent_id`, `agent_version_id`, `telephony_trunk_id`, `name`, `objective`, `campaign_type` [`promotional_140|transactional_160|internal_test`], `dlt_template_id`, `target_language`, `status` [`draft|scheduled|running|paused|completed|archived`], `calling_hours_json`, `scheduled_start_at`, `scheduled_end_at`, `max_attempts`, `retry_interval_minutes`, `concurrent_call_limit`, `campaign_instructions`, `qualification_criteria_json`, `follow_up_strategy_json`).
- `campaign_leads`: Lead enrollment & retry state (`id`, `organization_id`, `campaign_id`, `lead_id`, `state` [`pending|queued|calling|completed|failed|suppressed|max_attempts`], `attempt_count`, `next_attempt_at`, `last_call_id`).
- `callback_schedules`: Scheduled follow-ups (`id`, `organization_id`, `lead_id`, `campaign_id`, `source_call_id`, `scheduled_for`, `timezone`, `notes`, `status` [`pending|dispatched|completed|cancelled`]).

### F. Call Sessions, Transcripts, Tools & Measured Usage
- `call_jobs`: Idempotent dialer dispatch records (`id`, `organization_id`, `campaign_id`, `campaign_lead_id`, `lead_id`, `idempotency_key`, `status`, `scheduled_for`, `dispatched_at`, `error_message`).
- `call_sessions`: Core call entity (`id`, `organization_id`, `call_job_id`, `campaign_id`, `agent_id`, `agent_version_id`, `lead_id`, `telephony_trunk_id`, `direction` [`inbound|outbound|webrtc_sandbox`], `livekit_room_name`, `sip_call_id`, `twilio_call_sid`, `from_number`, `to_number`, `language_detected`, `current_stage`, `status` [`initiated|ringing|in_progress|transferred|completed|failed|no_answer|busy`], `termination_reason`, `started_at`, `answered_at`, `ended_at`, `duration_seconds`).
- `transcript_segments`: Real-time speaker turns (`id`, `call_session_id`, `organization_id`, `sequence_num`, `speaker` [`customer|agent|human_operator|system`], `text`, `is_final`, `was_interrupted`, `confidence`, `timestamp_ms`).
- `call_recordings`: Egress object pointers (`id`, `call_session_id`, `organization_id`, `egress_id`, `storage_bucket`, `storage_key`, `format`, `duration_seconds`, `size_bytes`, `is_encrypted`, `retention_until`, `deleted_at`).
- `call_outcomes`: Structured call summary (`id`, `call_session_id`, `organization_id`, `outcome_type`, `sentiment`, `objections_json`, `summary`, `next_step`, `follow_up_date`).
- `call_qualifications`: Extracted lead qualification answers (`id`, `call_session_id`, `organization_id`, `is_qualified`, `score`, `answers_json`).
- `tool_executions`: Audited tool/MCP calls (`id`, `call_session_id`, `organization_id`, `tool_name`, `provider_type`, `idempotency_key`, `arguments_json`, `result_json`, `status` [`success|failed|timeout|approval_pending|rejected`], `latency_ms`, `executed_at`).
- `call_usage_metrics`: Actual measured telemetry & cost units (`id`, `call_session_id`, `organization_id`, `stt_provider`, `stt_seconds`, `llm_provider`, `llm_model`, `llm_input_tokens`, `llm_output_tokens`, `tts_provider`, `tts_characters`, `sip_minutes`, `p50_turn_latency_ms`, `p95_turn_latency_ms`, `measured_cost_usd`, `cost_is_estimated`).
