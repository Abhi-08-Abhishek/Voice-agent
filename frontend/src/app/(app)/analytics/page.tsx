"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Activity, Cpu, DollarSign, Gauge, RefreshCw, ShieldCheck, TrendingUp } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type {
  AgentAnalyticsItem,
  AnalyticsOverview,
  AnalyticsQA,
  CampaignAnalyticsItem,
  ProviderAnalyticsItem,
} from "@/lib/types";

export default function AnalyticsPage() {
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignAnalyticsItem[]>([]);
  const [agents, setAgents] = useState<AgentAnalyticsItem[]>([]);
  const [providers, setProviders] = useState<ProviderAnalyticsItem[]>([]);
  const [qa, setQa] = useState<AnalyticsQA | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, camp, ag, prov, qaRes] = await Promise.all([
        apiFetch<AnalyticsOverview>("/analytics/overview"),
        apiFetch<{ items: CampaignAnalyticsItem[] }>("/analytics/campaigns"),
        apiFetch<{ items: AgentAnalyticsItem[] }>("/analytics/agents"),
        apiFetch<{ items: ProviderAnalyticsItem[] }>("/analytics/providers"),
        apiFetch<AnalyticsQA>("/analytics/qa"),
      ]);
      setOverview(ov);
      setCampaigns(camp.items);
      setAgents(ag.items);
      setProviders(prov.items);
      setQa(qaRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load analytics");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  return (
    <AppShell
      title="Analytics & Measured Usage"
      subtitle="Strict separation between measured telemetry/invoiced costs and rate-card estimates"
      actions={
        <button
          type="button"
          onClick={() => void loadAnalytics()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      }
    >
      {error && (
        <div className="mb-5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {loading || !overview ? (
        <div className="rounded-xl border border-[#e5e7eb] bg-white p-8 text-center text-[12.5px] text-gray-500">
          Loading measured telemetry & analytics...
        </div>
      ) : (
        <div className="space-y-5">
          {/* Top KPIs */}
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs">
              <div className="flex items-center justify-between text-[11.5px] font-medium text-gray-500">
                <span>Call Volume & Qualification</span>
                <Activity className="h-4 w-4 text-gray-500" />
              </div>
              <p className="mt-2 text-2xl font-semibold text-gray-900">
                {overview.total_calls} calls
              </p>
              <p className="mt-1 text-[11.5px] text-gray-500">
                {overview.qualified_calls} qualified ({overview.qualification_rate}%) ·{" "}
                {overview.completed_calls} completed
              </p>
            </div>

            <div className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs">
              <div className="flex items-center justify-between text-[11.5px] font-medium text-gray-500">
                <span>Measured Turn Latency</span>
                <Gauge className="h-4 w-4 text-emerald-600" />
              </div>
              <p className="mt-2 text-2xl font-semibold text-gray-900">
                {overview.avg_p50_turn_latency_ms !== null
                  ? `${overview.avg_p50_turn_latency_ms} ms`
                  : "—"}
              </p>
              <p className="mt-1 text-[11.5px] text-gray-500">
                Avg P95:{" "}
                {overview.avg_p95_turn_latency_ms !== null
                  ? `${overview.avg_p95_turn_latency_ms} ms`
                  : "—"}{" "}
                · Avg duration {overview.avg_duration_seconds}s
              </p>
            </div>

            <div className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs">
              <div className="flex items-center justify-between text-[11.5px] font-medium text-gray-500">
                <span>Actual Invoiced Cost vs Estimated</span>
                <DollarSign className="h-4 w-4 text-amber-600" />
              </div>
              <p className="mt-2 text-2xl font-semibold text-gray-900">
                ${overview.actual_measured_cost_usd.toFixed(4)}
                <span className="ml-1.5 text-[11.5px] font-normal text-gray-500">actual</span>
              </p>
              <p className="mt-1 text-[11.5px] text-gray-500">
                Previously recorded estimates: ${overview.estimated_cost_usd.toFixed(4)} ? {overview.calls_without_cost ?? 0} calls have no billing data
              </p>
            </div>

            <div className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs">
              <div className="flex items-center justify-between text-[11.5px] font-medium text-gray-500">
                <span>Measured Media & Tokens</span>
                <Cpu className="h-4 w-4 text-gray-500" />
              </div>
              <p className="mt-2 text-2xl font-semibold text-gray-900">
                {overview.measured_total_stt_seconds.toFixed(1)}s STT
              </p>
              <p className="mt-1 text-[11.5px] text-gray-500">
                {(
                  overview.measured_total_llm_input_tokens +
                  overview.measured_total_llm_output_tokens
                ).toLocaleString()}{" "}
                LLM tok · {overview.measured_total_tts_characters.toLocaleString()} TTS chars
              </p>
            </div>
          </div>

          {/* Outcomes + Compliance Summary */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            <section className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <h2 className="mb-3 flex items-center gap-2 text-[13px] font-semibold text-gray-900">
                <TrendingUp className="h-4 w-4 text-gray-700" />
                Recorded Call Outcomes
              </h2>
              {overview.outcomes.length === 0 ? (
                <p className="text-[12px] text-gray-500">No finalized call outcomes recorded yet.</p>
              ) : (
                <ul className="space-y-2 text-[12px]">
                  {overview.outcomes.map((o) => (
                    <li
                      key={o.outcome_type}
                      className="flex items-center justify-between rounded-lg border border-[#e5e7eb] bg-gray-50/70 px-3 py-2"
                    >
                      <span className="font-medium text-gray-800">{o.outcome_type}</span>
                      <span className="font-semibold font-mono text-gray-900">{o.count}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="lg:col-span-2 rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <h2 className="mb-3 text-[13px] font-semibold text-gray-900">
                Provider Unit Consumption ({providers.length})
              </h2>
              {providers.length === 0 ? (
                <p className="text-[12px] text-gray-500">No usage telemetry persisted yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-[#e5e7eb] text-left text-[12px]">
                    <thead className="bg-gray-50/80 font-semibold uppercase text-[10.5px] text-gray-500">
                      <tr>
                        <th className="px-3 py-2">Role</th>
                        <th className="px-3 py-2">Provider / Model</th>
                        <th className="px-3 py-2">Calls</th>
                        <th className="px-3 py-2">Measured Units</th>
                        <th className="px-3 py-2 text-right">Actual / Est. USD</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {providers.map((p, idx) => (
                        <tr key={`${p.provider_role}-${p.provider_key}-${idx}`} className="hover:bg-gray-50/60">
                          <td className="px-3 py-2 uppercase font-semibold text-gray-600">
                            {p.provider_role}
                          </td>
                          <td className="px-3 py-2 text-gray-900">
                            {p.provider_key}
                            {p.model_name ? ` (${p.model_name})` : ""}
                          </td>
                          <td className="px-3 py-2 text-gray-700">{p.call_count}</td>
                          <td className="px-3 py-2 font-mono text-gray-600">
                            {p.provider_role === "stt" && `${p.measured_stt_seconds.toFixed(1)}s`}
                            {p.provider_role === "llm" &&
                              `${p.measured_llm_input_tokens.toLocaleString()} in / ${p.measured_llm_output_tokens.toLocaleString()} out`}
                            {p.provider_role === "tts" &&
                              `${p.measured_tts_characters.toLocaleString()} chars`}
                            {p.provider_role === "sip" && `${p.measured_sip_minutes.toFixed(2)} min`}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-gray-700">
                            ${p.actual_measured_cost_usd.toFixed(4)} / ${p.estimated_cost_usd.toFixed(4)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </div>

          {/* Automated QA Scorecard */}
          <section className="overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e5e7eb] px-5 py-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <h2 className="text-[13px] font-semibold text-gray-900">
                  Automated QA Scorecard (LLM-as-a-Judge)
                </h2>
              </div>
              <span className="text-[11.5px] text-gray-500">
                {qa ? `${qa.evaluated_calls} calls evaluated` : "—"}
              </span>
            </div>

            {!qa || qa.evaluated_calls === 0 ? (
              <p className="p-5 text-[12px] text-gray-500">
                No calls graded yet. Completed voice and chat sessions are scored automatically, or trigger manual grading from any Call History detail page.
              </p>
            ) : (
              <div className="space-y-4 p-5">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3">
                    <span className="text-[11px] font-medium text-gray-500">Avg Overall QA</span>
                    <p className="mt-1 text-xl font-semibold text-gray-900">
                      {qa.avg_overall_score !== null ? `${qa.avg_overall_score}/100` : "—"}
                    </p>
                  </div>
                  <div className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3">
                    <span className="text-[11px] font-medium text-gray-500">Compliance Pass (&ge;80)</span>
                    <p className="mt-1 text-xl font-semibold text-emerald-700">
                      {qa.compliance_pass_rate !== null ? `${qa.compliance_pass_rate}%` : "—"}
                    </p>
                  </div>
                  <div className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3">
                    <span className="text-[11px] font-medium text-gray-500">Avg Grounding</span>
                    <p className="mt-1 text-xl font-semibold text-gray-900">
                      {qa.avg_grounding_score !== null ? `${qa.avg_grounding_score}/100` : "—"}
                    </p>
                  </div>
                  <div className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3">
                    <span className="text-[11px] font-medium text-gray-500">Avg Closing</span>
                    <p className="mt-1 text-xl font-semibold text-gray-900">
                      {qa.avg_closing_score !== null ? `${qa.avg_closing_score}/100` : "—"}
                    </p>
                  </div>
                </div>

                {qa.versions.length > 0 && (
                  <div className="overflow-x-auto rounded-lg border border-[#e5e7eb]">
                    <table className="min-w-full divide-y divide-[#e5e7eb] text-left text-[12px]">
                      <thead className="bg-gray-50/80 font-semibold uppercase text-[10.5px] text-gray-500">
                        <tr>
                          <th className="px-3.5 py-2">Agent &amp; Version</th>
                          <th className="px-3.5 py-2">Evaluated</th>
                          <th className="px-3.5 py-2">Overall</th>
                          <th className="px-3.5 py-2">Compliance</th>
                          <th className="px-3.5 py-2">Grounding</th>
                          <th className="px-3.5 py-2">Objections</th>
                          <th className="px-3.5 py-2">Closing</th>
                          <th className="px-3.5 py-2 text-right">Pass Rate</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100">
                        {qa.versions.map((v) => (
                          <tr key={v.agent_version_id} className="hover:bg-gray-50/60">
                            <td className="px-3.5 py-2 font-medium text-gray-900">
                              <Link href={`/agents/${v.agent_id}`} className="hover:underline">
                                {v.agent_name}
                              </Link>{" "}
                              <span className="ml-1 rounded bg-gray-100 px-1.5 py-0.5 font-mono text-[10.5px] text-gray-600">
                                v{v.version_number}
                              </span>
                            </td>
                            <td className="px-3.5 py-2 text-gray-700">{v.evaluated_calls}</td>
                            <td className="px-3.5 py-2 font-semibold text-gray-900">
                              {v.avg_overall_score ?? "—"}
                            </td>
                            <td className="px-3.5 py-2 text-gray-700">
                              {v.avg_compliance_score ?? "—"}
                            </td>
                            <td className="px-3.5 py-2 text-gray-700">
                              {v.avg_grounding_score ?? "—"}
                            </td>
                            <td className="px-3.5 py-2 text-gray-700">
                              {v.avg_objection_score ?? "—"}
                            </td>
                            <td className="px-3.5 py-2 text-gray-700">
                              {v.avg_closing_score ?? "—"}
                            </td>
                            <td className="px-3.5 py-2 text-right font-mono text-emerald-700">
                              {v.compliance_pass_rate !== null ? `${v.compliance_pass_rate}%` : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {qa.calls.length > 0 && (
                  <div className="overflow-x-auto rounded-lg border border-[#e5e7eb]">
                    <table className="min-w-full divide-y divide-[#e5e7eb] text-left text-[12px]">
                      <thead className="bg-gray-50/80 font-semibold uppercase text-[10.5px] text-gray-500">
                        <tr>
                          <th className="px-3.5 py-2">Call</th>
                          <th className="px-3.5 py-2">Agent</th>
                          <th className="px-3.5 py-2">Score</th>
                          <th className="px-3.5 py-2">Rubric (C / G / O / Cl)</th>
                          <th className="px-3.5 py-2">Flagged Issues</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100">
                        {qa.calls.map((c) => (
                          <tr key={c.call_session_id} className="hover:bg-gray-50/60">
                            <td className="px-3.5 py-2 font-mono text-[11px]">
                              <Link
                                href={`/calls/${c.call_session_id}`}
                                className="text-gray-900 underline hover:text-gray-700"
                              >
                                {c.call_session_id.slice(0, 8)}
                              </Link>
                            </td>
                            <td className="px-3.5 py-2 text-gray-800">
                              {c.agent_name} v{c.version_number}
                            </td>
                            <td className="px-3.5 py-2 font-semibold">
                              <span
                                className={
                                  c.overall_score >= 80
                                    ? "text-emerald-700"
                                    : c.overall_score >= 60
                                      ? "text-amber-700"
                                      : "text-rose-700"
                                }
                              >
                                {c.overall_score}/100
                              </span>
                            </td>
                            <td className="px-3.5 py-2 font-mono text-[11px] text-gray-600">
                              {c.compliance_score ?? "—"} / {c.grounding_score ?? "—"} /{" "}
                              {c.objection_score ?? "—"} / {c.closing_score ?? "—"}
                            </td>
                            <td className="px-3.5 py-2 text-gray-600">
                              {c.flagged_issues.length > 0 ? (
                                <span className="text-rose-700">{c.flagged_issues[0]}</span>
                              ) : (
                                <span className="text-emerald-700">No issues flagged</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </section>

          {/* Agent Breakdown */}
          <section className="overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="border-b border-[#e5e7eb] px-5 py-3">
              <h2 className="text-[13px] font-semibold text-gray-900">Agent Performance</h2>
            </div>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-[#e5e7eb] text-left text-[12px]">
                <thead className="bg-gray-50/80 font-semibold uppercase text-[10.5px] text-gray-500">
                  <tr>
                    <th className="px-4 py-2.5">Agent</th>
                    <th className="px-4 py-2.5">Calls</th>
                    <th className="px-4 py-2.5">Qualified</th>
                    <th className="px-4 py-2.5">Avg P50 / P95</th>
                    <th className="px-4 py-2.5 text-right">Actual / Est. USD</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {agents.map((ag) => (
                    <tr key={ag.agent_id} className="hover:bg-gray-50/60">
                      <td className="px-4 py-2.5">
                        <Link
                          href={`/agents/${ag.agent_id}`}
                          className="font-semibold text-gray-900 hover:underline"
                        >
                          {ag.agent_name}
                        </Link>
                        <span className="ml-2 text-[11px] font-mono text-gray-400">{ag.engine_mode}</span>
                      </td>
                      <td className="px-4 py-2.5 text-gray-700">
                        {ag.total_calls} ({ag.completed_calls} done)
                      </td>
                      <td className="px-4 py-2.5 text-gray-700">
                        {ag.qualified_calls} ({ag.qualification_rate}%)
                      </td>
                      <td className="px-4 py-2.5 font-mono text-gray-600">
                        {ag.avg_p50_turn_latency_ms ?? "—"}ms /{" "}
                        {ag.avg_p95_turn_latency_ms ?? "—"}ms
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-gray-700">
                        ${ag.actual_measured_cost_usd.toFixed(4)} / $
                        {ag.estimated_cost_usd.toFixed(4)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* Campaign Breakdown */}
          <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
            <div className="border-b border-slate-200 px-5 py-3.5">
              <h2 className="text-sm font-semibold text-slate-900">Campaign Funnel Metrics</h2>
            </div>
            {campaigns.length === 0 ? (
              <p className="p-5 text-xs text-slate-500">No campaigns launched yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                  <thead className="bg-slate-50 font-semibold uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Campaign</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Funnel</th>
                      <th className="px-4 py-2.5">Calls / Qualified</th>
                      <th className="px-4 py-2.5 text-right">Actual / Est. USD</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {campaigns.map((c) => (
                      <tr key={c.campaign_id}>
                        <td className="px-4 py-2.5">
                          <Link
                            href={`/campaigns/${c.campaign_id}`}
                            className="font-medium text-slate-900 hover:text-blue-600"
                          >
                            {c.campaign_name}
                          </Link>
                        </td>
                        <td className="px-4 py-2.5 text-slate-700">{c.status}</td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {c.completed_leads}/{c.total_enrolled} done · {c.voicemail_amd_leads} AMD ·{" "}
                          {c.opted_out_leads} DND
                        </td>
                        <td className="px-4 py-2.5 text-slate-700">
                          {c.total_calls} calls / {c.qualified_calls} qual
                        </td>
                        <td className="px-4 py-2.5 text-right font-mono text-slate-700">
                          ${c.actual_measured_cost_usd.toFixed(4)} / $
                          {c.estimated_cost_usd.toFixed(4)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </AppShell>
  );
}
