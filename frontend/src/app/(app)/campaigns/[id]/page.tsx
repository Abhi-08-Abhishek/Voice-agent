"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  Pause,
  Play,
  RefreshCw,
  Send,
  UserPlus,
  XCircle,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type {
  CampaignDetail,
  CampaignEnrollResult,
  CampaignLead,
  CampaignTickResult,
  Lead,
  PaginatedResponse,
} from "@/lib/types";

export default function CampaignDetailPage() {
  const params = useParams<{ id: string }>();
  const campaignId = params.id;

  const [campaign, setCampaign] = useState<CampaignDetail | null>(null);
  const [campLeads, setCampLeads] = useState<CampaignLead[]>([]);
  const [allLeads, setAllLeads] = useState<Lead[]>([]);
  const [selectedAddLeads, setSelectedAddLeads] = useState<string[]>([]);
  const [stateFilter, setStateFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [dispatching, setDispatching] = useState(false);
  const [bypassHours, setBypassHours] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ page_size: "100" });
      if (stateFilter) qs.set("state", stateFilter);

      const [detailRes, leadsRes, orgLeadsRes] = await Promise.all([
        apiFetch<CampaignDetail>(`/campaigns/${campaignId}`),
        apiFetch<PaginatedResponse<CampaignLead>>(`/campaigns/${campaignId}/leads?${qs.toString()}`),
        apiFetch<PaginatedResponse<Lead>>("/leads?page_size=100"),
      ]);
      setCampaign(detailRes);
      setCampLeads(leadsRes.items);
      setAllLeads(orgLeadsRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load campaign detail");
    } finally {
      setLoading(false);
    }
  }, [campaignId, stateFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleAction(action: "start" | "pause" | "resume" | "cancel") {
    setError(null);
    setNotice(null);
    try {
      const updated = await apiFetch<CampaignDetail>(`/campaigns/${campaignId}/${action}`, {
        method: "POST",
      });
      setCampaign(updated);
      setNotice(`Campaign status changed to ${updated.status}.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to ${action} campaign`);
    }
  }

  async function handleDispatchBatch() {
    setDispatching(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<CampaignTickResult>(
        `/campaigns/${campaignId}/dispatch-batch`,
        {
          method: "POST",
          body: JSON.stringify({
            bypass_calling_hours: bypassHours,
          }),
        }
      );
      setNotice(
        `Dialer tick: dispatched ${res.dispatched_count}, skipped compliance ${res.skipped_compliance_count}, deferred capacity ${res.deferred_capacity_count}, rescheduled calling window ${res.rescheduled_window_count}.` +
          (res.notes.length > 0 ? ` Notes: ${res.notes.join("; ")}` : "")
      );
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to dispatch batch");
    } finally {
      setDispatching(false);
    }
  }

  async function handleEnrollSelected() {
    if (selectedAddLeads.length === 0) return;
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<CampaignEnrollResult>(`/campaigns/${campaignId}/leads`, {
        method: "POST",
        body: JSON.stringify({ lead_ids: selectedAddLeads }),
      });
      setNotice(
        `Enrolled ${res.enrolled_count} leads (${res.skipped_existing_count} already enrolled).`
      );
      setSelectedAddLeads([]);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to enroll leads");
    }
  }

  const enrolledLeadIds = new Set(campLeads.map((cl) => cl.lead_id));
  const unenrolledLeads = allLeads.filter((l) => !enrolledLeadIds.has(l.id));

  return (
    <AppShell
      title={campaign ? campaign.name : "Campaign Detail"}
      subtitle={
        campaign
          ? `${campaign.status.toUpperCase()} · ${campaign.campaign_type} · Agent: ${campaign.agent_name ?? campaign.agent_id}`
          : "Live campaign funnel, throttling controls, and dialing queue"
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/campaigns"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="h-4 w-4" />
            Campaigns
          </Link>
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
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

      {loading && !campaign ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading campaign...
        </div>
      ) : !campaign ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Campaign not found.
        </div>
      ) : (
        <div className="space-y-6">
          {/* Funnel Cards */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-8">
            {[
              { label: "Total", value: campaign.stats.total_leads },
              { label: "Pending", value: campaign.stats.pending },
              { label: "Dialing", value: campaign.stats.dialing },
              { label: "Retry", value: campaign.stats.retry_scheduled },
              { label: "Completed", value: campaign.stats.completed },
              { label: "Voicemail AMD", value: campaign.stats.voicemail_amd },
              { label: "Opted Out", value: campaign.stats.opted_out },
              { label: "Failed / Skipped", value: campaign.stats.failed + campaign.stats.skipped_compliance },
            ].map((item) => (
              <div
                key={item.label}
                className="rounded-xl border border-slate-200 bg-white p-3.5 text-center shadow-xs"
              >
                <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
                  {item.label}
                </p>
                <p className="mt-1 text-xl font-semibold text-slate-900">{item.value}</p>
              </div>
            ))}
          </div>

          {/* Controls Bar */}
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="flex flex-wrap items-center gap-2">
              {(campaign.status === "draft" || campaign.status === "scheduled") && (
                <button
                  type="button"
                  onClick={() => void handleAction("start")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-700"
                >
                  <Play className="h-3.5 w-3.5" />
                  Start Campaign
                </button>
              )}
              {campaign.status === "running" && (
                <button
                  type="button"
                  onClick={() => void handleAction("pause")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-amber-700"
                >
                  <Pause className="h-3.5 w-3.5" />
                  Pause
                </button>
              )}
              {campaign.status === "paused" && (
                <button
                  type="button"
                  onClick={() => void handleAction("resume")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-700"
                >
                  <Play className="h-3.5 w-3.5" />
                  Resume
                </button>
              )}
              {campaign.status !== "archived" && (
                <button
                  type="button"
                  onClick={() => void handleAction("cancel")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <XCircle className="h-3.5 w-3.5" />
                  Archive
                </button>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              {campaign.campaign_type === "internal_test" && (
                <label className="flex items-center gap-1.5 text-xs text-slate-600">
                  <input
                    type="checkbox"
                    checked={bypassHours}
                    onChange={(e) => setBypassHours(e.target.checked)}
                  />
                  Bypass calling hours (internal test)
                </label>
              )}
              <button
                type="button"
                disabled={dispatching || campaign.status !== "running"}
                onClick={() => void handleDispatchBatch()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-black px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                {dispatching ? "Dispatching..." : "Dispatch Batch Now"}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            {/* Enrolled Leads Table */}
            <div className="lg:col-span-2 overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e5e7eb] px-5 py-3">
                <h2 className="text-[13px] font-semibold text-gray-900">
                  Enrolled Leads ({campLeads.length})
                </h2>
                <select
                  value={stateFilter}
                  onChange={(e) => setStateFilter(e.target.value)}
                  className="rounded-lg border border-gray-200 bg-white px-2.5 py-1 text-[12px] focus:border-gray-400 focus:outline-none"
                >
                  <option value="">All states</option>
                  <option value="pending">Pending</option>
                  <option value="dialing">Dialing</option>
                  <option value="retry_scheduled">Retry Scheduled</option>
                  <option value="completed">Completed</option>
                  <option value="voicemail_amd">Voicemail AMD</option>
                  <option value="opted_out">Opted Out / DND</option>
                  <option value="skipped_compliance">Skipped Compliance</option>
                  <option value="failed">Failed</option>
                </select>
              </div>
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-[#e5e7eb] text-left text-[12px]">
                  <thead className="bg-gray-50/80 font-semibold uppercase tracking-wide text-[10.5px] text-gray-500">
                    <tr>
                      <th className="px-4 py-2.5">Lead</th>
                      <th className="px-4 py-2.5">State</th>
                      <th className="px-4 py-2.5">Attempts</th>
                      <th className="px-4 py-2.5">Next Attempt</th>
                      <th className="px-4 py-2.5 text-right">Last Call</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {campLeads.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="px-4 py-6 text-center text-gray-500">
                          No leads match this filter.
                        </td>
                      </tr>
                    ) : (
                      campLeads.map((cl) => (
                        <tr key={cl.id} className="hover:bg-gray-50/60">
                          <td className="px-4 py-2.5">
                            <p className="font-medium text-gray-900">{cl.lead_name}</p>
                            <p className="font-mono text-[11px] text-gray-500">
                              {cl.lead_phone_e164}
                            </p>
                          </td>
                          <td className="px-4 py-2.5">
                            <span className="rounded bg-gray-100 px-2 py-0.5 font-mono text-[11px] font-medium text-gray-700">
                              {cl.state}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-gray-700">
                            {cl.attempt_count} / {campaign.max_attempts}
                          </td>
                          <td className="px-4 py-2.5 text-gray-500">
                            {cl.next_attempt_at
                              ? new Date(cl.next_attempt_at).toLocaleString()
                              : "—"}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {cl.last_call_id ? (
                              <Link
                                href={`/calls/${cl.last_call_id}`}
                                className="font-medium text-gray-900 underline hover:text-gray-700"
                              >
                                {cl.last_call_status ?? "Inspect"}
                              </Link>
                            ) : (
                              <span className="text-gray-400">Not dialed</span>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Enroll More Leads */}
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <h2 className="mb-3 flex items-center gap-2 text-[13px] font-semibold text-gray-900">
                <UserPlus className="h-4 w-4 text-gray-700" />
                Enroll Additional Leads ({unenrolledLeads.length} available)
              </h2>
              {unenrolledLeads.length === 0 ? (
                <p className="text-[12px] text-gray-500">
                  All active organization leads are already enrolled in this campaign.
                </p>
              ) : (
                <>
                  <div className="max-h-64 space-y-1.5 overflow-y-auto rounded-lg border border-[#e5e7eb] p-2">
                    {unenrolledLeads.map((l) => (
                      <label
                        key={l.id}
                        className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-[12px] hover:bg-gray-50"
                      >
                        <input
                          type="checkbox"
                          checked={selectedAddLeads.includes(l.id)}
                          onChange={() =>
                            setSelectedAddLeads((prev) =>
                              prev.includes(l.id)
                                ? prev.filter((item) => item !== l.id)
                                : [...prev, l.id]
                            )
                          }
                        />
                        <span className="truncate font-medium text-gray-800">{l.full_name}</span>
                        <span className="font-mono text-[11px] text-gray-500">{l.phone_e164}</span>
                      </label>
                    ))}
                  </div>
                  <button
                    type="button"
                    disabled={selectedAddLeads.length === 0}
                    onClick={() => void handleEnrollSelected()}
                    className="mt-3 w-full rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 cursor-pointer transition disabled:opacity-50"
                  >
                    Enroll {selectedAddLeads.length} Lead(s)
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
