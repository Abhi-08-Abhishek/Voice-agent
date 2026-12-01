"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Megaphone,
  Pause,
  Play,
  Plus,
  RefreshCw,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type {
  Agent,
  Campaign,
  CampaignDetail,
  Lead,
  PaginatedResponse,
  TelephonyTrunk,
} from "@/lib/types";

const STATUS_BADGE: Record<string, string> = {
  draft: "border-slate-200 bg-slate-100 text-slate-700",
  scheduled: "border-indigo-200 bg-indigo-50 text-indigo-700",
  running: "border-emerald-200 bg-emerald-50 text-emerald-700",
  paused: "border-amber-200 bg-amber-50 text-amber-700",
  completed: "border-blue-200 bg-blue-50 text-blue-700",
  archived: "border-red-200 bg-red-50 text-red-700",
};

export default function CampaignsPage() {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [trunks, setTrunks] = useState<TelephonyTrunk[]>([]);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create form state
  const [showCreator, setShowCreator] = useState(false);
  const [name, setName] = useState("");
  const [objective, setObjective] = useState("");
  const [agentId, setAgentId] = useState("");
  const [trunkId, setTrunkId] = useState("");
  const [campaignType, setCampaignType] = useState<
    "promotional_140" | "transactional_160" | "internal_test"
  >("promotional_140");
  const [dltTemplateId, setDltTemplateId] = useState("");
  const [targetLanguage, setTargetLanguage] = useState("hinglish");
  const [windowStart, setWindowStart] = useState("09:00");
  const [windowEnd, setWindowEnd] = useState("21:00");
  const [maxAttempts, setMaxAttempts] = useState(3);
  const [retryIntervalMinutes, setRetryIntervalMinutes] = useState(60);
  const [concurrentCallLimit, setConcurrentCallLimit] = useState(5);
  const [instructions, setInstructions] = useState("");
  const [selectedLeadIds, setSelectedLeadIds] = useState<string[]>([]);
  const [creating, setCreating] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [campRes, agentsRes, trunksRes, leadsRes] = await Promise.all([
        apiFetch<PaginatedResponse<Campaign>>("/campaigns?page_size=50"),
        apiFetch<PaginatedResponse<Agent>>("/agents?page_size=100"),
        apiFetch<PaginatedResponse<TelephonyTrunk>>("/telephony/trunks?page_size=50"),
        apiFetch<PaginatedResponse<Lead>>("/leads?page_size=100"),
      ]);
      setCampaigns(campRes.items);
      setAgents(agentsRes.items);
      setTrunks(trunksRes.items);
      setLeads(leadsRes.items);
      if (agentsRes.items.length > 0 && !agentId) {
        setAgentId(agentsRes.items[0].id);
      }
      const outTrunk = trunksRes.items.find((t) => t.direction !== "inbound");
      if (outTrunk && !trunkId) {
        setTrunkId(outTrunk.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load campaigns");
    } finally {
      setLoading(false);
    }
  }, [agentId, trunkId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  function toggleLead(id: string) {
    setSelectedLeadIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  async function handleCreateCampaign(e: React.FormEvent) {
    e.preventDefault();
    if (!agentId) {
      setError("Select a published AI voice agent first.");
      return;
    }
    setCreating(true);
    setError(null);
    setNotice(null);
    try {
      const created = await apiFetch<CampaignDetail>("/campaigns", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          objective: objective.trim(),
          agent_id: agentId,
          telephony_trunk_id: trunkId || null,
          campaign_type: campaignType,
          dlt_template_id: dltTemplateId.trim() || null,
          target_language: targetLanguage,
          calling_hours_json: { start: windowStart, end: windowEnd },
          max_attempts: maxAttempts,
          retry_interval_minutes: retryIntervalMinutes,
          concurrent_call_limit: concurrentCallLimit,
          campaign_instructions: instructions.trim() || null,
          lead_ids: selectedLeadIds,
        }),
      });
      setNotice(`Campaign "${created.name}" created with ${created.stats.total_leads} enrolled leads.`);
      setName("");
      setObjective("");
      setInstructions("");
      setSelectedLeadIds([]);
      setShowCreator(false);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create campaign");
    } finally {
      setCreating(false);
    }
  }

  async function handleLifecycle(
    campaignId: string,
    action: "start" | "pause" | "resume" | "cancel"
  ) {
    setError(null);
    setNotice(null);
    try {
      const updated = await apiFetch<CampaignDetail>(`/campaigns/${campaignId}/${action}`, {
        method: "POST",
      });
      setNotice(`Campaign "${updated.name}" transitioned to ${updated.status}.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to ${action} campaign`);
    }
  }

  return (
    <AppShell
      title="Outbound Campaigns"
      subtitle="Compliance-gated, CPS- and concurrency-throttled outbound voice campaigns"
      actions={
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => setShowCreator((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            {showCreator ? "Close Builder" : "New Campaign"}
          </button>
        </div>
      }
    >
      {error && (
        <div className="mb-5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="mb-5 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      {showCreator && (
        <form
          onSubmit={handleCreateCampaign}
          className="mb-6 rounded-xl border border-slate-200 bg-white p-6 shadow-xs"
        >
          <h2 className="mb-4 flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Megaphone className="h-4 w-4 text-blue-600" />
            Guided Campaign Builder
          </h2>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Campaign Name
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Q4 Festive Demo Outreach"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Voice Agent
              </label>
              <select
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                {agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Outbound SIP Trunk
              </label>
              <select
                value={trunkId}
                onChange={(e) => setTrunkId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="">Organization Default Outbound Trunk</option>
                {trunks
                  .filter((t) => t.direction !== "inbound")
                  .map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name} ({t.caller_id})
                    </option>
                  ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Compliance / Caller Series
              </label>
              <select
                value={campaignType}
                onChange={(e) =>
                  setCampaignType(
                    e.target.value as "promotional_140" | "transactional_160" | "internal_test"
                  )
                }
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="promotional_140">Promotional (140 Series / Consent + DND)</option>
                <option value="transactional_160">Transactional / Service (160 Series)</option>
                <option value="internal_test">Internal QA Test</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                TRAI DLT Template ID
              </label>
              <input
                type="text"
                value={dltTemplateId}
                onChange={(e) => setDltTemplateId(e.target.value)}
                placeholder="Optional DLT Template ID"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Target Language
              </label>
              <select
                value={targetLanguage}
                onChange={(e) => setTargetLanguage(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="hinglish">Hinglish</option>
                <option value="hi">Hindi</option>
                <option value="en">English</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Calling Hours (Local Lead TZ)
              </label>
              <div className="flex items-center gap-2">
                <input
                  type="time"
                  value={windowStart}
                  onChange={(e) => setWindowStart(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <span className="text-xs text-slate-500">to</span>
                <input
                  type="time"
                  value={windowEnd}
                  onChange={(e) => setWindowEnd(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Concurrency Limit & Retries
              </label>
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="number"
                  min={1}
                  max={500}
                  value={concurrentCallLimit}
                  onChange={(e) => setConcurrentCallLimit(Number(e.target.value))}
                  title="Concurrent Call Limit"
                  className="rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
                />
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={maxAttempts}
                  onChange={(e) => setMaxAttempts(Number(e.target.value))}
                  title="Max Attempts"
                  className="rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
                />
                <input
                  type="number"
                  min={1}
                  max={10080}
                  value={retryIntervalMinutes}
                  onChange={(e) => setRetryIntervalMinutes(Number(e.target.value))}
                  title="Retry Minutes"
                  className="rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
                />
              </div>
              <p className="mt-1 text-[11px] text-slate-400">
                Concurrency · Max attempts · Retry mins
              </p>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Sales Objective
              </label>
              <textarea
                rows={2}
                required
                value={objective}
                onChange={(e) => setObjective(e.target.value)}
                placeholder="Qualify retail stores and book 15-minute product demos."
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Campaign Instructions (Optional)
              </label>
              <textarea
                rows={2}
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
                placeholder="Mention Q4 annual onboarding offer and prioritize appointment booking."
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>

          <div className="mt-4">
            <div className="mb-1.5 flex items-center justify-between">
              <label className="text-xs font-medium text-slate-700">
                Select Initial Leads ({selectedLeadIds.length} selected of {leads.length})
              </label>
              <button
                type="button"
                onClick={() =>
                  setSelectedLeadIds(
                    selectedLeadIds.length === leads.length ? [] : leads.map((l) => l.id)
                  )
                }
                className="text-xs font-medium text-blue-600 hover:underline"
              >
                {selectedLeadIds.length === leads.length ? "Clear all" : "Select all"}
              </button>
            </div>
            <div className="max-h-40 overflow-y-auto rounded-lg border border-slate-200 p-2 grid grid-cols-1 gap-1.5 sm:grid-cols-2 md:grid-cols-3">
              {leads.length === 0 ? (
                <p className="col-span-3 p-2 text-xs text-slate-500">
                  No leads available yet. Add or import leads in Leads & DND first.
                </p>
              ) : (
                leads.map((lead) => (
                  <label
                    key={lead.id}
                    className="flex cursor-pointer items-center gap-2 rounded border border-slate-100 px-2.5 py-1.5 text-xs hover:bg-slate-50"
                  >
                    <input
                      type="checkbox"
                      checked={selectedLeadIds.includes(lead.id)}
                      onChange={() => toggleLead(lead.id)}
                    />
                    <span className="truncate font-medium text-slate-800">{lead.full_name}</span>
                    <span className="font-mono text-[11px] text-slate-500">{lead.phone_e164}</span>
                  </label>
                ))
              )}
            </div>
          </div>

          <div className="mt-5 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreator(false)}
              className="rounded-lg border border-[#e5e7eb] bg-white px-4 py-1.5 text-[12px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={creating}
              className="rounded-lg bg-black px-4 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs cursor-pointer transition disabled:opacity-60"
            >
              {creating ? "Creating..." : "Create Campaign"}
            </button>
          </div>
        </form>
      )}

      <section className="overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
        <div className="border-b border-[#e5e7eb] px-5 py-3">
          <h2 className="text-[13px] font-semibold text-gray-900">
            Campaign Directory ({campaigns.length})
          </h2>
        </div>
        {loading ? (
          <div className="p-8 text-center text-[12.5px] text-gray-500">Loading campaigns...</div>
        ) : campaigns.length === 0 ? (
          <div className="p-8 text-center text-[12.5px] text-gray-500">
            No outbound campaigns created yet. Click &ldquo;New Campaign&rdquo; to launch one.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-[#e5e7eb] text-left text-[12.5px]">
              <thead className="bg-gray-50/80 text-[11px] font-semibold uppercase tracking-wide text-gray-500">
                <tr>
                  <th className="px-4 py-2.5">Campaign</th>
                  <th className="px-4 py-2.5">Type & Lang</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Progress</th>
                  <th className="px-4 py-2.5">Limits</th>
                  <th className="px-4 py-2.5 text-right">Controls</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {campaigns.map((camp) => {
                  const st = camp.stats;
                  return (
                    <tr key={camp.id} className="hover:bg-gray-50/60 transition">
                      <td className="px-4 py-3">
                        <Link
                          href={`/campaigns/${camp.id}`}
                          className="font-semibold text-gray-900 hover:underline"
                        >
                          {camp.name}
                        </Link>
                        <p className="max-w-xs truncate text-[11.5px] text-gray-500">{camp.objective}</p>
                      </td>
                      <td className="px-4 py-3 text-[12px] text-gray-600">
                        <div>{camp.campaign_type}</div>
                        <div className="text-gray-400 font-mono text-[11px]">{camp.target_language}</div>
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                            STATUS_BADGE[camp.status] ??
                            "border-[#e5e7eb] bg-gray-100 text-gray-700"
                          }`}
                        >
                          {camp.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-[12px] text-gray-700">
                        {st ? (
                          <div>
                            <span className="font-semibold">{st.completed}</span>/{st.total_leads}{" "}
                            done
                            <div className="text-[11px] text-gray-500">
                              {st.dialing} dialing · {st.retry_scheduled} retry · {st.opted_out} DND
                            </div>
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="px-4 py-3 text-[12px] text-gray-600">
                        {camp.concurrent_call_limit} concurrent · {camp.max_attempts} tries
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {(camp.status === "draft" || camp.status === "scheduled") && (
                            <button
                              type="button"
                              onClick={() => void handleLifecycle(camp.id, "start")}
                              className="inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11.5px] font-medium text-emerald-700 hover:bg-emerald-100 cursor-pointer"
                            >
                              <Play className="h-3 w-3" />
                              Start
                            </button>
                          )}
                          {camp.status === "running" && (
                            <button
                              type="button"
                              onClick={() => void handleLifecycle(camp.id, "pause")}
                              className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-2.5 py-1 text-[11.5px] font-medium text-amber-700 hover:bg-amber-100 cursor-pointer"
                            >
                              <Pause className="h-3 w-3" />
                              Pause
                            </button>
                          )}
                          {camp.status === "paused" && (
                            <button
                              type="button"
                              onClick={() => void handleLifecycle(camp.id, "resume")}
                              className="inline-flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11.5px] font-medium text-emerald-700 hover:bg-emerald-100 cursor-pointer"
                            >
                              <Play className="h-3 w-3" />
                              Resume
                            </button>
                          )}
                          {camp.status !== "archived" && (
                            <button
                              type="button"
                              onClick={() => void handleLifecycle(camp.id, "cancel")}
                              className="inline-flex items-center gap-1 rounded border border-[#e5e7eb] px-2 py-1 text-[11.5px] text-gray-600 hover:bg-gray-100 cursor-pointer"
                              title="Archive / Cancel Campaign"
                            >
                              <XCircle className="h-3.5 w-3.5" />
                            </button>
                          )}
                          <Link
                            href={`/campaigns/${camp.id}`}
                            className="rounded border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition"
                          >
                            Monitor
                          </Link>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </AppShell>
  );
}
