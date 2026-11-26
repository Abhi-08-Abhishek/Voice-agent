"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Brain,
  Clock,
  DollarSign,
  FileText,
  History,
  Layers,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import { apiFetch } from "@/lib/api";

interface MemoryProfileItem {
  id: string;
  key: string;
  value: string;
  category: string;
  confidence: number;
}

interface MemorySemanticItem {
  id: string;
  content: string;
  category: string;
  confidence: number;
  score?: number;
  created_at?: string;
}

interface MemoryEpisodeItem {
  id: string;
  call_session_id: string;
  episode_date: string;
  call_duration_seconds: number;
  summary: string;
  customer_sentiment: string;
  commitments_made?: string;
  objections_logged: string[];
  next_action?: string;
}

interface MemoryDealItem {
  id: string;
  deal_name: string;
  stage: string;
  goals: string[];
  blockers: string[];
  competitors_mentioned: string[];
}

interface CallerMemoryOverview {
  lead_id?: string;
  phone_e164?: string;
  profiles: MemoryProfileItem[];
  deal?: MemoryDealItem;
  recent_episodes: MemoryEpisodeItem[];
  semantic_count: number;
  compiled_prompt_context: string;
}

interface LeadMemoryCardProps {
  leadId?: string;
  phoneE164?: string;
  leadName?: string;
  onClose?: () => void;
}

