"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, ExternalLink, Sparkles } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { AGENT_BLUEPRINTS, type AgentBlueprint } from "@/lib/agentBlueprints";
import { PROVIDER_CATALOG } from "@/lib/providerCatalog";
import type {
  AgentDefaults,
  AgentVersionConfig,
  GuardrailSettings,
  PaginatedResponse,
  ProviderConfig,
  QualificationField,
} from "@/lib/types";

const DEFAULT_GUARDRAILS: GuardrailSettings = {
  enabled: true,
  block_prompt_injection: true,
  sanitize_retrieved_context: true,
  output_leak_guard: true,
  ai_moderation: false,
  blocked_topics: [],
  safe_refusal_message:
    "I can only assist with product information, scheduling, and customer support. How can I help you with that today?",
};

const DEFAULT_CONFIG: AgentVersionConfig = {
  engine_mode: "cascaded",
  system_instructions:
    "You are a warm, concise enterprise AI voice sales advisor. Keep each response under 2 sentences and speak naturally.",
  sales_objective: "Understand prospect needs, qualify fit, and schedule a product demo.",
  greeting_message:
    "Hello! I am calling as an AI sales advisor. Do you have two minutes to discuss your team's workflow?",
  conversation_rules_json: [
    "Disclose AI identity clearly at the start.",
    "Never repeat questions the caller already answered.",
  ],
  supported_languages: ["en", "hi", "hinglish"],
  stt_provider_id: null,
  stt_provider_key: "sarvam",
  stt_model: "saaras:v4",
  tts_provider_id: null,
  tts_provider_key: "cartesia",
  tts_model: "sonic-3",
  voice_id: "default",
  speaking_speed: 1.0,
  llm_provider_id: null,
  llm_provider_key: "openai",
  llm_model: "gpt-4o-mini",
  temperature: 0.4,
  workflow_stages_json: [
    { stage: "INTRODUCTION", goal: "Greet caller, disclose AI identity, confirm availability" },
    { stage: "DISCOVERY", goal: "Discover team size and current pain points" },
    { stage: "QUALIFICATION", goal: "Collect budget, timeline, and decision authority" },
    { stage: "PRODUCT_DISCUSSION", goal: "Explain relevant solution benefits concisely" },
    { stage: "APPOINTMENT", goal: "Offer demo/callback slot" },
    { stage: "CLOSING", goal: "Summarize next steps and close politely" },
  ],
  qualification_schema_json: [
    {
      key: "team_size",
      question: "How many sales representatives are in your team?",
      required: true,
      field_type: "number",
    },
  ],
  handoff_rules_json: {},
  call_timeout_seconds: 30,
  max_duration_seconds: 900,
  fallback_behavior_json: {},
};

type TabKey = "general" | "voice" | "workflow" | "advanced";

