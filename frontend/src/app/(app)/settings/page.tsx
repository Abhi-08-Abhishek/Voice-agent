"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Activity,
  Building2,
  CheckCircle2,
  KeyRound,
  PhoneCall,
  Plus,
  RefreshCw,
  Server,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { ComposioIntegrationsDeck } from "@/components/ComposioIntegrationsDeck";
import { useAuth } from "@/components/AuthProvider";
import { API_BASE, apiFetch } from "@/lib/api";
import type {
  Agent,
  Organization,
  PaginatedResponse,
  ProviderCategory,
  ProviderConfig,
  ProviderTestResult,
  TelephonyTrunk,
  TrunkSyncResponse,
} from "@/lib/types";

type SettingsTab = "providers" | "trunks" | "organization" | "diagnostics";

const PROVIDER_SUGGESTIONS: Record<ProviderCategory, string[]> = {
  stt: ["sarvam", "groq", "deepgram", "cartesia"],
  tts: ["groq", "sarvam", "cartesia", "elevenlabs", "google"],
  llm: ["groq", "sarvam", "openai", "google"],
  realtime: ["google", "openai"],
  composio: ["google_workspace"],
  mcp: ["custom_mcp", "gmail", "google_sheets", "google_calendar"],
  crm: ["hubspot", "zoho", "salesforce", "webhook"],
  graph: ["neo4j"],
};

function SettingsContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { organization, refreshMe } = useAuth();

  const currentTab = (searchParams.get("tab") as SettingsTab) || "providers";

  function setTab(tab: SettingsTab) {
    const params = new URLSearchParams(searchParams.toString());
    params.set("tab", tab);
    router.replace(`/settings?${params.toString()}`);
  }

  // Common notifications
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // ---------------------------------------------------------------------------
  // Tab 1: Providers State & Handlers
  // ---------------------------------------------------------------------------
  const [providers, setProviders] = useState<ProviderConfig[]>([]);
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [loadingProviders, setLoadingProviders] = useState(false);
  const [provName, setProvName] = useState("");
  const [provCategory, setProvCategory] = useState<ProviderCategory>("stt");
  const [provKey, setProvKey] = useState("sarvam");
  const [provApiKey, setProvApiKey] = useState("");
  const [providerOptions, setProviderOptions] = useState("{}");
  const [serviceAccount, setServiceAccount] = useState("");
  const [provEndpoint, setProvEndpoint] = useState("");
  const [neo4jUri, setNeo4jUri] = useState("");
  const [neo4jUsername, setNeo4jUsername] = useState("neo4j");
  const [neo4jPassword, setNeo4jPassword] = useState("");
  const [neo4jDatabase, setNeo4jDatabase] = useState("neo4j");
  const [testingProviderId, setTestingProviderId] = useState<string | null>(null);
  const [provIsDefault, setProvIsDefault] = useState(true);
  const [savingProvider, setSavingProvider] = useState(false);

  const loadProviders = useCallback(async (cat: string) => {
    setLoadingProviders(true);
    try {
      const params = new URLSearchParams({ page_size: "100" });
      if (cat) params.set("category", cat);
      const res = await apiFetch<PaginatedResponse<ProviderConfig>>(
        `/providers?${params.toString()}`
      );
      setProviders(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load provider configurations");
    } finally {
      setLoadingProviders(false);
    }
  }, []);

  useEffect(() => {
    if (currentTab === "providers") {
      void loadProviders(categoryFilter);
    }
  }, [currentTab, categoryFilter, loadProviders]);

  function handleCategoryChange(nextCat: ProviderCategory) {
    setProvCategory(nextCat);
    const suggestions = PROVIDER_SUGGESTIONS[nextCat];
    if (suggestions && suggestions.length > 0) {
      setProvKey(suggestions[0]);
    }
  }

  async function handleCreateProvider(e: React.FormEvent) {
    e.preventDefault();
    setSavingProvider(true);
    setError(null);
    setNotice(null);
    try {
      const credentials: Record<string, unknown> = {};
      const parsedOptions: unknown = JSON.parse(providerOptions);
      if (!parsedOptions || typeof parsedOptions !== "object" || Array.isArray(parsedOptions)) throw new Error("Provider options must be a JSON object.");
      const configJson: Record<string, unknown> = { ...parsedOptions };
      if (serviceAccount.trim() && provCategory === "tts" && ["google", "gemini"].includes(provKey)) {
        const account: unknown = JSON.parse(serviceAccount);
        if (!account || typeof account !== "object" || Array.isArray(account)) throw new Error("Service account credentials must be a JSON object.");
        credentials.service_account = account;
      }

      if (provCategory === "graph") {
        if (!neo4jUri.trim() || !neo4jUsername.trim() || !neo4jPassword.trim()) {
          setError("Enter Neo4j URI, username, and password.");
          setSavingProvider(false);
          return;
        }
        credentials.uri = neo4jUri.trim();
        credentials.username = neo4jUsername.trim();
        credentials.password = neo4jPassword;
        configJson.database = neo4jDatabase.trim() || "neo4j";
      } else {
        if (provApiKey.trim()) credentials.api_key = provApiKey.trim();
        if (provEndpoint.trim()) credentials.endpoint_url = provEndpoint.trim();
        if (Object.keys(credentials).length === 0) {
          setError("Enter an API key or endpoint credential.");
          setSavingProvider(false);
          return;
        }
      }

      await apiFetch<ProviderConfig>("/providers", {
        method: "POST",
        body: JSON.stringify({
          name: provName.trim(),
          category: provCategory,
          provider_key: provKey.trim().toLowerCase(),
          credentials,
          config_json: configJson,
          is_default: provIsDefault,
        }),
      });
      setProvName("");
      setProvApiKey("");
      setServiceAccount("");
      setProviderOptions("{}");
      setProvEndpoint("");
      setNeo4jUri("");
      setNeo4jPassword("");
      setNotice(
        provCategory === "graph"
          ? "Neo4j Graph DB verified and encrypted credentials saved."
          : "Encrypted provider credentials saved successfully.",
      );
      await loadProviders(categoryFilter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save provider");
    } finally {
      setSavingProvider(false);
    }
  }

  async function handleTestProvider(item: ProviderConfig) {
    setTestingProviderId(item.id);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<ProviderTestResult>(`/providers/${item.id}/test`, {
        method: "POST",
      });
      if (res.ok) setNotice(res.message);
      else setError(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Provider connectivity test failed");
    } finally {
      setTestingProviderId(null);
    }
  }

  async function handleSetDefaultProvider(item: ProviderConfig) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch<ProviderConfig>(`/providers/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_default: true, is_active: true }),
      });
      setNotice(`${item.name} set as default for ${item.category.toUpperCase()}.`);
      await loadProviders(categoryFilter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to set default provider");
    }
  }

  async function handleToggleProviderActive(item: ProviderConfig) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch<ProviderConfig>(`/providers/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !item.is_active }),
      });
      await loadProviders(categoryFilter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to toggle provider status");
    }
  }

  async function handleDeleteProvider(id: string) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/providers/${id}`, { method: "DELETE" });
      setNotice("Provider removed.");
      await loadProviders(categoryFilter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete provider");
    }
  }

  // ---------------------------------------------------------------------------
  // Tab 2: Trunks State & Handlers
  // ---------------------------------------------------------------------------
  const [trunks, setTrunks] = useState<TelephonyTrunk[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loadingTrunks, setLoadingTrunks] = useState(false);
  const [trunkName, setTrunkName] = useState("");
  const [carrier, setCarrier] = useState<TelephonyTrunk["carrier"]>("twilio");
  const [direction, setDirection] = useState<TelephonyTrunk["direction"]>("both");
  const [sipDomain, setSipDomain] = useState("");
  const [livekitTrunkId, setLivekitTrunkId] = useState("");
  const [inboundAgentId, setInboundAgentId] = useState("");
  const [callerId, setCallerId] = useState("");
  const [callerIdSeries, setCallerIdSeries] =
    useState<TelephonyTrunk["caller_id_series"]>("standard");
  const [cpsLimit, setCpsLimit] = useState(2);
  const [maxConcurrentCalls, setMaxConcurrentCalls] = useState(10);
  const [sipUsername, setSipUsername] = useState("");
  const [sipPassword, setSipPassword] = useState("");
  const [twilioAccountSid, setTwilioAccountSid] = useState("");
  const [twilioAuthToken, setTwilioAuthToken] = useState("");
  const [telnyxApiKey, setTelnyxApiKey] = useState("");
  const [syncingTrunkId, setSyncingTrunkId] = useState<string | null>(null);
  const [savingTrunk, setSavingTrunk] = useState(false);
  const [detectingNumber, setDetectingNumber] = useState(false);

  async function handleAutoDetectNumber() {
    if (!twilioAccountSid.trim() || !twilioAuthToken.trim()) {
      setError("Please enter your Twilio Account SID and Auth Token first.");
      return;
    }
    setDetectingNumber(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{ phone_number: string | null; detected: boolean; message: string }>(
        "/telephony/detect-number",
        {
          method: "POST",
          body: JSON.stringify({
            carrier: "twilio",
            account_sid: twilioAccountSid.trim(),
            auth_token: twilioAuthToken.trim(),
          }),
        }
      );
      if (res.detected && res.phone_number) {
        setCallerId(res.phone_number);
        setNotice(res.message);
      } else {
        setError(res.message);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to auto-detect number");
    } finally {
      setDetectingNumber(false);
    }
  }

  const loadTrunks = useCallback(async () => {
    setLoadingTrunks(true);
    try {
      const [trunkRes, agentRes] = await Promise.all([
        apiFetch<PaginatedResponse<TelephonyTrunk>>("/telephony/trunks?page_size=100"),
        apiFetch<PaginatedResponse<Agent>>("/agents?page_size=100"),
      ]);
      setTrunks(trunkRes.items);
      setAgents(agentRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load SIP trunks");
    } finally {
      setLoadingTrunks(false);
    }
  }, []);

  useEffect(() => {
    if (currentTab === "trunks") {
      void loadTrunks();
    }
  }, [currentTab, loadTrunks]);

  async function handleCreateTrunk(e: React.FormEvent) {
    e.preventDefault();
    setSavingTrunk(true);
    setError(null);
    setNotice(null);
    const cleanSipDomain = sipDomain.trim().replace(/^https?:\/\//i, "").replace(/\/.*$/, "");
    const cleanCallerId = callerId.trim();

    if (!cleanSipDomain) {
      setError("SIP Domain is required (e.g. your-trunk.pstn.twilio.com).");
      setSavingTrunk(false);
      return;
    }

    if (!cleanCallerId) {
      setError("Enter a caller ID or use Detect to select a real number.");
      setSavingTrunk(false);
      return;
    }
    if (cleanCallerId) {
      if (cleanCallerId.includes("@") || !/^\+?[0-9]{4,20}$/.test(cleanCallerId)) {
        setError(
          "Caller ID must be a valid phone number in E.164 format with country code (e.g. +14155552671 or +919876543210), not an email address."
        );
        setSavingTrunk(false);
        return;
      }
    }

    const authCredentials: Record<string, string> = {};
    if (twilioAccountSid.trim()) authCredentials.account_sid = twilioAccountSid.trim();
    if (twilioAuthToken.trim()) authCredentials.auth_token = twilioAuthToken.trim();
    if (telnyxApiKey.trim()) authCredentials.telnyx_api_key = telnyxApiKey.trim();
    if (sipUsername.trim()) {
      authCredentials.username = sipUsername.trim();
      authCredentials.sip_username = sipUsername.trim();
    }
    if (sipPassword.trim()) {
      authCredentials.password = sipPassword.trim();
      authCredentials.sip_password = sipPassword.trim();
    }

    if (carrier === "twilio" && direction !== "inbound" && !livekitTrunkId.trim() && (!authCredentials.username || !authCredentials.password)) {
      setError("Enter the Twilio SIP credential-list username and password, or select an existing LiveKit trunk.");
      setSavingTrunk(false);
      return;
    }

    if (carrier === "telnyx" && (!authCredentials.username || !authCredentials.password)) {
      setError("Both Telnyx SIP Connection Username and Password are required.");
      setSavingTrunk(false);
      return;
    }

    try {
      await apiFetch<TelephonyTrunk>("/telephony/trunks", {
        method: "POST",
        body: JSON.stringify({
          name: trunkName.trim(),
          carrier,
          direction,
          sip_domain: cleanSipDomain,
          livekit_trunk_id: livekitTrunkId.trim() || null,
          caller_id: cleanCallerId || null,
          caller_id_series: callerIdSeries,
          cps_limit: cpsLimit,
          max_concurrent_calls: maxConcurrentCalls,
          auth_credentials: authCredentials,
          config_json: { inbound_agent_id: inboundAgentId || null },
        }),
      });
      setTrunkName("");
      setSipDomain("");
      setCallerId("");
      setLivekitTrunkId("");
      setSipUsername("");
      setSipPassword("");
      setTwilioAccountSid("");
      setTwilioAuthToken("");
      setTelnyxApiKey("");
      setNotice("Telephony trunk registered with encrypted credentials.");
      await loadTrunks();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create telephony trunk");
    } finally {
      setSavingTrunk(false);
    }
  }

  async function handleToggleTrunkActive(trunk: TelephonyTrunk) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch<TelephonyTrunk>(`/telephony/trunks/${trunk.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: !trunk.is_active }),
      });
      await loadTrunks();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update SIP trunk");
    }
  }

  async function handleSyncLiveKit(trunkId: string) {
    setError(null);
    setNotice(null);
    setSyncingTrunkId(trunkId);
    try {
      const res = await apiFetch<TrunkSyncResponse>(`/telephony/trunks/${trunkId}/sync-livekit`, {
        method: "POST",
      });
      setNotice(
        `${res.message} (Outbound: ${res.livekit_outbound_trunk_id ?? "-"}, Inbound: ${res.livekit_inbound_trunk_id ?? "-"})`
      );
      await loadTrunks();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to sync trunk with LiveKit SIP");
    } finally {
      setSyncingTrunkId(null);
    }
  }

  async function handleDeleteTrunk(id: string) {
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/telephony/trunks/${id}`, { method: "DELETE" });
      setNotice("Telephony trunk deleted.");
      await loadTrunks();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete SIP trunk");
    }
  }

  // ---------------------------------------------------------------------------
  // Tab 3: Organization & DPDP State & Handlers
  // ---------------------------------------------------------------------------
  const [orgName, setOrgName] = useState(organization?.name ?? "");
  const [dltEntityId, setDltEntityId] = useState(organization?.dlt_entity_id ?? "");
  const [defaultTimezone, setDefaultTimezone] = useState(
    organization?.default_timezone ?? ""
  );
  const [retentionDays, setRetentionDays] = useState(
    organization?.data_retention_days ?? 180
  );
  const [callingStart, setCallingStart] = useState("");
  const [callingEnd, setCallingEnd] = useState("");
  const [savingOrg, setSavingOrg] = useState(false);

  useEffect(() => {
    if (organization) {
      setOrgName(organization.name);
      setDltEntityId(organization.dlt_entity_id ?? "");
      setDefaultTimezone(organization.default_timezone);
      setCallingStart(organization.compliance_settings_json.calling_hours?.start ?? "");
      setCallingEnd(organization.compliance_settings_json.calling_hours?.end ?? "");
      setRetentionDays(organization.data_retention_days || 180);
    }
  }, [organization]);

  async function handleSaveOrg(e: React.FormEvent) {
    e.preventDefault();
    setSavingOrg(true);
    setError(null);
    setNotice(null);
    try {
      await apiFetch<Organization>("/auth/organization", {
        method: "PATCH",
        body: JSON.stringify({
          name: orgName.trim(),
          dlt_entity_id: dltEntityId.trim() || null,
          default_timezone: defaultTimezone.trim(),
          data_retention_days: retentionDays,
          compliance_settings_json: { ...organization?.compliance_settings_json, calling_hours: { ...organization?.compliance_settings_json.calling_hours, start: callingStart, end: callingEnd } },
        }),
      });
      setNotice("Organization & DPDP settings updated.");
      await refreshMe();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update organization settings");
    } finally {
      setSavingOrg(false);
    }
  }

  // ---------------------------------------------------------------------------
  // Tab 4: Diagnostics State & Probes
  // ---------------------------------------------------------------------------
  const [diagData, setDiagData] = useState<{
    live?: { status: string; environment: string };
    ready?: { status: string; environment: string; database: string; redis: string };
  } | null>(null);
  const [diagLoading, setDiagLoading] = useState(false);

  const runDiagnostics = useCallback(async () => {
    setDiagLoading(true);
    setError(null);
    try {
      const [liveRes, readyRes] = await Promise.all([
        apiFetch<{ status: string; environment: string }>("/health/live"),
        apiFetch<{ status: string; environment: string; database: string; redis: string }>(
          "/health/ready"
        ),
      ]);
      setDiagData({ live: liveRes, ready: readyRes });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to probe health endpoints");
    } finally {
      setDiagLoading(false);
    }
  }, []);

  useEffect(() => {
    if (currentTab === "diagnostics") {
      void runDiagnostics();
    }
  }, [currentTab, runDiagnostics]);

  return (
    <AppShell
      title="Settings & Configuration"
      subtitle="Centralized configuration for AI provider credentials, Twilio SIP trunks, organization policies, and platform health."
    >
      {/* Alert Notices */}
      {error && (
        <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="mb-5 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[12.5px] text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Primary Tab Navigation */}
      <div className="mb-5 flex flex-wrap items-center gap-1 p-0.5 bg-gray-100 rounded-lg text-[12px] font-medium w-fit">
        <button
          type="button"
          onClick={() => setTab("providers")}
          className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 transition cursor-pointer ${
            currentTab === "providers"
              ? "bg-white text-gray-900 shadow-2xs font-semibold"
              : "text-gray-600 hover:text-gray-900"
          }`}
        >
          <KeyRound className="h-3.5 w-3.5" />
          <span>AI Providers & Credentials</span>
          {providers.length > 0 && (
            <span className="rounded bg-gray-100 px-1.5 py-0.2 text-[10px] font-mono text-gray-700">
              {providers.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setTab("trunks")}
          className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 transition cursor-pointer ${
            currentTab === "trunks"
              ? "bg-white text-gray-900 shadow-2xs font-semibold"
              : "text-gray-600 hover:text-gray-900"
          }`}
        >
          <PhoneCall className="h-3.5 w-3.5" />
          <span>Telephony & SIP Trunks</span>
          {trunks.length > 0 && (
            <span className="rounded bg-gray-100 px-1.5 py-0.2 text-[10px] font-mono text-gray-700">
              {trunks.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setTab("organization")}
          className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 transition cursor-pointer ${
            currentTab === "organization"
              ? "bg-white text-gray-900 shadow-2xs font-semibold"
              : "text-gray-600 hover:text-gray-900"
          }`}
        >
          <Building2 className="h-3.5 w-3.5" />
          <span>Organization & DPDP</span>
        </button>

        <button
          type="button"
          onClick={() => setTab("diagnostics")}
          className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 transition cursor-pointer ${
            currentTab === "diagnostics"
              ? "bg-white text-gray-900 shadow-2xs font-semibold"
              : "text-gray-600 hover:text-gray-900"
          }`}
        >
          <Activity className="h-3.5 w-3.5" />
          <span>System Diagnostics</span>
        </button>
      </div>

      {/* ------------------------------------------------------------------- */}
      {/* TAB 1: AI PROVIDERS & CREDENTIALS                                   */}
      {/* ------------------------------------------------------------------- */}
      {currentTab === "providers" && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
          <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <div className="mb-3.5 flex items-center gap-2">
              <Plus className="h-4 w-4 text-gray-700" />
              <h2 className="text-[13px] font-semibold text-gray-900">Add Provider Key</h2>
            </div>

            <form onSubmit={handleCreateProvider} className="space-y-3.5">
              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Display Name</label>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={provName}
                  onChange={(e) => setProvName(e.target.value)}
                  placeholder="e.g. OpenAI GPT-4o Prod"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Category</label>
                  <select
                    value={provCategory}
                    onChange={(e) => handleCategoryChange(e.target.value as ProviderCategory)}
                    className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                  >
                    <option value="stt">STT (Speech-to-Text)</option>
                    <option value="tts">TTS (Text-to-Speech)</option>
                    <option value="llm">LLM (Language Model)</option>
                    <option value="realtime">Realtime Model</option>
                    <option value="composio">Composio (Google & Workspace)</option>
                    <option value="mcp">MCP Integration</option>
                    <option value="crm">CRM Webhook</option>
                    <option value="graph">Graph DB (Neo4j)</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">Provider</label>
                  <select
                    value={provKey}
                    onChange={(e) => setProvKey(e.target.value)}
                    className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                  >
                    {PROVIDER_SUGGESTIONS[provCategory].map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {provCategory === "graph" ? (
                <div className="space-y-3">
                  <div>
                    <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                      Neo4j Connection URI
                    </label>
                    <input
                      type="text"
                      value={neo4jUri}
                      onChange={(e) => setNeo4jUri(e.target.value)}
                      placeholder="neo4j+s://xxxx.databases.neo4j.io or bolt://localhost:7687"
                      className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                        Username
                      </label>
                      <input
                        type="text"
                        value={neo4jUsername}
                        onChange={(e) => setNeo4jUsername(e.target.value)}
                        placeholder="neo4j"
                        className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                        Database
                      </label>
                      <input
                        type="text"
                        value={neo4jDatabase}
                        onChange={(e) => setNeo4jDatabase(e.target.value)}
                        placeholder="neo4j"
                        className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                      Password
                    </label>
                    <input
                      type="password"
                      value={neo4jPassword}
                      onChange={(e) => setNeo4jPassword(e.target.value)}
                      placeholder="Neo4j database password"
                      className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                    />
                    <p className="mt-1 text-[11px] text-gray-500">
                      Connectivity is tested live against Neo4j before saving credentials.
                    </p>
                  </div>
                </div>
              ) : (
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                    {provCategory === "composio" ? "Composio API Key" : "API Key / Token"}
                  </label>
                  <input
                    type="password"
                    value={provApiKey}
                    onChange={(e) => setProvApiKey(e.target.value)}
                    placeholder={
                      provCategory === "composio"
                        ? "Paste your Composio API key..."
                        : "sk-... or provider token"
                    }
                    className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                  />
                  {provCategory === "composio" && (
                    <p className="mt-1 text-[11px] text-gray-500 leading-relaxed">
                      Supports both <strong>Developer Keys</strong> (<code className="rounded bg-gray-100 px-1 text-gray-700 font-mono">ak_...</code> from <a href="https://app.composio.dev/settings" target="_blank" rel="noreferrer" className="text-blue-600 underline">app.composio.dev</a> for in-app Google popups) and <strong>MCP Consumer Keys</strong> (<code className="rounded bg-gray-100 px-1 text-gray-700 font-mono">ck_...</code> from <a href="https://dashboard.composio.dev" target="_blank" rel="noreferrer" className="text-blue-600 underline">dashboard.composio.dev/connect</a>).
                    </p>
                  )}
                </div>
              )}

              {(provCategory === "mcp" || provCategory === "crm") && (
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                    Endpoint / MCP Server URL (optional)
                  </label>
                  <input
                    type="url"
                    value={provEndpoint}
                    onChange={(e) => setProvEndpoint(e.target.value)}
                    placeholder="https://mcp.example.com/sse"
                    className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                  />
                </div>
              )}

              {provCategory === "tts" && ["google", "gemini"].includes(provKey) && (
                <div>
                  <label className="mb-1 block text-xs font-medium">Google Cloud service account JSON</label>
                  <textarea value={serviceAccount} onChange={(e) => setServiceAccount(e.target.value)} rows={5} autoComplete="off" spellCheck={false} className="w-full rounded-lg border border-gray-200 p-2 font-mono text-xs" />
                  <p className="mt-1 text-xs text-gray-500">Stored encrypted. Cloud TTS uses service account credentials.</p>
                </div>
              )}
              <div>
                <label className="mb-1 block text-xs font-medium">Provider options (JSON)</label>
                <textarea value={providerOptions} onChange={(e) => setProviderOptions(e.target.value)} rows={3} spellCheck={false} className="w-full rounded-lg border border-gray-200 p-2 font-mono text-xs" />
                {provCategory === "realtime" && <p className="mt-1 text-xs text-gray-500">Set chat_model to the text model to use for chat, memory, and call reviews.</p>}
              </div>

              <label className="flex items-center gap-2 text-[12px] text-gray-700">
                <input
                  type="checkbox"
                  checked={provIsDefault}
                  onChange={(e) => setProvIsDefault(e.target.checked)}
                  className="rounded border-gray-300 text-gray-900"
                />
                Set as organization default for {provCategory.toUpperCase()}
              </label>

              <button
                type="submit"
                disabled={savingProvider}
                className="w-full rounded-lg bg-black px-4 py-2 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
              >
                {savingProvider ? "Encrypting & Saving..." : "Save Provider Credential"}
              </button>
            </form>
          </div>

          <div className="lg:col-span-2 rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e5e7eb] px-5 py-3">
              <div className="flex items-center gap-2">
                <KeyRound className="h-4 w-4 text-gray-500" />
                <h2 className="text-[13px] font-semibold text-gray-900">
                  Configured Provider Keys ({providers.length})
                </h2>
              </div>

              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded-lg border border-gray-200 bg-white px-2.5 py-1 text-[12px] text-gray-700 focus:border-gray-400 focus:outline-none"
              >
                <option value="">All categories</option>
                <option value="stt">STT</option>
                <option value="tts">TTS</option>
                <option value="llm">LLM</option>
                <option value="realtime">Realtime</option>
                <option value="composio">Composio</option>
                <option value="mcp">MCP</option>
                <option value="crm">CRM</option>
                <option value="graph">Graph (Neo4j)</option>
              </select>
            </div>

            {loadingProviders ? (
              <p className="p-6 text-center text-[12.5px] text-gray-500">Loading providers...</p>
            ) : providers.length === 0 ? (
              <div className="p-10 text-center">
                <ShieldCheck className="mx-auto mb-2 h-7 w-7 text-gray-400" />
                <p className="text-[13px] font-medium text-gray-900">No provider credentials saved</p>
                <p className="mt-1 text-[12px] text-gray-500">
                  Add your OpenAI, Sarvam, Deepgram, Cartesia, ElevenLabs, Groq, or Google keys on
                  the left.
                </p>
              </div>
            ) : (
              <div className="divide-y divide-gray-100">
                {providers.map((item) => (
                  <div
                    key={item.id}
                    className="flex flex-col gap-3 px-5 py-3.5"
                  >
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-[13px] text-gray-900">{item.name}</span>
                          <span className="rounded bg-gray-100 px-2 py-0.5 text-[10.5px] font-mono font-semibold uppercase text-gray-700">
                            {item.category}
                          </span>
                          <span className="rounded bg-gray-100 border border-[#e5e7eb] px-2 py-0.5 text-[10.5px] font-mono font-medium text-gray-700">
                            {item.provider_key}
                          </span>
                          {item.is_default && (
                            <span className="rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[10.5px] font-medium text-emerald-700">
                              Default
                            </span>
                          )}
                          {!item.is_active && (
                            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10.5px] text-gray-500">
                              Disabled
                            </span>
                          )}
                        </div>
                        <p className="mt-1 text-[11.5px] font-mono text-gray-500">
                          Stored hints:{" "}
                          {Object.entries(item.credentials_hint_json)
                            .map(([k, v]) => `${k}: ${v}`)
                            .join(" · ") || "encrypted"}
                        </p>
                      </div>

                      <div className="flex items-center gap-1.5">
                        {item.category === "graph" && (
                          <button
                            type="button"
                            onClick={() => handleTestProvider(item)}
                            disabled={testingProviderId === item.id}
                            className="rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer disabled:opacity-50"
                          >
                            {testingProviderId === item.id ? "Testing..." : "Test Connection"}
                          </button>
                        )}
                        {!item.is_default && (
                          <button
                            type="button"
                            onClick={() => handleSetDefaultProvider(item)}
                            className="rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer"
                          >
                            Set Default
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => handleToggleProviderActive(item)}
                          className="rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer"
                        >
                          {item.is_active ? "Disable" : "Enable"}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteProvider(item.id)}
                          title="Delete provider"
                          className="rounded-md border border-rose-200 p-1.5 text-rose-600 hover:bg-rose-50 cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    {/* Inline Google Workspace & Composio Tool Connectors */}
                    {item.category === "composio" && (
                      <ComposioIntegrationsDeck />
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ------------------------------------------------------------------- */}
      {/* TAB 2: TELEPHONY & SIP TRUNKS                                       */}
      {/* ------------------------------------------------------------------- */}
      {currentTab === "trunks" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="mb-4 flex items-center gap-2">
              <Plus className="h-4 w-4 text-blue-600" />
              <h2 className="text-sm font-semibold text-slate-900">Register SIP Trunk</h2>
            </div>

            <form onSubmit={handleCreateTrunk} className="space-y-3.5">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Trunk Name</label>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={trunkName}
                  onChange={(e) => setTrunkName(e.target.value)}
                  placeholder="Twilio India Sales Trunk"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">Carrier</label>
                  <select
                    value={carrier}
                    onChange={(e) => {
                      const newCarrier = e.target.value as TelephonyTrunk["carrier"];
                      setCarrier(newCarrier);
                      if (newCarrier === "telnyx") {
                        if (!sipDomain || sipDomain.includes("twilio.com")) {
                          setSipDomain("sip.telnyx.com");
                        }
                      } else if (newCarrier === "twilio") {
                        if (sipDomain === "sip.telnyx.com") {
                          setSipDomain("");
                        }
                      }
                    }}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    <option value="telnyx">Telnyx Elastic SIP (Trial Compatible)</option>
                    <option value="twilio">Twilio Elastic SIP</option>
                    <option value="plivo">Plivo</option>
                    <option value="exotel">Exotel</option>
                    <option value="custom_sip">Custom SIP</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">Direction</label>
                  <select
                    value={direction}
                    onChange={(e) => setDirection(e.target.value as TelephonyTrunk["direction"])}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    <option value="both">Both</option>
                    <option value="inbound">Inbound</option>
                    <option value="outbound">Outbound</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">SIP Domain</label>
                <input
                  type="text"
                  required
                  value={sipDomain}
                  onChange={(e) => setSipDomain(e.target.value)}
                  placeholder={
                    carrier === "telnyx"
                      ? "sip.telnyx.com"
                      : carrier === "twilio"
                      ? "your-company.pstn.twilio.com"
                      : "sip.your-carrier.com"
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                />
                <p className="mt-1 text-[11px] text-slate-500">
                  {carrier === "telnyx"
                    ? "Telnyx Termination SIP Domain (default: sip.telnyx.com)."
                    : carrier === "twilio"
                    ? "Twilio Termination SIP Domain (e.g. your-trunk.pstn.twilio.com)."
                    : "Carrier Termination SIP Domain (FQDN, do not include https://)."}
                </p>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="block text-xs font-medium text-slate-700">
                      Caller ID (Phone Number)
                    </label>
                    {carrier === "twilio" && (
                      <button
                        type="button"
                        disabled={detectingNumber || !twilioAccountSid || !twilioAuthToken}
                        onClick={handleAutoDetectNumber}
                        className="text-[11px] font-medium text-blue-600 hover:text-blue-800 disabled:opacity-50"
                      >
                        {detectingNumber ? "Detecting..." : "Auto-detect from Twilio"}
                      </button>
                    )}
                  </div>
                  <input
                    type="tel"
                    value={callerId}
                    onChange={(e) => setCallerId(e.target.value)}
                    placeholder="+919876543210 or +1..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                  <p className="mt-1 text-[11px] text-slate-500">
                    Phone number with country code (e.g. +91... or +1...). Not an email.
                  </p>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Caller ID Series
                  </label>
                  <select
                    value={callerIdSeries}
                    onChange={(e) =>
                      setCallerIdSeries(e.target.value as TelephonyTrunk["caller_id_series"])
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    <option value="standard">Standard E.164</option>
                    <option value="160">160-Series (TRAI Tx)</option>
                    <option value="140">140-Series (TRAI Promo)</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">CPS Limit</label>
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={cpsLimit}
                    onChange={(e) => setCpsLimit(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Max Concurrent
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={maxConcurrentCalls}
                    onChange={(e) => setMaxConcurrentCalls(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  LiveKit Outbound Trunk ID (optional)
                </label>
                <input
                  type="text"
                  value={livekitTrunkId}
                  onChange={(e) => setLivekitTrunkId(e.target.value)}
                  placeholder="ST_... or auto-sync"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                />
              </div>

              {direction !== "outbound" && (
                <div>
                  <label className="mb-1 block text-xs font-medium text-slate-700">
                    Default Inbound AI Agent
                  </label>
                  <select
                    value={inboundAgentId}
                    onChange={(e) => setInboundAgentId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
                  >
                    <option value="">None (Reject inbound)</option>
                    {agents.map((ag) => (
                      <option key={ag.id} value={ag.id}>
                        {ag.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {carrier === "twilio" ? (
                <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-semibold text-slate-700">Twilio Elastic SIP Credentials</p>
                    <span className="text-[11px] font-medium text-slate-500">Encrypted</span>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-600">
                      Twilio Account SID
                    </label>
                    <input
                      type="text"
                      value={twilioAccountSid}
                      onChange={(e) => setTwilioAccountSid(e.target.value)}
                      placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-600">
                      Twilio Auth Token
                    </label>
                    <input
                      type="password"
                      value={twilioAuthToken}
                      onChange={(e) => setTwilioAuthToken(e.target.value)}
                      placeholder="••••••••••••••••"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-600">SIP credential-list username</label>
                    <input value={sipUsername} onChange={(e) => setSipUsername(e.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs" />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-600">SIP credential-list password</label>
                    <input type="password" value={sipPassword} onChange={(e) => setSipPassword(e.target.value)} className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs" />
                  </div>
                </div>
              ) : carrier === "telnyx" ? (
                <div className="space-y-3 rounded-lg border border-emerald-200 bg-emerald-50/40 p-3">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-semibold text-slate-800">Telnyx SIP Connection Credentials</p>
                    <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                      Trial Compatible
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-600">
                    From Telnyx Portal &rarr; <strong>Voice</strong> &rarr; <strong>SIP Trunking</strong> &rarr; Your Connection &rarr; <strong>Authentication (Credentials)</strong>.
                  </p>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-700">
                      SIP Connection Username <span className="text-red-500">*</span>
                    </label>
                    <input
                      type="text"
                      required
                      value={sipUsername}
                      onChange={(e) => setSipUsername(e.target.value)}
                      placeholder="e.g. voicesales_agent"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-700">
                      SIP Connection Password <span className="text-red-500">*</span>
                    </label>
                    <input
                      type="password"
                      required
                      value={sipPassword}
                      onChange={(e) => setSipPassword(e.target.value)}
                      placeholder="••••••••••••••••"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-700">
                      Telnyx API Key (V2, optional)
                    </label>
                    <input
                      type="password"
                      value={telnyxApiKey}
                      onChange={(e) => setTelnyxApiKey(e.target.value)}
                      placeholder="KEY018... (optional for webhook reporting)"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-emerald-500 focus:outline-none"
                    />
                  </div>
                </div>
              ) : (
                <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs font-semibold text-slate-700">SIP Digest Authentication</p>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-600">Username</label>
                    <input
                      type="text"
                      value={sipUsername}
                      onChange={(e) => setSipUsername(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-slate-600">Password</label>
                    <input
                      type="password"
                      value={sipPassword}
                      onChange={(e) => setSipPassword(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
                    />
                  </div>
                </div>
              )}

              <button
                type="submit"
                disabled={savingTrunk}
                className="w-full rounded-lg bg-black px-4 py-2 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
              >
                {savingTrunk ? "Encrypting & Registering..." : "Save & Register Trunk"}
              </button>
            </form>
          </div>

          <div className="lg:col-span-2 rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex items-center justify-between border-b border-[#e5e7eb] px-5 py-3">
              <div className="flex items-center gap-2">
                <PhoneCall className="h-4 w-4 text-gray-500" />
                <h2 className="text-[13px] font-semibold text-gray-900">
                  Registered Trunks ({trunks.length})
                </h2>
              </div>
            </div>

            {loadingTrunks ? (
              <p className="p-6 text-center text-[12.5px] text-gray-500">Loading telephony trunks...</p>
            ) : trunks.length === 0 ? (
              <div className="p-10 text-center">
                <PhoneCall className="mx-auto mb-2 h-7 w-7 text-gray-400" />
                <p className="text-[13px] font-medium text-gray-900">No SIP trunks registered</p>
                <p className="mt-1 text-[12px] text-gray-500">
                  Connect Twilio Elastic SIP or your Indian carrier trunk on the left.
                </p>
              </div>
            ) : (
              <div className="divide-y divide-gray-100">
                {trunks.map((t) => (
                  <div
                    key={t.id}
                    className="flex flex-col gap-3 px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[13px] text-gray-900">{t.name}</span>
                        <span className="rounded bg-gray-100 px-2 py-0.5 text-[10.5px] font-mono font-semibold uppercase text-gray-700">
                          {t.carrier}
                        </span>
                        <span className="rounded bg-gray-100 border border-[#e5e7eb] px-2 py-0.5 text-[10.5px] font-mono font-medium text-gray-700">
                          {t.direction}
                        </span>
                        {t.caller_id_series !== "standard" && (
                          <span className="rounded bg-amber-50 px-2 py-0.5 text-[10.5px] font-medium text-amber-700">
                            {t.caller_id_series}
                          </span>
                        )}
                        {!t.is_active && (
                          <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10.5px] text-gray-500">
                            Disabled
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-[11.5px] font-mono text-gray-500">
                        {t.sip_domain} {t.caller_id ? `· Caller ID: ${t.caller_id}` : ""} · CPS:{" "}
                        {t.cps_limit} · Max: {t.max_concurrent_calls}
                      </p>
                      <p className="mt-0.5 text-[11px] font-mono text-gray-400">
                        LiveKit Trunk ID: {t.livekit_trunk_id ?? "not synced"}
                      </p>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleSyncLiveKit(t.id)}
                        disabled={syncingTrunkId === t.id}
                        className="flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer disabled:opacity-50"
                      >
                        <RefreshCw
                          className={`h-3 w-3 ${syncingTrunkId === t.id ? "animate-spin" : ""}`}
                        />
                        Sync LiveKit
                      </button>
                      <button
                        type="button"
                        onClick={() => handleToggleTrunkActive(t)}
                        className="rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer"
                      >
                        {t.is_active ? "Disable" : "Enable"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteTrunk(t.id)}
                        title="Delete trunk"
                        className="rounded-md border border-rose-200 p-1.5 text-rose-600 hover:bg-rose-50 cursor-pointer"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* ------------------------------------------------------------------- */}
      {/* TAB 3: ORGANIZATION & DPDP COMPLIANCE                               */}
      {/* ------------------------------------------------------------------- */}
      {currentTab === "organization" && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <div className="mb-3.5 flex items-center gap-2">
              <Building2 className="h-4 w-4 text-gray-700" />
              <h2 className="text-[13px] font-semibold text-gray-900">Organization Profile & Rules</h2>
            </div>

            <form onSubmit={handleSaveOrg} className="space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <label className="text-xs font-medium">Calling window starts<input required type="time" value={callingStart} onChange={(e) => setCallingStart(e.target.value)} className="mt-1 block w-full rounded-lg border border-gray-200 p-2" /></label>
                <label className="text-xs font-medium">Calling window ends<input required type="time" value={callingEnd} onChange={(e) => setCallingEnd(e.target.value)} className="mt-1 block w-full rounded-lg border border-gray-200 p-2" /></label>
              </div>
              <p className="text-xs text-gray-500">Applied in the lead&apos;s timezone, or the workspace timezone when none is set.</p>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  Organization Name
                </label>
                <input
                  type="text"
                  required
                  minLength={2}
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  Default Calling Timezone
                </label>
                <input
                  type="text"
                  required
                  value={defaultTimezone}
                  onChange={(e) => setDefaultTimezone(e.target.value)}
                  placeholder="Asia/Kolkata"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                />
                <p className="mt-1 text-[11px] text-gray-500">
                  Controls TRAI calling window calculation (09:00–19:00 local time).
                </p>
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  TRAI DLT Entity ID (India Calling Compliance)
                </label>
                <input
                  type="text"
                  value={dltEntityId}
                  onChange={(e) => setDltEntityId(e.target.value)}
                  placeholder="e.g. 1701xxxxxxxxxxxx"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                />
                <p className="mt-1 text-[11px] text-gray-500">
                  Registered Telemarketer Entity ID for TRAI TCCCPR compliance.
                </p>
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  DPDP Act 2023 Data Retention Period (Days)
                </label>
                <input
                  type="number"
                  min={1}
                  max={3650}
                  value={retentionDays}
                  onChange={(e) => setRetentionDays(Number(e.target.value))}
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                />
                <p className="mt-1 text-[11px] text-gray-500">
                  Automated retention sweep deletes audio recordings and anonymizes lead transcripts
                  older than this period (default 180 days).
                </p>
              </div>

              <button
                type="submit"
                disabled={savingOrg}
                className="rounded-lg bg-black px-4 py-2 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
              >
                {savingOrg ? "Updating Settings..." : "Save Organization Settings"}
              </button>
            </form>
          </div>

          <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <h2 className="text-[13px] font-semibold text-gray-900 mb-3">Organization Meta</h2>
            <dl className="divide-y divide-gray-100 text-[12px]">
              <div className="py-2.5 flex justify-between">
                <dt className="text-gray-500">Organization ID</dt>
                <dd className="font-mono text-gray-700">{organization?.id ?? "-"}</dd>
              </div>
              <div className="py-2.5 flex justify-between">
                <dt className="text-gray-500">Slug</dt>
                <dd className="font-mono text-gray-700">{organization?.slug ?? "-"}</dd>
              </div>
              <div className="py-2.5 flex justify-between">
                <dt className="text-gray-500">Plan Tier</dt>
                <dd className="capitalize font-semibold text-gray-900">
                  {organization?.plan_tier ?? "enterprise"}
                </dd>
              </div>
              <div className="py-2.5 flex justify-between">
                <dt className="text-gray-500">Status</dt>
                <dd>
                  <span className="rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
                    Active
                  </span>
                </dd>
              </div>
              <div className="py-2.5 flex justify-between">
                <dt className="text-gray-500">Account Created</dt>
                <dd className="text-gray-700">
                  {organization?.created_at
                    ? new Date(organization.created_at).toLocaleDateString()
                    : "-"}
                </dd>
              </div>
            </dl>
          </div>
        </div>
      )}

      {/* ------------------------------------------------------------------- */}
      {/* TAB 4: SYSTEM DIAGNOSTICS & HEALTH                                  */}
      {/* ------------------------------------------------------------------- */}
      {currentTab === "diagnostics" && (
        <div className="space-y-5">
          <div className="flex items-center justify-between rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <div className="flex items-center gap-3">
              <Server className="h-5 w-5 text-gray-700" />
              <div>
                <h2 className="text-[13px] font-semibold text-gray-900">Backend System Probes</h2>
                <p className="text-[12px] text-gray-500">
                  Live connectivity checks for PostgreSQL, Redis, and FastAPI API Server.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={runDiagnostics}
              disabled={diagLoading}
              className="flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${diagLoading ? "animate-spin" : ""}`} />
              Re-check Health
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs">
              <p className="text-[11.5px] text-gray-500">FastAPI API Liveness</p>
              <div className="mt-2 flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span className="text-[14px] font-semibold text-gray-900 capitalize">
                  {diagData?.live?.status ?? (diagLoading ? "Checking..." : "Unknown")}
                </span>
              </div>
              <p className="mt-1 text-[11px] font-mono text-gray-400">
                Environment: {diagData?.live?.environment ?? "development"}
              </p>
            </div>

            <div className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs">
              <p className="text-[11.5px] text-gray-500">PostgreSQL (pgvector)</p>
              <div className="mt-2 flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span className="text-[14px] font-semibold text-gray-900 capitalize">
                  {diagData?.ready?.database ?? (diagLoading ? "Checking..." : "Unknown")}
                </span>
              </div>
              <p className="mt-1 text-[11px] font-mono text-gray-400">Port 5433 &middot; 27 active tables</p>
            </div>

            <div className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs">
              <p className="text-[11.5px] text-gray-500">Redis Cache & Queue</p>
              <div className="mt-2 flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                <span className="text-[14px] font-semibold text-gray-900 capitalize">
                  {diagData?.ready?.redis ?? (diagLoading ? "Checking..." : "Unknown")}
                </span>
              </div>
              <p className="mt-1 text-[11px] font-mono text-gray-400">Port 6379 &middot; Redis 7 Alpine</p>
            </div>
          </div>

          <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
            <h3 className="text-[13px] font-semibold text-gray-900 mb-2">
              Live API Endpoints & Configuration
            </h3>
            <p className="text-[12px] text-gray-500 mb-4">
              All credentials configured in the UI are isolated per organization and encrypted at
              rest using Fernet AES-256.
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[12px]">
                <thead>
                  <tr className="border-b border-[#e5e7eb] text-gray-500">
                    <th className="py-2 font-medium">Service</th>
                    <th className="py-2 font-medium">Target URL</th>
                    <th className="py-2 font-medium">Documentation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 text-gray-700">
                  <tr>
                    <td className="py-2.5 font-medium">Backend REST API</td>
                    <td className="py-2.5 font-mono text-gray-800">{API_BASE}</td>
                    <td className="py-2.5">
                      <a
                        href="http://localhost:9000/docs"
                        target="_blank"
                        rel="noreferrer"
                        className="text-gray-900 underline hover:text-gray-700"
                      >
                        Swagger UI &rarr;
                      </a>
                    </td>
                  </tr>
                  <tr>
                    <td className="py-2.5 font-medium">Prometheus Metrics</td>
                    <td className="py-2.5 font-mono text-gray-800">{API_BASE}/metrics</td>
                    <td className="py-2.5 text-gray-400">Prometheus 0.0.4 exporter</td>
                  </tr>
                  <tr>
                    <td className="py-2.5 font-medium">Liveness Probe</td>
                    <td className="py-2.5 font-mono text-gray-800">{API_BASE}/health/live</td>
                    <td className="py-2.5 text-gray-400">Kubernetes liveness HTTP check</td>
                  </tr>
                  <tr>
                    <td className="py-2.5 font-medium">Readiness Probe</td>
                    <td className="py-2.5 font-mono text-gray-800">{API_BASE}/health/ready</td>
                    <td className="py-2.5 text-gray-400">Database and cache readiness check</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}

export default function SettingsPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-white text-[13px] text-gray-500">
          Loading settings...
        </div>
      }
    >
      <SettingsContent />
    </Suspense>
  );
}