export function LeadMemoryCard({
  leadId,
  phoneE164,
  leadName,
  onClose,
}: LeadMemoryCardProps) {
  const [activeTab, setActiveTab] = useState<
    "overview" | "profile" | "semantic" | "episodes" | "deal" | "prompt"
  >("overview");
  const [overview, setOverview] = useState<CallerMemoryOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [newKey, setNewKey] = useState("");
  const [newValue, setNewValue] = useState("");
  const [newCategory, setNewCategory] = useState("preference");
  const [addingProfile, setAddingProfile] = useState(false);

  const [semanticSearchQuery, setSemanticSearchQuery] = useState("");
  const [semanticHits, setSemanticHits] = useState<MemorySemanticItem[]>([]);
  const [searchingSemantic, setSearchingSemantic] = useState(false);
  const [newSemanticContent, setNewSemanticContent] = useState("");
  const [addingSemantic, setAddingSemantic] = useState(false);

  const [dealStage, setDealStage] = useState("discovery");
  const [newGoal, setNewGoal] = useState("");
  const [newBlocker, setNewBlocker] = useState("");
  const [savingDeal, setSavingDeal] = useState(false);

  const [consolidating, setConsolidating] = useState(false);

  const loadOverview = useCallback(async () => {
    if (!leadId && !phoneE164) return;
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (leadId) params.set("lead_id", leadId);
      if (phoneE164) params.set("phone_e164", phoneE164);
      const res = await apiFetch<CallerMemoryOverview>(
        `/memory/overview?${params.toString()}`
      );
      setOverview(res);
      if (res.deal) {
        setDealStage(res.deal.stage);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load memory snapshot");
    } finally {
      setLoading(false);
    }
  }, [leadId, phoneE164]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  async function handleAddProfile(e: React.FormEvent) {
    e.preventDefault();
    if (!newKey.trim() || !newValue.trim()) return;
    setAddingProfile(true);
    setError(null);
    try {
      await apiFetch("/memory/profile", {
        method: "POST",
        body: JSON.stringify({
          key: newKey.trim(),
          value: newValue.trim(),
          category: newCategory,
          confidence: 1.0,
          lead_id: leadId,
          phone_e164: phoneE164,
        }),
      });
      setNewKey("");
      setNewValue("");
      setNotice("Profile fact saved.");
      void loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile fact");
    } finally {
      setAddingProfile(false);
    }
  }

  async function handleDeleteProfile(id: string) {
    try {
      await apiFetch(`/memory/profile/${id}`, { method: "DELETE" });
      setNotice("Profile fact deleted.");
      void loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete fact");
    }
  }

  async function handleSearchSemantic(e: React.FormEvent) {
    e.preventDefault();
    if (!semanticSearchQuery.trim()) return;
    setSearchingSemantic(true);
    setError(null);
    try {
      const res = await apiFetch<MemorySemanticItem[]>("/memory/semantic/search", {
        method: "POST",
        body: JSON.stringify({
          query: semanticSearchQuery.trim(),
          lead_id: leadId,
          phone_e164: phoneE164,
          limit: 6,
        }),
      });
      setSemanticHits(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Semantic search failed");
    } finally {
      setSearchingSemantic(false);
    }
  }

  async function handleAddSemantic(e: React.FormEvent) {
    e.preventDefault();
    if (!newSemanticContent.trim()) return;
    setAddingSemantic(true);
    setError(null);
    try {
      await apiFetch("/memory/semantic", {
        method: "POST",
        body: JSON.stringify({
          content: newSemanticContent.trim(),
          category: "fact",
          confidence: 1.0,
          lead_id: leadId,
          phone_e164: phoneE164,
        }),
      });
      setNewSemanticContent("");
      setNotice("Semantic knowledge recorded.");
      void loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to record semantic knowledge");
    } finally {
      setAddingSemantic(false);
    }
  }

  async function handleUpdateDeal(e: React.FormEvent) {
    e.preventDefault();
    if (!leadId) return;
    setSavingDeal(true);
    setError(null);
    try {
      const currentGoals = overview?.deal?.goals || [];
      const updatedGoals = newGoal.trim() ? [...currentGoals, newGoal.trim()] : currentGoals;
      const currentBlockers = overview?.deal?.blockers || [];
      const updatedBlockers = newBlocker.trim() ? [...currentBlockers, newBlocker.trim()] : currentBlockers;

      await apiFetch(`/memory/deal/${leadId}`, {
        method: "PUT",
        body: JSON.stringify({
          stage: dealStage,
          goals: updatedGoals,
          blockers: updatedBlockers,
        }),
      });
      setNewGoal("");
      setNewBlocker("");
      setNotice("Opportunity posture updated.");
      void loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update deal");
    } finally {
      setSavingDeal(false);
    }
  }

  async function handleConsolidate() {
    setConsolidating(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{
        success: boolean;
        episodes_analyzed: number;
        new_facts_extracted: number;
        extracted_facts: string[];
      }>("/memory/consolidate", {
        method: "POST",
        body: JSON.stringify({
          lead_id: leadId,
          phone_e164: phoneE164,
        }),
      });
      setNotice(
        `Dreaming completed: Analyzed ${res.episodes_analyzed} call(s), extracted ${res.new_facts_extracted} new durable knowledge fact(s).`
      );
      void loadOverview();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Dreaming consolidation failed");
    } finally {
      setConsolidating(false);
    }
  }

  return (
    <div className="relative rounded-xl border border-[#e5e7eb] bg-white shadow-xl overflow-hidden text-gray-800">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[#e5e7eb] bg-white px-5 py-3.5">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-black text-white shrink-0">
            <Brain className="h-4 w-4 text-white" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-[14px] font-semibold text-gray-900 truncate">
                {leadName ? `${leadName}'s Memory` : "Caller Memory Subsystem"}
              </h2>
              <span className="rounded bg-gray-100 border border-[#e5e7eb] px-2 py-0.5 text-[10px] font-mono font-medium text-gray-700">
                4-Tier Persistent
              </span>
            </div>
            <p className="text-[11px] text-gray-500 font-mono truncate">
              Phone: {phoneE164 || overview?.phone_e164 || "Unknown"} · Lead ID:{" "}
              {leadId ? `${leadId.slice(0, 8)}...` : "Unassigned"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            onClick={handleConsolidate}
            disabled={consolidating}
            className="flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition cursor-pointer disabled:opacity-50"
            title="Consolidate call transcripts into durable long-term facts"
          >
            <Sparkles className={`h-3.5 w-3.5 text-gray-600 ${consolidating ? "animate-spin" : ""}`} />
            {consolidating ? "Consolidating..." : "Run Memory Dreaming"}
          </button>
          <button
            type="button"
            onClick={() => void loadOverview()}
            className="rounded-lg border border-[#e5e7eb] bg-white p-1.5 text-gray-500 hover:text-gray-900 hover:bg-gray-50 transition cursor-pointer"
            title="Refresh"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-[#e5e7eb] bg-white p-1.5 text-gray-500 hover:text-gray-900 hover:bg-gray-50 transition cursor-pointer"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {notice && (
        <div className="border-b border-emerald-200 bg-emerald-50 px-5 py-2 text-[12px] font-medium text-emerald-800 flex items-center justify-between">
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} className="text-emerald-600 hover:text-emerald-900 cursor-pointer">
            ×
          </button>
        </div>
      )}
      {error && (
        <div className="border-b border-rose-200 bg-rose-50 px-5 py-2 text-[12px] font-medium text-rose-800 flex items-center justify-between">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="text-rose-600 hover:text-rose-900 cursor-pointer">
            ×
          </button>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex items-center space-x-1 overflow-x-auto border-b border-[#e5e7eb] bg-white px-4 py-1.5 text-[12px]">
        {[
          { key: "overview", label: "Overview", icon: Layers },
          { key: "profile", label: `Profile (${overview?.profiles.length || 0})`, icon: Tag },
          { key: "semantic", label: `Semantic (${overview?.semantic_count || 0})`, icon: Search },
          { key: "episodes", label: `Episodes (${overview?.recent_episodes.length || 0})`, icon: History },
          { key: "deal", label: "Deal Posture", icon: DollarSign },
          { key: "prompt", label: "Pre-Call Prompt", icon: FileText },
        ].map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => setActiveTab(tab.key as typeof activeTab)}
              className={`flex items-center gap-1.5 px-3 py-1 rounded-md whitespace-nowrap shrink-0 transition cursor-pointer ${
                isActive
                  ? "bg-[#e5e7eb] text-gray-900 font-medium shadow-2xs"
                  : "text-gray-600 hover:text-gray-900 hover:bg-gray-100"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Main Content */}
      <div className="p-5 max-h-[540px] overflow-y-auto text-[12.5px]">
        {loading ? (
          <div className="flex flex-col items-center justify-center py-12 text-gray-400 gap-2">
            <RefreshCw className="h-5 w-5 animate-spin text-gray-500" />
            <p className="text-[12px]">Compiling caller memory snapshot...</p>
          </div>
        ) : (
          <>
            {activeTab === "overview" && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
                  <div className="rounded-xl border border-[#e5e7eb] bg-white p-3.5">
                    <span className="text-[11px] font-medium text-gray-500">Tier 1 Profile Facts</span>
                    <p className="text-xl font-semibold text-gray-900 mt-1">{overview?.profiles.length || 0}</p>
                    <p className="text-[11px] text-gray-400 mt-0.5">Preferences & Constraints</p>
                  </div>
                  <div className="rounded-xl border border-[#e5e7eb] bg-white p-3.5">
                    <span className="text-[11px] font-medium text-gray-500">Tier 2 Semantic Facts</span>
                    <p className="text-xl font-semibold text-gray-900 mt-1">{overview?.semantic_count || 0}</p>
                    <p className="text-[11px] text-gray-400 mt-0.5">Vector Embedded Knowledge</p>
                  </div>
                  <div className="rounded-xl border border-[#e5e7eb] bg-white p-3.5">
                    <span className="text-[11px] font-medium text-gray-500">Tier 3 Call Episodes</span>
                    <p className="text-xl font-semibold text-gray-900 mt-1">{overview?.recent_episodes.length || 0}</p>
                    <p className="text-[11px] text-gray-400 mt-0.5">Logged Conversations</p>
                  </div>
                  <div className="rounded-xl border border-[#e5e7eb] bg-white p-3.5">
                    <span className="text-[11px] font-medium text-gray-500">Tier 4 Deal Stage</span>
                    <p className="text-sm font-semibold text-gray-900 mt-2 uppercase tracking-wide font-mono">
                      {overview?.deal?.stage || "DISCOVERY"}
                    </p>
                    <p className="text-[11px] text-gray-400 mt-0.5">
                      {overview?.deal?.goals.length || 0} Goals · {overview?.deal?.blockers.length || 0} Blockers
                    </p>
                  </div>
                </div>

                <div className="rounded-xl border border-[#e5e7eb] bg-gray-50/70 p-4">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-[11.5px] font-semibold text-gray-900">
                      Live Pre-Call Hydration Block (&lt; 300 Tokens)
                    </span>
                    <span className="text-[11px] font-mono text-gray-500">Injected into Voice LLM</span>
                  </div>
                  <pre className="text-[12px] font-mono whitespace-pre-wrap text-gray-700 bg-white p-3 rounded-lg border border-[#e5e7eb]">
                    {overview?.compiled_prompt_context || "No prior caller memory available. Fresh interaction."}
                  </pre>
                </div>
              </div>
            )}

            {activeTab === "profile" && (
              <div className="space-y-4">
                <form onSubmit={handleAddProfile} className="flex flex-wrap items-center gap-2 bg-gray-50/70 p-3 rounded-xl border border-[#e5e7eb]">
                  <input
                    type="text"
                    required
                    placeholder="Key (e.g. preferred_time)"
                    value={newKey}
                    onChange={(e) => setNewKey(e.target.value)}
                    className="flex-1 min-w-[140px] rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12px] text-gray-900 focus:border-gray-400 focus:outline-none"
                  />
                  <input
                    type="text"
                    required
                    placeholder="Value (e.g. Mornings before 11 AM)"
                    value={newValue}
                    onChange={(e) => setNewValue(e.target.value)}
                    className="flex-2 min-w-[200px] rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12px] text-gray-900 focus:border-gray-400 focus:outline-none"
                  />
                  <select
                    value={newCategory}
                    onChange={(e) => setNewCategory(e.target.value)}
                    className="rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 text-[12px] text-gray-700 focus:border-gray-400 focus:outline-none"
                  >
                    <option value="preference">Preference</option>
                    <option value="constraint">Constraint</option>
                    <option value="identity">Identity</option>
                    <option value="qualification">Qualification</option>
                  </select>
                  <button
                    type="submit"
                    disabled={addingProfile}
                    className="flex items-center gap-1 rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 transition cursor-pointer disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    {addingProfile ? "Saving..." : "Save"}
                  </button>
                </form>

                <div className="divide-y divide-gray-100 rounded-xl border border-[#e5e7eb] bg-white">
                  {overview?.profiles.length === 0 ? (
                    <p className="p-6 text-center text-[12px] text-gray-400 italic">No profile facts stored yet.</p>
                  ) : (
                    overview?.profiles.map((p) => (
                      <div key={p.id} className="flex items-center justify-between p-3 hover:bg-gray-50/60 transition">
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-medium text-[12px] text-gray-700">{p.key}:</span>
                            <span className="text-[12px] font-mono text-gray-900">{p.value}</span>
                          </div>
                          <div className="flex items-center gap-2 mt-1">
                            <span className="rounded bg-gray-100 px-2 py-0.5 text-[10px] font-mono text-gray-600">
                              {p.category}
                            </span>
                            <span className="text-[10.5px] text-gray-400">Confidence: {(p.confidence * 100).toFixed(0)}%</span>
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleDeleteProfile(p.id)}
                          className="rounded p-1 text-gray-400 hover:text-rose-600 hover:bg-rose-50 transition cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}

            {activeTab === "semantic" && (
              <div className="space-y-4">
                <form onSubmit={handleSearchSemantic} className="flex items-center gap-2">
                  <div className="relative flex-1">
                    <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-gray-400" />
                    <input
                      type="text"
                      placeholder="Search semantic memory vectors..."
                      value={semanticSearchQuery}
                      onChange={(e) => setSemanticSearchQuery(e.target.value)}
                      className="w-full rounded-lg border border-gray-200 pl-9 pr-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={searchingSemantic || !semanticSearchQuery.trim()}
                    className="rounded-lg bg-black px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 disabled:opacity-50 cursor-pointer"
                  >
                    {searchingSemantic ? "Searching..." : "Search"}
                  </button>
                </form>

                {semanticHits.length > 0 && (
                  <div className="rounded-xl border border-[#e5e7eb] bg-gray-50/70 p-3 space-y-1.5">
                    <span className="text-[11px] font-medium text-gray-500">Semantic Hits</span>
                    {semanticHits.map((hit) => (
                      <div key={hit.id} className="flex items-center justify-between bg-white p-2.5 rounded-lg border border-[#e5e7eb] text-[12px]">
                        <span className="text-gray-800">{hit.content}</span>
                        <span className="rounded bg-gray-100 text-gray-700 font-mono text-[10px] px-2 py-0.5 shrink-0 ml-2">
                          score: {hit.score ?? "1.0"}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                <form onSubmit={handleAddSemantic} className="flex gap-2">
                  <input
                    type="text"
                    required
                    placeholder="Record durable knowledge statement..."
                    value={newSemanticContent}
                    onChange={(e) => setNewSemanticContent(e.target.value)}
                    className="flex-1 rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={addingSemantic}
                    className="rounded-lg bg-black px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 disabled:opacity-50 cursor-pointer"
                  >
                    {addingSemantic ? "Saving..." : "Save"}
                  </button>
                </form>
              </div>
            )}

            {activeTab === "episodes" && (
              <div className="space-y-3">
                {overview?.recent_episodes.length === 0 ? (
                  <p className="p-8 text-center text-[12px] text-gray-400 italic">No previous call episodes recorded.</p>
                ) : (
                  overview?.recent_episodes.map((ep) => (
                    <div key={ep.id} className="rounded-xl border border-[#e5e7eb] p-3.5 bg-white space-y-2">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-[12px] text-gray-900">{ep.episode_date}</span>
                          <span className="flex items-center gap-1 text-[11px] text-gray-500">
                            <Clock className="h-3 w-3" /> {ep.call_duration_seconds}s
                          </span>
                          <span
                            className={`rounded px-2 py-0.5 text-[10px] font-mono font-medium ${
                              ep.customer_sentiment === "positive"
                                ? "bg-emerald-100 text-emerald-800"
                                : ep.customer_sentiment === "negative"
                                ? "bg-rose-100 text-rose-800"
                                : "bg-gray-100 text-gray-700"
                            }`}
                          >
                            {ep.customer_sentiment.toUpperCase()}
                          </span>
                        </div>
                        <span className="text-[10px] text-gray-400 font-mono">
                          Session: {ep.call_session_id.slice(0, 8)}
                        </span>
                      </div>
                      <p className="text-[12px] text-gray-700 bg-gray-50 p-2.5 rounded-lg border border-gray-100">
                        {ep.summary}
                      </p>
                      {ep.commitments_made && (
                        <p className="text-[12px] text-gray-800">
                          <span className="font-semibold">Commitment:</span> {ep.commitments_made}
                        </p>
                      )}
                      {ep.objections_logged.length > 0 && (
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="text-[11px] font-medium text-gray-500">Objections:</span>
                          {ep.objections_logged.map((obj, i) => (
                            <span key={i} className="rounded bg-rose-50 text-rose-700 border border-rose-200 px-1.5 py-0.5 text-[10px]">
                              {obj}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {activeTab === "deal" && (
              <div className="space-y-4">
                <form onSubmit={handleUpdateDeal} className="space-y-3">
                  <div>
                    <label className="block text-[11.5px] font-medium text-gray-700 mb-1">Pipeline Stage</label>
                    <select
                      value={dealStage}
                      onChange={(e) => setDealStage(e.target.value)}
                      className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 focus:border-gray-400 focus:outline-none"
                    >
                      <option value="discovery">Discovery</option>
                      <option value="qualified">Qualified</option>
                      <option value="demo_scheduled">Demo Scheduled</option>
                      <option value="negotiation">Negotiation</option>
                      <option value="closed_won">Closed Won</option>
                      <option value="lost">Lost</option>
                    </select>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-[11.5px] font-medium text-gray-700 mb-1">Add Lead Goal</label>
                      <input
                        type="text"
                        placeholder="e.g. Cut response time to under 15 seconds"
                        value={newGoal}
                        onChange={(e) => setNewGoal(e.target.value)}
                        className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="block text-[11.5px] font-medium text-gray-700 mb-1">Add Blocker</label>
                      <input
                        type="text"
                        placeholder="e.g. Requires approval from CTO"
                        value={newBlocker}
                        onChange={(e) => setNewBlocker(e.target.value)}
                        className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none"
                      />
                    </div>
                  </div>

                  <button
                    type="submit"
                    disabled={savingDeal}
                    className="rounded-lg bg-black px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 disabled:opacity-50 cursor-pointer"
                  >
                    {savingDeal ? "Saving..." : "Update Opportunity"}
                  </button>
                </form>

                {overview?.deal && (
                  <div className="rounded-xl border border-[#e5e7eb] bg-gray-50/70 p-4 space-y-2.5">
                    <span className="text-[12px] font-semibold text-gray-900">Current Goals & Blockers</span>
                    <div>
                      <span className="text-[11px] font-medium text-gray-600">Identified Goals:</span>
                      <ul className="list-disc list-inside text-[12px] text-gray-700 mt-1 space-y-0.5">
                        {overview.deal.goals.length === 0 ? (
                          <li className="text-gray-400 italic">None logged</li>
                        ) : (
                          overview.deal.goals.map((g, i) => <li key={i}>{g}</li>)
                        )}
                      </ul>
                    </div>
                    <div>
                      <span className="text-[11px] font-medium text-gray-600">Active Blockers:</span>
                      <ul className="list-disc list-inside text-[12px] text-rose-700 mt-1 space-y-0.5">
                        {overview.deal.blockers.length === 0 ? (
                          <li className="text-gray-400 italic">None logged</li>
                        ) : (
                          overview.deal.blockers.map((b, i) => <li key={i}>{b}</li>)
                        )}
                      </ul>
                    </div>
                  </div>
                )}
              </div>
            )}

            {activeTab === "prompt" && (
              <div className="space-y-3">
                <p className="text-[12px] text-gray-500">
                  Compiled at runtime (&lt; 20ms) and injected into the LLM system prompt when a phone call or sandbox session starts:
                </p>
                <div className="rounded-xl bg-gray-50 p-4 text-gray-800 font-mono text-[12px] whitespace-pre-wrap border border-[#e5e7eb]">
                  {overview?.compiled_prompt_context || "No caller context compiled."}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
