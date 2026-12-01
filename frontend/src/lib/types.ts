export type UserRole = "owner" | "admin" | "operator" | "viewer";

export interface Organization {
  id: string;
  name: string;
  slug: string;
  plan_tier: string;
  dlt_entity_id: string | null;
  default_timezone: string;
  compliance_settings_json: { calling_hours?: { start: string; end: string; allowed_weekdays?: number[] } };
  data_retention_days: number;
  is_active: boolean;
  created_at: string;
}

export interface User {
  id: string;
  organization_id: string;
  email: string;
  full_name: string;
  clerk_user_id?: string | null;
  role: UserRole;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface AuthMeResponse {
  user: User;
  organization: Organization;
}

export interface PaginationMeta {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
}

export interface PaginatedResponse<T> {
  items: T[];
  meta: PaginationMeta;
}

export type ProviderCategory = "stt" | "tts" | "llm" | "realtime" | "mcp" | "crm" | "composio" | "graph";

export interface ProviderTestResult {
  provider_id: string;
  ok: boolean;
  latency_ms: number | null;
  verification: "verified" | "failed" | "unverified";
  message: string;
}

export interface ProviderConfig {
  id: string;
  organization_id: string;
  name: string;
  category: ProviderCategory;
  provider_key: string;
  credentials_hint_json: Record<string, string>;
  config_json: Record<string, unknown>;
  is_default: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TelephonyTrunk {
  id: string;
  organization_id: string;
  name: string;
  carrier: "twilio" | "telnyx" | "plivo" | "exotel" | "custom_sip";
  direction: "inbound" | "outbound" | "both";
  sip_domain: string;
  livekit_trunk_id: string | null;
  caller_id: string;
  caller_id_series: "standard" | "140" | "160";
  cps_limit: number;
  max_concurrent_calls: number;
  auth_hint_json: Record<string, string>;
  is_active: boolean;
  created_at: string;
}

export interface WorkflowStage {
  stage: string;
  goal: string;
  required?: boolean;
}

export interface QualificationField {
  key: string;
  question: string;
  required: boolean;
  field_type: "text" | "boolean" | "number" | "enum";
  options?: string[];
}

export interface GuardrailSettings {
  enabled: boolean;
  block_prompt_injection: boolean;
  sanitize_retrieved_context: boolean;
  output_leak_guard: boolean;
  ai_moderation: boolean;
  blocked_topics: string[];
  safe_refusal_message: string;
}

export interface AgentDefaults {
  stt_provider_key: string;
  stt_model: string;
  tts_provider_key: string;
  tts_model: string;
  llm_provider_key: string;
  llm_model: string;
  call_timeout_seconds: number;
  max_duration_seconds: number;
  timezone: string;
  workflow_stage_options: string[];
  workflow_stages_json: WorkflowStage[];
  guardrails: GuardrailSettings;
}

export interface AgentVersionConfig {
  engine_mode: "cascaded" | "realtime_multimodal";
  system_instructions: string;
  sales_objective: string;
  greeting_message: string;
  conversation_rules_json: string[];
  supported_languages: string[];
  stt_provider_id: string | null;
  stt_provider_key: string;
  stt_model: string;
  tts_provider_id: string | null;
  tts_provider_key: string;
  tts_model: string;
  voice_id: string;
  speaking_speed: number;
  llm_provider_id: string | null;
  llm_provider_key: string;
  llm_model: string;
  temperature: number;
  workflow_stages_json: WorkflowStage[];
  qualification_schema_json: QualificationField[];
  handoff_rules_json: Record<string, unknown>;
  call_timeout_seconds: number;
  max_duration_seconds: number;
  fallback_behavior_json: {
    guardrails?: Partial<GuardrailSettings>;
    [key: string]: unknown;
  };
}

export interface AgentVersion extends AgentVersionConfig {
  id: string;
  agent_id: string;
  organization_id: string;
  version_number: number;
  is_published: boolean;
  created_at: string;
}

export type WidgetMode = "both" | "chat" | "voice";

export interface AgentWidgetConfig {
  mode: WidgetMode;
  title?: string | null;
  subtitle?: string | null;
  accent_color: string;
  position: "bottom-right" | "bottom-left";
  allowed_domains: string[];
  collect_visitor_info: boolean;
}

export interface AgentWidgetSettings {
  agent_id: string;
  widget_enabled: boolean;
  widget_key: string | null;
  config: AgentWidgetConfig;
}

export interface Agent {
  id: string;
  organization_id: string;
  name: string;
  slug: string;
  description: string | null;
  status: "draft" | "active" | "paused" | "archived";
  active_version_id: string | null;
  widget_enabled?: boolean;
  widget_key?: string | null;
  widget_config_json?: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  active_version?: AgentVersion | null;
}

export interface ChatCard {
  entity_key: string;
  title: string;
  subtitle: string;
  entity_type: string;
  price?: number | null;
  currency?: string | null;
  in_stock?: boolean | null;
  action_url?: string | null;
  relations: KnowledgeGraphRelation[];
}

export interface ToolExecutionTrace {
  tool_name: string;
  provider_type: string;
  status: string;
  latency_ms: number;
}

export interface SandboxChatResponse {
  call_session_id: string;
  reply: string;
  cards: ChatCard[];
  retrieval_mode: string;
  rag_ms: number;
  vector_ms: number;
  graph_ms: number;
  vector_hits: KnowledgeSearchMatch[];
  graph_hits: KnowledgeGraphMatch[];
  memory_hydrated: boolean;
  llm_provider: string;
  llm_model: string;
  latency_ms: number;
  tools_used?: ToolExecutionTrace[];
}

export interface SandboxSession {
  call_session_id: string;
  room_name: string;
  livekit_url: string;
  participant_token: string;
  agent_id: string;
  agent_version_id: string;
  agent_name: string;
  version_number: number;
}

export interface TranscriptSegment {
  id: string;
  call_session_id: string;
  sequence_num: number;
  speaker: "customer" | "agent" | "human_operator" | "system";
  text: string;
  is_final: boolean;
  was_interrupted: boolean;
  confidence: number | null;
  timestamp_ms: number;
  created_at: string;
}

export interface CallSession {
  id: string;
  organization_id: string;
  agent_id: string;
  agent_version_id: string;
  lead_id?: string | null;
  direction: string;
  livekit_room_name: string;
  sip_call_id?: string | null;
  twilio_call_sid?: string | null;
  from_number: string | null;
  to_number: string | null;
  language_detected: string | null;
  current_stage: string;
  status: string;
  termination_reason: string | null;
  started_at: string;
  answered_at: string | null;
  ended_at: string | null;
  duration_seconds: number;
}

export interface CallRecording {
  id: string;
  call_session_id: string;
  egress_id: string | null;
  storage_bucket: string;
  storage_key: string;
  format: string;
  duration_seconds: number;
  size_bytes: number;
  is_encrypted: boolean | null;
  retention_until: string | null;
  playback_url: string | null;
}

export interface ToolExecution {
  id: string;
  call_session_id: string;
  tool_name: string;
  provider_type: string;
  idempotency_key: string;
  arguments_json: Record<string, unknown>;
  result_json: Record<string, unknown>;
  status: string;
  latency_ms: number;
  executed_at: string;
}

export interface QARubric {
  compliance_score?: number;
  grounding_score?: number;
  objection_score?: number;
  closing_score?: number;
  flagged_issues?: string[];
  judge_provider?: string;
  judge_model?: string;
  guardrail_blocks?: number;
  turns_evaluated?: number;
}

export interface CallSessionDetail extends CallSession {
  transcripts: TranscriptSegment[];
  outcome: {
    outcome_type: string;
    sentiment: string | null;
    objections_json: string[];
    summary: string | null;
    next_step?: string | null;
    qa_score?: number | null;
    qa_rubric_json?: QARubric | null;
    qa_evaluated_at?: string | null;
  } | null;
  qualification: {
    is_qualified: boolean;
    score: number;
    answers_json: Record<string, unknown>;
  } | null;
  usage: {
    stt_provider: string | null;
    stt_seconds?: number;
    llm_provider: string | null;
    llm_model: string | null;
    llm_input_tokens?: number;
    llm_output_tokens?: number;
    tts_provider: string | null;
    tts_characters?: number;
    sip_minutes?: number;
    p50_turn_latency_ms: number | null;
    p95_turn_latency_ms: number | null;
    measured_cost_usd: number | null;
    cost_is_estimated: boolean;
  } | null;
  recording?: CallRecording | null;
  tool_executions?: ToolExecution[];
  appointments?: CallAppointment[];
}

export interface CallAppointment {
  id: string;
  call_session_id: string;
  attendee_name: string;
  attendee_email: string | null;
  attendee_phone: string | null;
  scheduled_start: string;
  scheduled_end: string;
  timezone: string;
  meeting_title: string;
  meeting_url: string | null;
  calendar_provider: string;
  status: string;
  notes: string | null;
  created_at: string;
}

export type KnowledgeStorageMode = "vector" | "neo4j_graph" | "hybrid";

export interface KnowledgeSource {
  id: string;
  organization_id: string;
  name: string;
  description: string | null;
  source_type: string;
  storage_mode: KnowledgeStorageMode;
  embedding_model: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeStoreRecommendation {
  filename: string;
  recommended_mode: KnowledgeStorageMode;
  reason: string;
  detected_columns: string[];
  record_count: number;
  has_neo4j_provider: boolean;
}

export interface KnowledgeDocument {
  id: string;
  organization_id: string;
  knowledge_source_id: string;
  filename: string;
  storage_key: string;
  content_hash: string;
  chunk_count: number;
  status: string;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeSearchMatch {
  chunk_id: string;
  document_id: string;
  knowledge_source_id: string;
  filename: string;
  chunk_index: number;
  content: string;
  score: number;
  metadata_json: Record<string, unknown>;
}

export interface KnowledgeGraphRelation {
  relation: string;
  direction: string;
  entity_key: string;
  entity_type?: string | null;
  name?: string | null;
  price?: number | null;
  in_stock?: boolean | null;
  action_url?: string | null;
}

export interface KnowledgeGraphMatch {
  entity_key: string;
  source_id: string;
  document_id: string;
  entity_type: string;
  name: string;
  summary: string;
  category?: string | null;
  price?: number | null;
  currency?: string | null;
  in_stock?: boolean | null;
  action_url?: string | null;
  attributes: Record<string, unknown>;
  relations: KnowledgeGraphRelation[];
  score: number;
}

export interface KnowledgeQueryResponse {
  query: string;
  retrieval_mode: string;
  storage_mode?: string;
  rag_ms: number;
  vector_ms?: number;
  graph_ms?: number;
  matches: KnowledgeSearchMatch[];
  graph_matches?: KnowledgeGraphMatch[];
}

export interface AgentKnowledgeLink {
  id: string;
  agent_id: string;
  knowledge_source_id: string;
  knowledge_source_name: string;
  top_k: number;
  min_score: number;
  created_at: string;
}

export interface McpDiscoveredTool {
  name: string;
  description: string | null;
  input_schema: Record<string, unknown>;
}

export interface McpDiscoveryResponse {
  provider_id: string;
  provider_name: string;
  provider_key: string;
  transport: string;
  tools: McpDiscoveredTool[];
}

export type ApprovalPolicy = "auto" | "confirm_verbal" | "require_human" | "disabled";

export interface AgentToolPermission {
  id: string;
  agent_id: string;
  organization_id: string;
  provider_config_id: string | null;
  tool_name: string;
  approval_policy: ApprovalPolicy;
  allowed_args_schema_json: Record<string, unknown>;
  timeout_ms: number;
  is_enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface Lead {
  id: string;
  organization_id: string;
  assigned_agent_id?: string | null;
  external_crm_id: string | null;
  full_name: string;
  phone_e164: string;
  email: string | null;
  company: string | null;
  preferred_language: string;
  timezone: string;
  status: string;
  custom_fields_json: Record<string, unknown>;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConsentRecord {
  id: string;
  organization_id: string;
  lead_id: string | null;
  phone_e164: string;
  channel: string;
  consent_type: string;
  granted: boolean;
  source: string;
  proof_reference: string | null;
  recorded_at: string;
  expires_at: string | null;
}

export interface SuppressionEntry {
  id: string;
  organization_id: string;
  phone_e164: string;
  reason: string;
  source_call_id: string | null;
  suppressed_at: string;
}

export interface ComplianceCheckResult {
  allowed: boolean;
  phone_e164: string;
  lead_id: string | null;
  call_type: string;
  reasons: string[];
  is_suppressed: boolean;
  has_valid_consent: boolean;
  within_calling_hours: boolean;
  calling_window_detail: string;
  trunk_available: boolean;
}

export interface OutboundCallResponse {
  call_session_id: string;
  room_name: string;
  sip_call_id: string | null;
  from_number: string;
  to_number: string;
  telephony_trunk_id: string;
  agent_id: string;
  agent_version_id: string;
  status: string;
  recording_egress_id: string | null;
}

export interface CallTransferResponse {
  call_session_id: string;
  mode: string;
  status: string;
  current_stage: string;
  room_name: string;
  transfer_target: string | null;
  operator_token: string | null;
  livekit_url: string | null;
}

export interface TrunkSyncResponse {
  telephony_trunk_id: string;
  livekit_outbound_trunk_id: string | null;
  livekit_inbound_trunk_id: string | null;
  livekit_dispatch_rule_id: string | null;
  inbound_agent_id: string | null;
  synced: boolean;
  message: string;
}

export interface LeadImportRowError {
  row_number: number;
  phone_e164: string | null;
  error: string;
}

export interface LeadImportResult {
  total_rows: number;
  created_count: number;
  skipped_count: number;
  error_count: number;
  created_lead_ids: string[];
  errors: LeadImportRowError[];
}

export interface CallbackSchedule {
  id: string;
  organization_id: string;
  lead_id: string;
  campaign_id: string | null;
  source_call_id: string | null;
  scheduled_for: string;
  timezone: string;
  notes: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface CampaignSummaryStats {
  total_leads: number;
  pending: number;
  dialing: number;
  retry_scheduled: number;
  completed: number;
  failed: number;
  opted_out: number;
  skipped_compliance: number;
  voicemail_amd: number;
}

export interface Campaign {
  id: string;
  organization_id: string;
  agent_id: string;
  agent_version_id: string;
  telephony_trunk_id: string | null;
  name: string;
  objective: string;
  campaign_type: "promotional_140" | "transactional_160" | "internal_test";
  dlt_template_id: string | null;
  target_language: string;
  status: "draft" | "scheduled" | "running" | "paused" | "completed" | "archived";
  calling_hours_json: Record<string, unknown>;
  scheduled_start_at: string | null;
  scheduled_end_at: string | null;
  max_attempts: number;
  retry_interval_minutes: number;
  concurrent_call_limit: number;
  campaign_instructions: string | null;
  qualification_criteria_json: Record<string, unknown>;
  follow_up_strategy_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  stats: CampaignSummaryStats | null;
}

export interface CampaignDetail extends Campaign {
  stats: CampaignSummaryStats;
  agent_name: string | null;
  trunk_name: string | null;
}

export interface CampaignLead {
  id: string;
  campaign_id: string;
  lead_id: string;
  lead_name: string;
  lead_phone_e164: string;
  lead_company: string | null;
  lead_status: string;
  state: string;
  attempt_count: number;
  next_attempt_at: string | null;
  last_call_id: string | null;
  last_call_status: string | null;
  updated_at: string;
}

export interface CampaignEnrollResult {
  campaign_id: string;
  enrolled_count: number;
  skipped_existing_count: number;
}

export interface CampaignTickResult {
  campaign_id: string;
  campaign_status: string;
  dispatched_count: number;
  skipped_compliance_count: number;
  deferred_capacity_count: number;
  rescheduled_window_count: number;
  dispatched_call_ids: string[];
  notes: string[];
}

export interface OutcomeCountItem {
  outcome_type: string;
  count: number;
}

export interface AnalyticsOverview {
  total_calls: number;
  active_calls: number;
  completed_calls: number;
  failed_calls: number;
  no_answer_calls: number;
  busy_calls: number;
  transferred_calls: number;
  qualified_calls: number;
  qualification_rate: number;
  opted_out_calls: number;
  avg_duration_seconds: number;
  usage_records_count: number;
  measured_total_stt_seconds: number;
  measured_total_llm_input_tokens: number;
  measured_total_llm_output_tokens: number;
  measured_total_tts_characters: number;
  measured_total_sip_minutes: number;
  avg_p50_turn_latency_ms: number | null;
  avg_p95_turn_latency_ms: number | null;
  actual_measured_cost_usd: number;
  estimated_cost_usd: number;
  calls_without_cost?: number;
  combined_cost_usd: number;
  active_campaigns: number;
  total_campaigns: number;
  total_leads: number;
  suppressed_numbers: number;
  outcomes: OutcomeCountItem[];
}

export interface CampaignAnalyticsItem {
  campaign_id: string;
  campaign_name: string;
  status: string;
  campaign_type: string;
  total_enrolled: number;
  completed_leads: number;
  dialing_leads: number;
  retry_scheduled_leads: number;
  failed_leads: number;
  opted_out_leads: number;
  voicemail_amd_leads: number;
  total_calls: number;
  qualified_calls: number;
  avg_duration_seconds: number;
  actual_measured_cost_usd: number;
  estimated_cost_usd: number;
}

export interface AgentAnalyticsItem {
  agent_id: string;
  agent_name: string;
  engine_mode: string;
  total_calls: number;
  completed_calls: number;
  qualified_calls: number;
  qualification_rate: number;
  avg_duration_seconds: number;
  avg_p50_turn_latency_ms: number | null;
  avg_p95_turn_latency_ms: number | null;
  actual_measured_cost_usd: number;
  estimated_cost_usd: number;
}

export interface ProviderAnalyticsItem {
  provider_role: string;
  provider_key: string;
  model_name: string | null;
  call_count: number;
  measured_stt_seconds: number;
  measured_llm_input_tokens: number;
  measured_llm_output_tokens: number;
  measured_tts_characters: number;
  measured_sip_minutes: number;
  actual_measured_cost_usd: number;
  estimated_cost_usd: number;
}

export interface AnalyticsQAVersionItem {
  agent_id: string;
  agent_name: string;
  agent_version_id: string;
  version_number: number;
  evaluated_calls: number;
  avg_overall_score: number | null;
  avg_compliance_score: number | null;
  avg_grounding_score: number | null;
  avg_objection_score: number | null;
  avg_closing_score: number | null;
  compliance_pass_rate: number | null;
}

export interface AnalyticsQACallItem {
  call_session_id: string;
  agent_id: string;
  agent_name: string;
  agent_version_id: string;
  version_number: number;
  direction: string;
  overall_score: number;
  compliance_score: number | null;
  grounding_score: number | null;
  objection_score: number | null;
  closing_score: number | null;
  sentiment: string | null;
  flagged_issues: string[];
  summary: string | null;
  evaluated_at: string;
}

export interface AnalyticsQA {
  evaluated_calls: number;
  avg_overall_score: number | null;
  avg_compliance_score: number | null;
  avg_grounding_score: number | null;
  avg_objection_score: number | null;
  avg_closing_score: number | null;
  compliance_pass_rate: number | null;
  versions: AnalyticsQAVersionItem[];
  calls: AnalyticsQACallItem[];
}

export interface FaqCacheEntry {
  id: string;
  agent_version_id: string;
  canonical_question: string;
  answer_text: string;
  hit_count: number;
  last_hit_at: string | null;
  created_at: string;
}

export interface LeadErasureResult {
  lead_id: string;
  erased_at: string;
  anonymized_calls: number;
  redacted_transcripts: number;
  deleted_recordings: number;
  pending_recording_deletions: number;
  redacted_consents: number;
  cancelled_callbacks: number;
  suppressions_processed: number;
  audit_log_id: string | null;
}

export interface RetentionSweepResult {
  organizations_checked: number;
  expired_recordings_deleted: number;
  redacted_transcripts: number;
  swept_at: string;
}