export function AgentForm({
  initialName = "",
  initialDescription = "",
  initialStatus = "draft",
  initialConfig,
  initialProviders,
  submitLabel,
  onSubmit,
}: {
  initialName?: string;
  initialDescription?: string;
  initialStatus?: "draft" | "active" | "paused" | "archived";
  initialConfig?: AgentVersionConfig;
  initialProviders?: ProviderConfig[];
  submitLabel: string;
  onSubmit: (payload: {
    name: string;
    description: string | null;
    status: "draft" | "active" | "paused" | "archived";
    config: AgentVersionConfig;
  }) => Promise<void>;
}) {
  const [workflowStageOptions, setWorkflowStageOptions] = useState<string[]>([]);
  const [tab, setTab] = useState<TabKey>("general");
  const [name, setName] = useState(initialName);
  const [description, setDescription] = useState(initialDescription);
  const [status, setStatus] = useState(initialStatus);
  const [config, setConfig] = useState<AgentVersionConfig>(() => ({
    ...DEFAULT_CONFIG,
    ...(initialConfig || {}),
    handoff_rules_json: initialConfig?.handoff_rules_json.transfer_number
      ? { transfer_number: initialConfig.handoff_rules_json.transfer_number } : {},
    supported_languages:
      initialConfig?.supported_languages && Array.isArray(initialConfig.supported_languages)
        ? initialConfig.supported_languages
        : DEFAULT_CONFIG.supported_languages,
    workflow_stages_json:
      initialConfig?.workflow_stages_json && Array.isArray(initialConfig.workflow_stages_json)
        ? initialConfig.workflow_stages_json
        : DEFAULT_CONFIG.workflow_stages_json,
    qualification_schema_json:
      initialConfig?.qualification_schema_json && Array.isArray(initialConfig.qualification_schema_json)
        ? initialConfig.qualification_schema_json
        : DEFAULT_CONFIG.qualification_schema_json,
    conversation_rules_json:
      initialConfig?.conversation_rules_json && Array.isArray(initialConfig.conversation_rules_json)
        ? initialConfig.conversation_rules_json
        : DEFAULT_CONFIG.conversation_rules_json,
    speaking_speed:
      typeof initialConfig?.speaking_speed === "number"
        ? initialConfig.speaking_speed
        : DEFAULT_CONFIG.speaking_speed,
  }));
  const [blockedTopicsInput, setBlockedTopicsInput] = useState<string>(() =>
    (initialConfig?.fallback_behavior_json?.guardrails?.blocked_topics ?? []).join(", ")
  );
  const [providers, setProviders] = useState<ProviderConfig[]>(initialProviders ?? []);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [customSTTModel, setCustomSTTModel] = useState(false);
  const [customTTSModel, setCustomTTSModel] = useState(false);
  const [customTTSVoice, setCustomTTSVoice] = useState(false);
  const [customLLMModel, setCustomLLMModel] = useState(false);
  const [selectedBlueprintId, setSelectedBlueprintId] = useState<string>("");

  const activeProviders = (providers || []).filter((p) => p && p.is_active);
  const configuredProviderKeys = new Set(
    activeProviders
      .map((p) => p.provider_key?.toLowerCase())
      .filter((k): k is string => Boolean(k))
  );

  const matchingSTTConfigs = activeProviders.filter(
    (p) =>
      (p.category === "stt" && p.provider_key &&
        config.stt_provider_key &&
        p.provider_key.toLowerCase() === config.stt_provider_key.toLowerCase())
  );
  const matchingTTSConfigs = activeProviders.filter(
    (p) =>
      (p.category === "tts" && p.provider_key &&
        config.tts_provider_key &&
        p.provider_key.toLowerCase() === config.tts_provider_key.toLowerCase())
  );
  const matchingLLMConfigs = activeProviders.filter(
    (p) =>
      ((p.category === "llm" || p.category === "realtime") && p.provider_key &&
        config.llm_provider_key &&
        p.provider_key.toLowerCase() === config.llm_provider_key.toLowerCase())
  );

  useEffect(() => {
    if (initialProviders) {
      setProviders(initialProviders);
    } else {
      apiFetch<PaginatedResponse<ProviderConfig>>("/providers?page_size=100")
        .then((res) => setProviders(res.items))
        .catch((err) => setError(err instanceof Error ? err.message : "Unable to load agent configuration."));
    }
    {
      apiFetch<AgentDefaults>("/agents/defaults")
        .then((defs) => {
          setWorkflowStageOptions(defs.workflow_stage_options);
          if (initialConfig) return;
          setConfig((prev) => ({
            ...prev,
            stt_provider_key: defs.stt_provider_key,
            stt_model: defs.stt_model,
            tts_provider_key: defs.tts_provider_key,
            tts_model: defs.tts_model,
            llm_provider_key: defs.llm_provider_key,
            llm_model: defs.llm_model,
            call_timeout_seconds: defs.call_timeout_seconds,
            max_duration_seconds: defs.max_duration_seconds,
            workflow_stages_json: defs.workflow_stages_json,
            fallback_behavior_json: {
              ...(prev.fallback_behavior_json || {}),
              guardrails: prev.fallback_behavior_json?.guardrails || defs.guardrails,
            },
          }));
        })
        .catch((err) => setError(err instanceof Error ? err.message : "Unable to load agent configuration."));
    }
  }, [initialConfig, initialProviders]);

  function updateConfig<K extends keyof AgentVersionConfig>(
    key: K,
    value: AgentVersionConfig[K]
  ) {
    setConfig((prev) => ({ ...prev, [key]: value }));
  }

  const guardrails: GuardrailSettings = {
    ...DEFAULT_GUARDRAILS,
    ...(config.fallback_behavior_json?.guardrails || {}),
  };

  function updateGuardrails(patch: Partial<GuardrailSettings>) {
    updateConfig("fallback_behavior_json", {
      ...(config.fallback_behavior_json || {}),
      guardrails: { ...guardrails, ...patch },
    });
  }

  function applyBlueprint(bp: AgentBlueprint) {
    setSelectedBlueprintId(bp.id);
    if (!name.trim()) {
      setName(bp.label);
    }
    if (!description.trim()) {
      setDescription(bp.summary);
    }
    setConfig((prev) => ({
      ...prev,
      sales_objective: bp.salesObjective,
      greeting_message: bp.greetingMessage,
      system_instructions: bp.systemInstructions,
      workflow_stages_json: bp.workflowStages,
      qualification_schema_json: bp.qualificationSchema,
    }));
  }

  function addQualificationField() {
    const next: QualificationField = {
      key: `field_${config.qualification_schema_json.length + 1}`,
      question: "What is your timeline for implementation?",
      required: true,
      field_type: "text",
    };
    updateConfig("qualification_schema_json", [
      ...config.qualification_schema_json,
      next,
    ]);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await onSubmit({
        name,
        description: description.trim() || null,
        status,
        config,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save agent");
    } finally {
      setSubmitting(false);
    }
  }

  const tabs: { id: TabKey; label: string }[] = [
    { id: "general", label: "General & Instructions" },
    { id: "voice", label: "Voice & AI Models" },
    { id: "workflow", label: "Sales Workflow & Qualification" },
    { id: "advanced", label: "Advanced Settings" },
  ];

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      {error && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-1 p-0.5 bg-gray-100 rounded-lg text-[12px] font-medium w-fit">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={`rounded-md px-3 py-1 transition cursor-pointer ${
              tab === item.id
                ? "bg-white text-gray-900 shadow-2xs font-semibold"
                : "text-gray-600 hover:text-gray-900"
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="max-h-[480px] overflow-y-auto overscroll-contain rounded-xl border border-[#e5e7eb] bg-white">
      {tab === "general" && (
        <div className="grid grid-cols-1 gap-5 p-6">
          <div className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
              <div>
                <p className="text-[12.5px] font-semibold text-gray-900">Business Blueprint Presets</p>
                <p className="text-[11.5px] text-gray-500">
                  Start from an industry workflow template and customize instructions, stages, or fields below.
                </p>
              </div>
              {selectedBlueprintId && (
                <span className="rounded-full bg-black px-2.5 py-0.5 text-[10.5px] font-medium text-white">
                  Applied
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
              {AGENT_BLUEPRINTS.map((bp) => {
                const isSelected = selectedBlueprintId === bp.id;
                return (
                  <button
                    key={bp.id}
                    type="button"
                    onClick={() => applyBlueprint(bp)}
                    className={`rounded-lg border p-2.5 text-left transition cursor-pointer ${
                      isSelected
                        ? "border-black bg-white shadow-2xs"
                        : "border-[#e5e7eb] bg-white hover:border-gray-400"
                    }`}
                  >
                    <p className="text-[12px] font-semibold text-gray-900">{bp.label}</p>
                    <p className="mt-1 text-[11px] text-gray-500 line-clamp-2">{bp.summary}</p>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="md:col-span-2">
              <label className="block text-sm font-medium text-slate-700">Agent Name</label>
              <input
                type="text"
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Aanya — SaaS Outbound Qualifier"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700">Status</label>
              <select
                value={status}
                onChange={(e) =>
                  setStatus(e.target.value as "draft" | "active" | "paused" | "archived")
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
              >
                <option value="draft">Draft</option>
                <option value="active">Active</option>
                <option value="paused">Paused</option>
                <option value="archived">Archived</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700">Description</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Short internal summary of this agent's role"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700">Sales Objective</label>
            <input
              type="text"
              required
              minLength={5}
              value={config.sales_objective}
              onChange={(e) => updateConfig("sales_objective", e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700">Greeting Message</label>
            <textarea
              rows={2}
              required
              minLength={3}
              value={config.greeting_message}
              onChange={(e) => updateConfig("greeting_message", e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700">System Instructions</label>
            <textarea
              rows={5}
              required
              minLength={10}
              value={config.system_instructions}
              onChange={(e) => updateConfig("system_instructions", e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-slate-700">
              Supported Languages (comma-separated: en, hi, hinglish)
            </label>
            <input
              type="text"
              value={config.supported_languages.join(", ")}
              onChange={(e) =>
                updateConfig(
                  "supported_languages",
                  e.target.value
                    .split(",")
                    .map((s) => s.trim())
                    .filter(Boolean)
                )
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
            />
          </div>
        </div>
      )}

      {tab === "voice" && (
        <div className="grid grid-cols-1 gap-5 p-6 md:grid-cols-2">
          <div className="md:col-span-2">
            <label className="block text-sm font-medium text-slate-700">Engine Mode</label>
            <select
              value={config.engine_mode}
              onChange={(e) => {
                const mode = e.target.value as "cascaded" | "realtime_multimodal";
                updateConfig("engine_mode", mode);
                if (mode === "realtime_multimodal") {
                  // Switch to a provider that supports native realtime
                  if (config.llm_provider_key !== "google" && config.llm_provider_key !== "openai") {
                    updateConfig("llm_provider_key", "google");
                    updateConfig("llm_model", "gemini-2.0-flash-live-001");
                    updateConfig("voice_id", "Puck");
                  }
                }
              }}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
            >
              <option value="cascaded">Cascaded (Streaming STT → LLM → Streaming TTS)</option>
              <option value="realtime_multimodal">
                Realtime Multimodal (Native Speech-to-Speech: Gemini Live / OpenAI Realtime)
              </option>
            </select>
          </div>

          {config.engine_mode === "cascaded" ? (
            <>
              {/* --- STT PROVIDER & MODEL --- */}
              <div>
                <label className="block text-sm font-medium text-slate-700">
                  STT Provider (Speech-to-Text)
                </label>
                <select
                  value={config.stt_provider_key}
                  onChange={(e) => {
                    const key = e.target.value;
                    const cat = PROVIDER_CATALOG[key];
                    updateConfig("stt_provider_key", key);
                    const matching = providers.find(
                      (p) => p.category === "stt" && p.provider_key?.toLowerCase() === key.toLowerCase() && p.is_active
                    );
                    updateConfig("stt_provider_id", matching ? matching.id : null);
                    if (cat?.sttModels?.[0]) {
                      updateConfig("stt_model", cat.sttModels[0].id);
                      setCustomSTTModel(false);
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                >
                  {["sarvam", "groq", "deepgram", "cartesia"].map((key) => {
                    const cat = PROVIDER_CATALOG[key];
                    const isConfigured = configuredProviderKeys.has(key);
                    return (
                      <option key={key} value={key}>
                        {cat?.name || key} {isConfigured ? "🟢 Ready" : "⚠️ Missing Key"}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <label className="block text-sm font-medium text-slate-700">STT Model</label>
                  <button
                    type="button"
                    onClick={() => setCustomSTTModel((prev) => !prev)}
                    className="text-xs text-blue-600 hover:underline"
                  >
                    {customSTTModel ? "Select from list" : "Enter custom"}
                  </button>
                </div>
                {customSTTModel ? (
                  <input
                    type="text"
                    value={config.stt_model}
                    onChange={(e) => updateConfig("stt_model", e.target.value)}
                    placeholder="e.g. whisper-large-v3-turbo"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                ) : (
                  <select
                    value={config.stt_model}
                    onChange={(e) => {
                      if (e.target.value === "__custom__") {
                        setCustomSTTModel(true);
                      } else {
                        updateConfig("stt_model", e.target.value);
                      }
                    }}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    {(PROVIDER_CATALOG[config.stt_provider_key]?.sttModels || []).map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name} {m.badge ? `(${m.badge})` : ""}
                      </option>
                    ))}
                    <option value="__custom__">+ Enter custom model name...</option>
                  </select>
                )}
                {PROVIDER_CATALOG[config.stt_provider_key]?.sttModels?.find(
                  (m) => m.id === config.stt_model
                )?.description && (
                  <p className="mt-1 text-xs text-slate-500">
                    {
                      PROVIDER_CATALOG[config.stt_provider_key]?.sttModels?.find(
                        (m) => m.id === config.stt_model
                      )?.description
                    }
                  </p>
                )}
              </div>

              {/* STT Stored Key Selection or Alert */}
              <div className="md:col-span-2">
                {matchingSTTConfigs.length > 0 ? (
                  <div>
                    <label className="block text-xs font-medium text-slate-500">
                      Organization Stored Key for STT
                    </label>
                    <select
                      value={config.stt_provider_id ?? ""}
                      onChange={(e) => updateConfig("stt_provider_id", e.target.value || null)}
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                    >
                      <option value="">Auto-detect from Settings &rarr; AI Providers (Recommended)</option>
                      {matchingSTTConfigs.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.provider_key}) {p.is_default ? "— Default" : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : (
                  <div className="flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                      <span>
                        No API key found in dashboard for{" "}
                        <strong>
                          {PROVIDER_CATALOG[config.stt_provider_key]?.name || config.stt_provider_key}
                        </strong>
                        .
                      </span>
                    </div>
                    <Link
                      href="/settings?tab=providers"
                      target="_blank"
                      className="inline-flex items-center gap-1 font-semibold text-amber-900 underline hover:text-amber-950"
                    >
                      Add Key in Settings
                      <ExternalLink className="h-3 w-3" />
                    </Link>
                  </div>
                )}
              </div>

              {/* --- TTS PROVIDER, MODEL & VOICE --- */}
              <div>
                <label className="block text-sm font-medium text-slate-700">
                  TTS Provider (Text-to-Speech)
                </label>
                <select
                  value={config.tts_provider_key}
                  onChange={(e) => {
                    const key = e.target.value;
                    const cat = PROVIDER_CATALOG[key];
                    updateConfig("tts_provider_key", key);
                    const matching = providers.find(
                      (p) => p.category === "tts" && p.provider_key?.toLowerCase() === key.toLowerCase() && p.is_active
                    );
                    updateConfig("tts_provider_id", matching ? matching.id : null);
                    if (cat?.ttsModels?.[0]) {
                      updateConfig("tts_model", cat.ttsModels[0].id);
                      setCustomTTSModel(false);
                    }
                    if (cat?.ttsVoices?.[0]) {
                      updateConfig("voice_id", cat.ttsVoices[0].id);
                      setCustomTTSVoice(false);
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                >
                  {["groq", "sarvam", "cartesia", "elevenlabs", "google"].map((key) => {
                    const cat = PROVIDER_CATALOG[key];
                    const isConfigured = configuredProviderKeys.has(key);
                    return (
                      <option key={key} value={key}>
                        {cat?.name || key} {isConfigured ? "🟢 Ready" : "⚠️ Missing Key"}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <label className="block text-sm font-medium text-slate-700">TTS Model</label>
                  <button
                    type="button"
                    onClick={() => setCustomTTSModel((prev) => !prev)}
                    className="text-xs text-blue-600 hover:underline"
                  >
                    {customTTSModel ? "Select from list" : "Enter custom"}
                  </button>
                </div>
                {customTTSModel ? (
                  <input
                    type="text"
                    value={config.tts_model}
                    onChange={(e) => updateConfig("tts_model", e.target.value)}
                    placeholder="e.g. canopylabs/orpheus-v1-english"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                ) : (
                  <select
                    value={config.tts_model}
                    onChange={(e) => {
                      if (e.target.value === "__custom__") {
                        setCustomTTSModel(true);
                      } else {
                        updateConfig("tts_model", e.target.value);
                      }
                    }}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    {(PROVIDER_CATALOG[config.tts_provider_key]?.ttsModels || []).map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name} {m.badge ? `(${m.badge})` : ""}
                      </option>
                    ))}
                    <option value="__custom__">+ Enter custom model name...</option>
                  </select>
                )}
                {PROVIDER_CATALOG[config.tts_provider_key]?.ttsModels?.find(
                  (m) => m.id === config.tts_model
                )?.description && (
                  <p className="mt-1 text-xs text-slate-500">
                    {
                      PROVIDER_CATALOG[config.tts_provider_key]?.ttsModels?.find(
                        (m) => m.id === config.tts_model
                      )?.description
                    }
                  </p>
                )}
              </div>

              {/* TTS Voice ID Dropdown */}
              <div>
                <div className="flex items-center justify-between">
                  <label className="block text-sm font-medium text-slate-700">
                    Voice / Speaker
                  </label>
                  <button
                    type="button"
                    onClick={() => setCustomTTSVoice((prev) => !prev)}
                    className="text-xs text-blue-600 hover:underline"
                  >
                    {customTTSVoice ? "Select from list" : "Custom Voice ID"}
                  </button>
                </div>
                {customTTSVoice ? (
                  <input
                    type="text"
                    value={config.voice_id}
                    onChange={(e) => updateConfig("voice_id", e.target.value)}
                    placeholder="e.g. autumn or cartesia-voice-uuid"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                ) : (
                  <select
                    value={config.voice_id}
                    onChange={(e) => {
                      if (e.target.value === "__custom__") {
                        setCustomTTSVoice(true);
                      } else {
                        updateConfig("voice_id", e.target.value);
                      }
                    }}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    {(PROVIDER_CATALOG[config.tts_provider_key]?.ttsVoices || []).map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.name} ({v.gender}{v.accent ? `, ${v.accent}` : ""})
                      </option>
                    ))}
                    <option value="__custom__">+ Enter custom voice ID...</option>
                  </select>
                )}
                {PROVIDER_CATALOG[config.tts_provider_key]?.ttsVoices?.find(
                  (v) => v.id === config.voice_id
                )?.description && (
                  <p className="mt-1 text-xs text-slate-500">
                    {
                      PROVIDER_CATALOG[config.tts_provider_key]?.ttsVoices?.find(
                        (v) => v.id === config.voice_id
                      )?.description
                    }
                  </p>
                )}
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-700">Speaking Speed</label>
                <div className="flex items-center gap-3">
                  <input
                    type="range"
                    min="0.7"
                    max="1.5"
                    step="0.05"
                    value={config.speaking_speed ?? 1.0}
                    onChange={(e) => updateConfig("speaking_speed", Number(e.target.value))}
                    className="mt-2 w-full accent-blue-600"
                  />
                  <span className="font-mono text-sm font-semibold text-slate-700">
                    {(config.speaking_speed ?? 1.0).toFixed(2)}x
                  </span>
                </div>
              </div>

              {/* TTS Language Notice if Groq selected for Indic languages */}
              {config.tts_provider_key === "groq" &&
                (config.supported_languages || []).some((l) =>
                  ["hi", "hi-in", "hinglish"].includes((l || "").toLowerCase())
                ) && (
                  <div className="md:col-span-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-xs text-blue-800">
                    💡 <strong>Tip for Multilingual Calls:</strong> Groq Canopy Labs TTS currently generates English speech. For agents speaking Hindi or Hinglish, select <strong>Sarvam Bulbul</strong> or <strong>Cartesia</strong> for native accent voice output.
                  </div>
                )}

              {/* TTS Stored Key Selection or Alert */}
              <div className="md:col-span-2">
                {matchingTTSConfigs.length > 0 ? (
                  <div>
                    <label className="block text-xs font-medium text-slate-500">
                      Organization Stored Key for TTS
                    </label>
                    <select
                      value={config.tts_provider_id ?? ""}
                      onChange={(e) => updateConfig("tts_provider_id", e.target.value || null)}
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                    >
                      <option value="">Auto-detect from Settings &rarr; AI Providers (Recommended)</option>
                      {matchingTTSConfigs.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.provider_key}) {p.is_default ? "— Default" : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : (
                  <div className="flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                      <span>
                        No API key found in dashboard for{" "}
                        <strong>
                          {PROVIDER_CATALOG[config.tts_provider_key]?.name || config.tts_provider_key}
                        </strong>
                        .
                      </span>
                    </div>
                    <Link
                      href="/settings?tab=providers"
                      target="_blank"
                      className="inline-flex items-center gap-1 font-semibold text-amber-900 underline hover:text-amber-950"
                    >
                      Add Key in Settings
                      <ExternalLink className="h-3 w-3" />
                    </Link>
                  </div>
                )}
              </div>

              {/* --- LLM PROVIDER & MODEL --- */}
              <div>
                <label className="block text-sm font-medium text-slate-700">
                  LLM Provider (Conversational Brain)
                </label>
                <select
                  value={config.llm_provider_key}
                  onChange={(e) => {
                    const key = e.target.value;
                    const cat = PROVIDER_CATALOG[key];
                    updateConfig("llm_provider_key", key);
                    const matching = providers.find(
                      (p) => p.category === "llm" && p.provider_key?.toLowerCase() === key.toLowerCase() && p.is_active
                    );
                    updateConfig("llm_provider_id", matching ? matching.id : null);
                    if (cat?.llmModels?.[0]) {
                      updateConfig("llm_model", cat.llmModels[0].id);
                      setCustomLLMModel(false);
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                >
                  {["groq", "sarvam", "openai", "google"].map((key) => {
                    const cat = PROVIDER_CATALOG[key];
                    const isConfigured = configuredProviderKeys.has(key);
                    return (
                      <option key={key} value={key}>
                        {cat?.name || key} {isConfigured ? "🟢 Ready" : "⚠️ Missing Key"}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <label className="block text-sm font-medium text-slate-700">LLM Model</label>
                  <button
                    type="button"
                    onClick={() => setCustomLLMModel((prev) => !prev)}
                    className="text-xs text-blue-600 hover:underline"
                  >
                    {customLLMModel ? "Select from list" : "Enter custom"}
                  </button>
                </div>
                {customLLMModel ? (
                  <input
                    type="text"
                    value={config.llm_model}
                    onChange={(e) => updateConfig("llm_model", e.target.value)}
                    placeholder="e.g. openai/gpt-oss-120b"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                ) : (
                  <select
                    value={config.llm_model}
                    onChange={(e) => {
                      if (e.target.value === "__custom__") {
                        setCustomLLMModel(true);
                      } else {
                        updateConfig("llm_model", e.target.value);
                      }
                    }}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    {(PROVIDER_CATALOG[config.llm_provider_key]?.llmModels || []).map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name} {m.badge ? `(${m.badge})` : ""}
                      </option>
                    ))}
                    <option value="__custom__">+ Enter custom model name...</option>
                  </select>
                )}
                {PROVIDER_CATALOG[config.llm_provider_key]?.llmModels?.find(
                  (m) => m.id === config.llm_model
                )?.description && (
                  <p className="mt-1 text-xs text-slate-500">
                    {
                      PROVIDER_CATALOG[config.llm_provider_key]?.llmModels?.find(
                        (m) => m.id === config.llm_model
                      )?.description
                    }
                  </p>
                )}
              </div>

              {/* LLM Stored Key Selection or Alert */}
              <div className="md:col-span-2">
                {matchingLLMConfigs.length > 0 ? (
                  <div>
                    <label className="block text-xs font-medium text-slate-500">
                      Organization Stored Key for LLM
                    </label>
                    <select
                      value={config.llm_provider_id ?? ""}
                      onChange={(e) => updateConfig("llm_provider_id", e.target.value || null)}
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                    >
                      <option value="">Auto-detect from Settings &rarr; AI Providers (Recommended)</option>
                      {matchingLLMConfigs.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.provider_key}) {p.is_default ? "— Default" : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : (
                  <div className="flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                      <span>
                        No API key found in dashboard for{" "}
                        <strong>
                          {PROVIDER_CATALOG[config.llm_provider_key]?.name || config.llm_provider_key}
                        </strong>
                        .
                      </span>
                    </div>
                    <Link
                      href="/settings?tab=providers"
                      target="_blank"
                      className="inline-flex items-center gap-1 font-semibold text-amber-900 underline hover:text-amber-950"
                    >
                      Add Key in Settings
                      <ExternalLink className="h-3 w-3" />
                    </Link>
                  </div>
                )}
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-700">Temperature</label>
                <div className="flex items-center gap-3">
                  <input
                    type="range"
                    min="0.0"
                    max="1.0"
                    step="0.05"
                    value={config.temperature}
                    onChange={(e) => updateConfig("temperature", Number(e.target.value))}
                    className="mt-2 w-full accent-blue-600"
                  />
                  <span className="font-mono text-sm font-semibold text-slate-700">
                    {config.temperature.toFixed(2)}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-400">
                  Lower = more focused and deterministic; Higher = more creative and varied.
                </p>
              </div>
            </>
          ) : (
            /* --- REALTIME MULTIMODAL MODE --- */
            <>
              <div className="md:col-span-2 rounded-lg border border-purple-200 bg-purple-50 p-4 text-xs text-purple-900">
                <div className="flex items-center gap-2 font-semibold">
                  <Sparkles className="h-4 w-4 text-purple-600" />
                  Realtime Multimodal Engine Active
                </div>
                <p className="mt-1 text-purple-700">
                  Audio streaming connects directly to speech-to-speech models without separate STT or TTS stages.
                  Supported natively by <strong>Google Gemini Live</strong> and <strong>OpenAI Realtime</strong>.
                </p>
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-700">Realtime Provider</label>
                <select
                  value={config.llm_provider_key}
                  onChange={(e) => {
                    const key = e.target.value;
                    const cat = PROVIDER_CATALOG[key];
                    updateConfig("llm_provider_key", key);
                    if (cat?.realtimeModels?.[0]) {
                      updateConfig("llm_model", cat.realtimeModels[0].id);
                    }
                    if (cat?.realtimeVoices?.[0]) {
                      updateConfig("voice_id", cat.realtimeVoices[0].id);
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                >
                  {["google", "openai"].map((key) => {
                    const cat = PROVIDER_CATALOG[key];
                    const isConfigured = configuredProviderKeys.has(key);
                    return (
                      <option key={key} value={key}>
                        {cat?.name || key} {isConfigured ? "🟢 Ready" : "⚠️ Missing Key"}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-700">Realtime Model</label>
                <select
                  value={config.llm_model}
                  onChange={(e) => updateConfig("llm_model", e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                >
                  {(PROVIDER_CATALOG[config.llm_provider_key]?.realtimeModels || []).map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} {m.badge ? `(${m.badge})` : ""}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-700">Realtime Voice</label>
                <select
                  value={config.voice_id}
                  onChange={(e) => updateConfig("voice_id", e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                >
                  {(PROVIDER_CATALOG[config.llm_provider_key]?.realtimeVoices || []).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name} ({v.gender}{v.description ? ` — ${v.description}` : ""})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-slate-700">Temperature</label>
                <div className="flex items-center gap-3">
                  <input
                    type="range"
                    min="0.0"
                    max="1.0"
                    step="0.05"
                    value={config.temperature}
                    onChange={(e) => updateConfig("temperature", Number(e.target.value))}
                    className="mt-2 w-full accent-blue-600"
                  />
                  <span className="font-mono text-sm font-semibold text-slate-700">
                    {config.temperature.toFixed(2)}
                  </span>
                </div>
              </div>

              {/* Realtime Stored Key */}
              <div className="md:col-span-2">
                {matchingLLMConfigs.length > 0 ? (
                  <div>
                    <label className="block text-xs font-medium text-slate-500">
                      Organization Stored Key for Realtime
                    </label>
                    <select
                      value={config.llm_provider_id ?? ""}
                      onChange={(e) => updateConfig("llm_provider_id", e.target.value || null)}
                      className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                    >
                      <option value="">Auto-detect from Settings &rarr; AI Providers (Recommended)</option>
                      {matchingLLMConfigs.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name} ({p.provider_key}) {p.is_default ? "— Default" : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : (
                  <div className="flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                      <span>
                        No API key found in dashboard for{" "}
                        <strong>
                          {PROVIDER_CATALOG[config.llm_provider_key]?.name || config.llm_provider_key}
                        </strong>
                        .
                      </span>
                    </div>
                    <Link
                      href="/settings?tab=providers"
                      target="_blank"
                      className="inline-flex items-center gap-1 font-semibold text-amber-900 underline hover:text-amber-950"
                    >
                      Add Key in Settings
                      <ExternalLink className="h-3 w-3" />
                    </Link>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {tab === "workflow" && (
        <div className="space-y-6 p-6">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Sales Workflow Stages</h3>
            <p className="text-xs text-slate-500">
              Configured stages tracked automatically during live calls.
            </p>
            <div className="mt-3 space-y-2">
              {config.workflow_stages_json.map((st, idx) => (
                <div key={`${st.stage}-${idx}`} className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <select
                    value={st.stage}
                    onChange={(e) => {
                      const next = [...config.workflow_stages_json];
                      next[idx] = { ...st, stage: e.target.value };
                      updateConfig("workflow_stages_json", next);
                    }}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
                  >
                    {workflowStageOptions.map((stage) => <option key={stage} value={stage}>{stage}</option>)}
                  </select>
                  <input
                    type="text"
                    value={st.goal}
                    onChange={(e) => {
                      const next = [...config.workflow_stages_json];
                      next[idx] = { ...st, goal: e.target.value };
                      updateConfig("workflow_stages_json", next);
                    }}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:col-span-2"
                  />
                </div>
              ))}
            </div>
          </div>

          <div className="border-t border-slate-200 pt-5">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Qualification Questions</h3>
                <p className="text-xs text-slate-500">
                  Answers extracted naturally and persisted per call.
                </p>
              </div>
              <button
                type="button"
                onClick={addQualificationField}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                + Add Question
              </button>
            </div>

            <div className="mt-3 space-y-2.5">
              {config.qualification_schema_json.map((q, idx) => (
                <div key={idx} className="grid grid-cols-1 gap-2 sm:grid-cols-4">
                  <input
                    type="text"
                    value={q.key}
                    onChange={(e) => {
                      const next = [...config.qualification_schema_json];
                      next[idx] = { ...q, key: e.target.value };
                      updateConfig("qualification_schema_json", next);
                    }}
                    placeholder="field_key"
                    className="rounded-lg border border-slate-300 px-3 py-1.5 font-mono text-xs"
                  />
                  <input
                    type="text"
                    value={q.question}
                    onChange={(e) => {
                      const next = [...config.qualification_schema_json];
                      next[idx] = { ...q, question: e.target.value };
                      updateConfig("qualification_schema_json", next);
                    }}
                    placeholder="Question to ask caller"
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:col-span-2"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      const next = config.qualification_schema_json.filter((_, i) => i !== idx);
                      updateConfig("qualification_schema_json", next);
                    }}
                    className="rounded-lg border border-red-200 px-2.5 py-1.5 text-xs text-red-600 hover:bg-red-50"
                  >
                    Remove
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "advanced" && (
        <div className="space-y-6 p-6">
          <label className="block text-sm font-medium text-slate-700">
            Human transfer destination
            <input
              type="text"
              value={String(config.handoff_rules_json.transfer_number ?? "")}
              onChange={(e) => updateConfig("handoff_rules_json", { transfer_number: e.target.value })}
              placeholder="E.164 phone number or SIP URI"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </label>
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            <div>
              <label className="block text-sm font-medium text-slate-700">
                Silence / Away Timeout (seconds)
              </label>
              <input
                type="number"
                min={5}
                max={120}
                value={config.call_timeout_seconds}
                onChange={(e) => updateConfig("call_timeout_seconds", Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700">
                Max Conversation Duration (seconds)
              </label>
              <input
                type="number"
                min={60}
                max={3600}
                value={config.max_duration_seconds}
                onChange={(e) => updateConfig("max_duration_seconds", Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div className="border-t border-slate-200 pt-5 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Safety &amp; Guardrails</h3>
                <p className="text-xs text-slate-500">
                  Protects both Chat and Voice against prompt injection, prompt/secret leaks, and off-policy topics.
                </p>
              </div>
              <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={guardrails.enabled}
                  onChange={(e) => updateGuardrails({ enabled: e.target.checked })}
                  className="h-4 w-4 rounded border-slate-300 accent-black"
                />
                Enabled
              </label>
            </div>

            {guardrails.enabled && (
              <div className="space-y-4 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="flex items-start gap-2.5 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={guardrails.block_prompt_injection}
                      onChange={(e) => updateGuardrails({ block_prompt_injection: e.target.checked })}
                      className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-black"
                    />
                    <span>
                      <strong className="block text-slate-900">Prompt-Injection &amp; Jailbreak Shield</strong>
                      Blocks instruction overrides &amp; role-tag spoofing pre-LLM.
                    </span>
                  </label>
                  <label className="flex items-start gap-2.5 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={guardrails.output_leak_guard}
                      onChange={(e) => updateGuardrails({ output_leak_guard: e.target.checked })}
                      className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-black"
                    />
                    <span>
                      <strong className="block text-slate-900">Output Prompt &amp; Secret Leak Guard</strong>
                      Prevents leaking system instructions or API keys/tokens.
                    </span>
                  </label>
                  <label className="flex items-start gap-2.5 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={guardrails.sanitize_retrieved_context}
                      onChange={(e) =>
                        updateGuardrails({ sanitize_retrieved_context: e.target.checked })
                      }
                      className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-black"
                    />
                    <span>
                      <strong className="block text-slate-900">Sanitize KB &amp; Tool Outputs</strong>
                      Isolates retrieved docs &amp; MCP/Composio text in passive data tags.
                    </span>
                  </label>
                  <label className="flex items-start gap-2.5 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={guardrails.ai_moderation}
                      onChange={(e) => updateGuardrails({ ai_moderation: e.target.checked })}
                      className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-black"
                    />
                    <span>
                      <strong className="block text-slate-900">AI Moderation Classifier</strong>
                      Runs org OpenAI Moderation / LLM safety check (adds latency).
                    </span>
                  </label>
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Blocked Topics / Phrases (comma-separated)
                  </label>
                  <input
                    type="text"
                    value={blockedTopicsInput}
                    onChange={(e) => {
                      const raw = e.target.value;
                      setBlockedTopicsInput(raw);
                      updateGuardrails({
                        blocked_topics: raw
                          .split(",")
                          .map((s) => s.trim())
                          .filter(Boolean),
                      });
                    }}
                    placeholder="e.g. competitor discount guarantee, crypto advice, legal advice"
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-700">
                    Safe Refusal Message
                  </label>
                  <textarea
                    rows={2}
                    value={guardrails.safe_refusal_message}
                    onChange={(e) => updateGuardrails({ safe_refusal_message: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      </div>

      <div className="flex justify-end">
        <button
          type="submit"
          disabled={submitting}
          className="rounded-lg bg-black px-4 py-2 text-[12.5px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
        >
          {submitting ? "Saving..." : submitLabel}
        </button>
      </div>
    </form>
  );
}
