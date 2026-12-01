"use client";

import React, { useCallback, useEffect, useState } from "react";
import { BookOpen, CheckCircle2, Plug, RefreshCw, Save, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type {
  AgentKnowledgeLink,
  AgentToolPermission,
  ApprovalPolicy,
  FaqCacheEntry,
  KnowledgeSource,
  McpDiscoveredTool,
  McpDiscoveryResponse,
  PaginatedResponse,
  ProviderConfig,
} from "@/lib/types";

interface DraftKbLink {
  knowledge_source_id: string;
  name: string;
  enabled: boolean;
  top_k: number;
  min_score: number;
}

interface DraftToolRule {
  provider_config_id: string | null;
  tool_name: string;
  approval_policy: ApprovalPolicy;
  timeout_ms: number;
  is_enabled: boolean;
}

export function AgentCapabilitiesPanel({
  agentId,
  initialProviders,
}: {
  agentId: string;
  initialProviders?: ProviderConfig[];
}) {
  const [kbDrafts, setKbDrafts] = useState<DraftKbLink[]>([]);
  const [mcpProviders, setMcpProviders] = useState<ProviderConfig[]>([]);
  const [selectedProviderId, setSelectedProviderId] = useState<string>("");
  const [discoveredTools, setDiscoveredTools] = useState<McpDiscoveredTool[]>([]);
  const [toolRules, setToolRules] = useState<DraftToolRule[]>([]);
  const [faqCache, setFaqCache] = useState<FaqCacheEntry[]>([]);
  const [manualToolName, setManualToolName] = useState("");

  const [loading, setLoading] = useState(true);
  const [discovering, setDiscovering] = useState(false);
  const [savingKb, setSavingKb] = useState(false);
  const [clearingFaq, setClearingFaq] = useState(false);
  const [savingTools, setSavingTools] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadCapabilities = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sourcesRes, linksRes, providersList, permsRes, faqList] = await Promise.all([
        apiFetch<PaginatedResponse<KnowledgeSource>>("/knowledge-bases?page_size=100"),
        apiFetch<AgentKnowledgeLink[]>(`/agents/${agentId}/knowledge-bases`),
        initialProviders !== undefined
          ? Promise.resolve(initialProviders)
          : apiFetch<PaginatedResponse<ProviderConfig>>("/providers?page_size=100").then(
              (res) => res.items,
            ),
        apiFetch<AgentToolPermission[]>(`/agents/${agentId}/tools`),
        apiFetch<FaqCacheEntry[]>(`/agents/${agentId}/faq-cache`),
      ]);
      setFaqCache(faqList);

      const linkMap = new Map(linksRes.map((l) => [l.knowledge_source_id, l]));
      setKbDrafts(
        sourcesRes.items.map((src) => {
          const existing = linkMap.get(src.id);
          return {
            knowledge_source_id: src.id,
            name: src.name,
            enabled: Boolean(existing),
            top_k: existing?.top_k ?? 4,
            min_score: existing?.min_score ?? 0.15,
          };
        }),
      );

      const externalProviders = providersList.filter(
        (p) =>
          (p.category === "mcp" || p.category === "crm" || p.category === "composio") &&
          p.is_active,
      );
      setMcpProviders(externalProviders);
      if (externalProviders.length > 0) {
        setSelectedProviderId((prev) => prev || externalProviders[0].id);
      }

      setToolRules(
        permsRes.map((p) => ({
          provider_config_id: p.provider_config_id,
          tool_name: p.tool_name,
          approval_policy: p.approval_policy,
          timeout_ms: p.timeout_ms,
          is_enabled: p.is_enabled,
        })),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load RAG and MCP settings");
    } finally {
      setLoading(false);
    }
  }, [agentId, initialProviders]);

  useEffect(() => {
    void loadCapabilities();
  }, [loadCapabilities]);

  async function handleSaveKnowledgeLinks() {
    setSavingKb(true);
    setError(null);
    setNotice(null);
    try {
      const links = kbDrafts
        .filter((item) => item.enabled)
        .map((item) => ({
          knowledge_source_id: item.knowledge_source_id,
          top_k: item.top_k,
          min_score: item.min_score,
        }));
      await apiFetch(`/agents/${agentId}/knowledge-bases`, {
        method: "PUT",
        body: JSON.stringify({ links }),
      });
      setNotice("Saved knowledge base bindings.");
      await loadCapabilities();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save knowledge base links");
    } finally {
      setSavingKb(false);
    }
  }

  async function handleDiscoverTools() {
    if (!selectedProviderId) return;
    setDiscovering(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<McpDiscoveryResponse>(
        `/integrations/mcp/${selectedProviderId}/tools`,
      );
      setDiscoveredTools(res.tools);
      setNotice(`Discovered ${res.tools.length} tool(s) from ${res.provider_name} (${res.transport}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to query MCP server tools");
    } finally {
      setDiscovering(false);
    }
  }

  function addToolRule(providerId: string | null, toolName: string) {
    const trimmed = toolName.trim();
    if (!trimmed) return;
    if (toolRules.some((t) => t.provider_config_id === providerId && t.tool_name === trimmed)) {
      return;
    }
    setToolRules((prev) => [
      ...prev,
      {
        provider_config_id: providerId,
        tool_name: trimmed,
        approval_policy: "confirm_verbal",
        timeout_ms: 5000,
        is_enabled: true,
      },
    ]);
  }

  async function handleSaveToolRules() {
    setSavingTools(true);
    setError(null);
    setNotice(null);
    try {
      await apiFetch(`/agents/${agentId}/tools`, {
        method: "PUT",
        body: JSON.stringify({ tools: toolRules }),
      });
      setNotice("Saved scoped MCP tool permissions.");
      await loadCapabilities();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save tool permissions");
    } finally {
      setSavingTools(false);
    }
  }

  async function handleClearFaqCache() {
    setClearingFaq(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{ message: string }>(`/agents/${agentId}/faq-cache`, {
        method: "DELETE",
      });
      setFaqCache([]);
      setNotice(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to clear FAQ cache");
    } finally {
      setClearingFaq(false);
    }
  }

  return (
    <div className="mt-5 space-y-5">
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[12.5px] text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
        <div className="flex items-center justify-between border-b border-[#e5e7eb] px-5 py-3">
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-gray-700" />
            <div>
              <h2 className="text-[13px] font-semibold text-gray-900">
                Attached Knowledge Bases (RAG)
              </h2>
              <p className="text-[11.5px] text-gray-500">
                Ground agent answers using uploaded company PDFs, pricing sheets, and FAQs
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={savingKb || loading}
            onClick={handleSaveKnowledgeLinks}
            className="inline-flex items-center gap-1.5 rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 disabled:opacity-50 cursor-pointer transition"
          >
            <Save className="h-3.5 w-3.5" />
            {savingKb ? "Saving..." : "Save Knowledge Links"}
          </button>
        </div>

        <div className="p-5">
          {loading ? (
            <p className="text-[12px] text-gray-500">Loading knowledge bases...</p>
          ) : kbDrafts.length === 0 ? (
            <p className="text-[12px] text-gray-500">
              No knowledge bases created yet. Open the Knowledge Base tab in the left navigation to create one.
            </p>
          ) : (
            <div className="space-y-2.5">
              {kbDrafts.map((item, idx) => (
                <div
                  key={item.knowledge_source_id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#e5e7eb] px-4 py-2.5"
                >
                  <label className="flex items-center gap-2.5 text-[13px] font-medium text-gray-900">
                    <input
                      type="checkbox"
                      checked={item.enabled}
                      onChange={(e) =>
                        setKbDrafts((prev) =>
                          prev.map((row, i) =>
                            i === idx ? { ...row, enabled: e.target.checked } : row,
                          ),
                        )
                      }
                      className="rounded border-gray-300 text-gray-900"
                    />
                    {item.name}
                  </label>

                  <div className="flex items-center gap-3 text-[12px] text-gray-600">
                    <label className="flex items-center gap-1.5">
                      Top K
                      <input
                        type="number"
                        min={1}
                        max={20}
                        value={item.top_k}
                        onChange={(e) =>
                          setKbDrafts((prev) =>
                            prev.map((row, i) =>
                              i === idx ? { ...row, top_k: Number(e.target.value) || 4 } : row,
                            ),
                          )
                        }
                        className="w-16 rounded-md border border-gray-200 px-2 py-1 text-[12px] focus:border-gray-400 focus:outline-none"
                      />
                    </label>
                    <label className="flex items-center gap-1.5">
                      Min Score
                      <input
                        type="number"
                        step="0.05"
                        min={0}
                        max={1}
                        value={item.min_score}
                        onChange={(e) =>
                          setKbDrafts((prev) =>
                            prev.map((row, i) =>
                              i === idx
                                ? { ...row, min_score: Number(e.target.value) }
                                : row,
                            ),
                          )
                        }
                        className="w-20 rounded-md border border-gray-200 px-2 py-1 text-[12px] focus:border-gray-400 focus:outline-none"
                      />
                    </label>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Semantic FAQ Cache Inspector */}
      <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
        <div className="flex items-center justify-between border-b border-[#e5e7eb] px-5 py-3">
          <div>
            <h2 className="text-[13px] font-semibold text-gray-900">
              Semantic FAQ Response Cache ({faqCache.length})
            </h2>
            <p className="text-[11.5px] text-gray-500">
              Verified KB answers cached per active agent version for low-latency repeat FAQs
            </p>
          </div>
          {faqCache.length > 0 && (
            <button
              type="button"
              disabled={clearingFaq}
              onClick={() => void handleClearFaqCache()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 cursor-pointer transition"
            >
              <Trash2 className="h-3.5 w-3.5 text-rose-600" />
              {clearingFaq ? "Clearing..." : "Clear Cache"}
            </button>
          )}
        </div>
        <div className="p-5">
          {faqCache.length === 0 ? (
            <p className="text-[12px] text-gray-500">
              No cached FAQ responses yet. Entries populate automatically from verified KB-grounded turns.
            </p>
          ) : (
            <div className="space-y-2">
              {faqCache.slice(0, 10).map((entry) => (
                <div
                  key={entry.id}
                  className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] px-3.5 py-2.5 text-[12px]"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-gray-900">{entry.canonical_question}</span>
                    <span className="shrink-0 font-mono text-[11px] text-gray-500">
                      {entry.hit_count} hits
                    </span>
                  </div>
                  <p className="mt-1 text-gray-600">{entry.answer_text}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
        <div className="flex items-center justify-between border-b border-[#e5e7eb] px-5 py-3">
          <div className="flex items-center gap-2">
            <Plug className="h-4 w-4 text-gray-700" />
            <div>
              <h2 className="text-[13px] font-semibold text-gray-900">
                Scoped MCP Tools & Approval Policies
              </h2>
              <p className="text-[11.5px] text-gray-500">
                Connect Gmail, Google Sheets, Google Calendar, or custom MCP servers with policy gates
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={savingTools || loading}
            onClick={handleSaveToolRules}
            className="inline-flex items-center gap-1.5 rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 disabled:opacity-50 cursor-pointer transition"
          >
            <Save className="h-3.5 w-3.5" />
            {savingTools ? "Saving..." : "Save Tool Permissions"}
          </button>
        </div>

        <div className="space-y-4 p-5">
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedProviderId}
              onChange={(e) => {
                setSelectedProviderId(e.target.value);
                setDiscoveredTools([]);
              }}
              className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12px] text-gray-800 focus:border-gray-400 focus:outline-none"
            >
              {mcpProviders.length === 0 ? (
                <option value="">No MCP / Workspace provider configured</option>
              ) : (
                mcpProviders.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} [{p.category.toUpperCase()}] ({p.provider_key})
                  </option>
                ))
              )}
            </select>

            <button
              type="button"
              disabled={!selectedProviderId || discovering}
              onClick={handleDiscoverTools}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs disabled:opacity-50 cursor-pointer transition"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${discovering ? "animate-spin" : ""}`} />
              {discovering ? "Connecting..." : "Discover Live Tools"}
            </button>

            <div className="ml-auto flex items-center gap-2">
              <input
                type="text"
                value={manualToolName}
                onChange={(e) => setManualToolName(e.target.value)}
                placeholder="Tool name (e.g. append_sheet_row)"
                className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
              />
              <button
                type="button"
                disabled={!selectedProviderId || !manualToolName.trim()}
                onClick={() => {
                  addToolRule(selectedProviderId || null, manualToolName);
                  setManualToolName("");
                }}
                className="rounded-lg border border-[#e5e7eb] bg-gray-100 px-2.5 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-200 disabled:opacity-50 cursor-pointer transition"
              >
                Add Rule
              </button>
            </div>
          </div>

          {discoveredTools.length > 0 && (
            <div className="rounded-lg border border-[#e5e7eb] bg-gray-50/70 p-3">
              <p className="mb-2 text-[11.5px] font-semibold text-gray-700">
                Discovered MCP Server Tools (click to grant to agent):
              </p>
              <div className="flex flex-wrap gap-1.5">
                {discoveredTools.map((tool) => (
                  <button
                    key={tool.name}
                    type="button"
                    onClick={() => addToolRule(selectedProviderId, tool.name)}
                    title={tool.description ?? ""}
                    className="rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-800 hover:bg-gray-100 cursor-pointer transition"
                  >
                    + {tool.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          {toolRules.length === 0 ? (
            <p className="text-[12px] text-gray-500">
              No external MCP or Workspace tools assigned to this agent yet. Select a provider above and click Discover Live Tools.
            </p>
          ) : (
            <div className="space-y-2">
              {toolRules.map((rule, idx) => (
                <div
                  key={`${rule.provider_config_id ?? "none"}_${rule.tool_name}`}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#e5e7eb] px-4 py-2 text-[12px]"
                >
                  <div className="flex items-center gap-2.5">
                    <input
                      type="checkbox"
                      checked={rule.is_enabled}
                      onChange={(e) =>
                        setToolRules((prev) =>
                          prev.map((row, i) =>
                            i === idx ? { ...row, is_enabled: e.target.checked } : row,
                          ),
                        )
                      }
                      className="rounded border-gray-300 text-gray-900"
                    />
                    <span className="font-mono font-semibold text-gray-900">
                      {rule.tool_name}
                    </span>
                  </div>

                  <div className="flex items-center gap-2.5">
                    <select
                      value={rule.approval_policy}
                      onChange={(e) =>
                        setToolRules((prev) =>
                          prev.map((row, i) =>
                            i === idx
                              ? {
                                  ...row,
                                  approval_policy: e.target.value as ApprovalPolicy,
                                }
                              : row,
                          ),
                        )
                      }
                      className="rounded-md border border-gray-200 bg-white px-2 py-1 text-[12px] focus:border-gray-400 focus:outline-none"
                    >
                      <option value="auto">Auto Execute</option>
                      <option value="confirm_verbal">Confirm Verbally First</option>
                      <option value="require_human">Require Human Approval</option>
                      <option value="disabled">Disabled</option>
                    </select>

                    <label className="flex items-center gap-1 text-gray-600">
                      Timeout(ms)
                      <input
                        type="number"
                        min={500}
                        max={60000}
                        step={500}
                        value={rule.timeout_ms}
                        onChange={(e) =>
                          setToolRules((prev) =>
                            prev.map((row, i) =>
                              i === idx
                                ? { ...row, timeout_ms: Number(e.target.value) || 5000 }
                                : row,
                            ),
                          )
                        }
                        className="w-20 rounded-md border border-gray-200 px-2 py-1 text-[12px] focus:border-gray-400 focus:outline-none"
                      />
                    </label>

                    <button
                      type="button"
                      onClick={() =>
                        setToolRules((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="rounded-md border border-rose-200 p-1 text-rose-600 hover:bg-rose-50 cursor-pointer transition"
                      title="Remove permission"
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
    </div>
  );
}
