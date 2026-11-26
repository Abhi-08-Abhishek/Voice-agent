"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, History } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type { Agent, CallSession, PaginatedResponse, PaginationMeta } from "@/lib/types";

const CALL_STATUS_BADGE: Record<string, string> = {
  completed: "bg-emerald-50 text-emerald-700 border-emerald-200",
  in_progress: "bg-blue-50 text-blue-700 border-blue-200",
  initiated: "bg-amber-50 text-amber-700 border-amber-200",
  ringing: "bg-amber-50 text-amber-700 border-amber-200",
  failed: "bg-red-50 text-red-700 border-red-200",
};

export default function CallsListPage() {
  const [calls, setCalls] = useState<CallSession[]>([]);
  const [agentsMap, setAgentsMap] = useState<Record<string, string>>({});
  const [agentList, setAgentList] = useState<Agent[]>([]);
  const [meta, setMeta] = useState<PaginationMeta | null>(null);
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState("");
  const [directionFilter, setDirectionFilter] = useState("");
  const [agentFilter, setAgentFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadCalls = useCallback(
    async (targetPage: number, status: string, direction: string, agentId: string) => {
      setLoading(true);
      setError(null);
      try {
        const params = new URLSearchParams({
          page: String(targetPage),
          page_size: "20",
        });
        if (status) params.set("status", status);
        if (direction) params.set("direction", direction);
        if (agentId) params.set("agent_id", agentId);

        const [callsRes, agentsRes] = await Promise.all([
          apiFetch<PaginatedResponse<CallSession>>(`/calls?${params.toString()}`),
          apiFetch<PaginatedResponse<Agent>>("/agents?page_size=100"),
        ]);

        const nextAgentsMap: Record<string, string> = {};
        for (const agent of agentsRes.items) {
          nextAgentsMap[agent.id] = agent.name;
        }
        setAgentsMap(nextAgentsMap);
        setAgentList(agentsRes.items);
        setCalls(callsRes.items);
        setMeta(callsRes.meta);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load call history");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    void loadCalls(page, statusFilter, directionFilter, agentFilter);
  }, [page, statusFilter, directionFilter, agentFilter, loadCalls]);

  return (
    <AppShell
      title="Call History"
      subtitle="Inspect persisted WebRTC sandbox and SIP phone call sessions, transcripts, and outcomes"
    >
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <select
          value={statusFilter}
          onChange={(e) => {
            setPage(1);
            setStatusFilter(e.target.value);
          }}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All statuses</option>
          <option value="initiated">Initiated</option>
          <option value="in_progress">In Progress</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
        </select>

        <select
          value={directionFilter}
          onChange={(e) => {
            setPage(1);
            setDirectionFilter(e.target.value);
          }}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All directions</option>
          <option value="webrtc_sandbox">WebRTC Sandbox</option>
          <option value="inbound">Inbound</option>
          <option value="outbound">Outbound</option>
        </select>

        <select
          value={agentFilter}
          onChange={(e) => {
            setPage(1);
            setAgentFilter(e.target.value);
          }}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:border-blue-500 focus:outline-none"
        >
          <option value="">All Agents</option>
          {agentList.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} ({a.status})
            </option>
          ))}
        </select>

        <Link
          href="/calls/live"
          className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-black px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition"
        >
          Open Live Calls & Outbound Dialer
        </Link>
      </div>

      {error && (
        <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-[#e5e7eb] bg-white p-8 text-center text-[12.5px] text-gray-500">
          Loading call sessions...
        </div>
      ) : calls.length === 0 ? (
        <div className="rounded-xl border border-dashed border-gray-200 bg-white p-10 text-center">
          <History className="mx-auto mb-2.5 h-7 w-7 text-gray-400" />
          <p className="text-[13px] font-medium text-gray-900">No calls recorded yet</p>
          <p className="mt-1 text-[12px] text-gray-500">
            Open an AI agent and start a WebRTC Browser Sandbox Call to generate live transcripts.
          </p>
          <Link
            href="/agents"
            className="mt-4 inline-flex items-center rounded-lg bg-black px-3.5 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition"
          >
            Go to Agents
          </Link>
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
          <table className="min-w-full divide-y divide-[#e5e7eb] text-[12.5px]">
            <thead className="bg-gray-50/80 text-left text-[11px] font-semibold uppercase tracking-wide text-gray-500">
              <tr>
                <th className="px-4 py-2.5">Agent</th>
                <th className="px-4 py-2.5">Direction</th>
                <th className="px-4 py-2.5">Stage</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Duration</th>
                <th className="px-4 py-2.5">Started</th>
                <th className="px-4 py-2.5 text-right">Transcript</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {calls.map((call) => {
                const badgeClass =
                  CALL_STATUS_BADGE[call.status] ?? "bg-gray-100 text-gray-700 border-[#e5e7eb]";
                return (
                  <tr key={call.id} className="hover:bg-gray-50/60 transition">
                    <td className="px-4 py-3">
                      <Link
                        href={`/calls/${call.id}`}
                        className="font-semibold text-gray-900 hover:underline"
                      >
                        {agentsMap[call.agent_id] ?? call.agent_id.slice(0, 8)}
                      </Link>
                      {(call.from_number || call.to_number) && (
                        <p className="mt-0.5 text-[11.5px] font-mono text-gray-500">
                          {call.from_number ?? "-"} {"->"} {call.to_number ?? "-"}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-[12px] text-gray-600">{call.direction}</td>
                    <td className="px-4 py-3 text-[12px] font-mono font-medium text-gray-800">
                      {call.current_stage}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium ${badgeClass}`}
                      >
                        {call.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-[12px] font-mono text-gray-600">{call.duration_seconds}s</td>
                    <td className="px-4 py-3 text-[12px] text-gray-500">
                      {new Date(call.started_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        href={`/calls/${call.id}`}
                        className="inline-flex items-center rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition"
                      >
                        Inspect
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          {meta && meta.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-[#e5e7eb] px-4 py-2.5 text-[12px] text-gray-600">
              <span>
                Page {meta.page} of {meta.total_pages} ({meta.total} calls)
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={meta.page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="inline-flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 hover:bg-gray-50 disabled:opacity-50 cursor-pointer"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Prev
                </button>
                <button
                  type="button"
                  disabled={meta.page >= meta.total_pages}
                  onClick={() => setPage((p) => p + 1)}
                  className="inline-flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 hover:bg-gray-50 disabled:opacity-50 cursor-pointer"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </AppShell>
  );
}
