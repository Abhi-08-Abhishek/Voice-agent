"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Bot, ChevronLeft, ChevronRight, Plus, Search } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type { Agent, PaginatedResponse, PaginationMeta } from "@/lib/types";

const STATUS_BADGE: Record<Agent["status"], string> = {
  active: "bg-emerald-50 text-emerald-700 border-emerald-200",
  draft: "bg-amber-50 text-amber-700 border-amber-200",
  paused: "bg-gray-100 text-gray-700 border-[#e5e7eb]",
  archived: "bg-gray-100 text-gray-500 border-[#e5e7eb]",
};

export default function AgentsListPage() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [meta, setMeta] = useState<PaginationMeta | null>(null);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAgents = useCallback(async (targetPage: number, q: string, status: string) => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        page: String(targetPage),
        page_size: "20",
      });
      if (q.trim()) params.set("search", q.trim());
      if (status) params.set("status", status);

      const res = await apiFetch<PaginatedResponse<Agent>>(`/agents?${params.toString()}`);
      setAgents(res.items);
      setMeta(res.meta);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load agents");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadAgents(page, search, statusFilter);
    }, 200);
    return () => clearTimeout(timer);
  }, [page, search, statusFilter, loadAgents]);

  return (
    <AppShell
      title="AI Voice Agents"
      subtitle="Create, configure, version, and test sales voice agents in your browser"
      actions={
        <Link
          href="/agents/new"
          className="inline-flex items-center gap-1.5 rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition"
        >
          <Plus className="h-3.5 w-3.5" />
          New Voice Agent
        </Link>
      }
    >
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setPage(1);
              setSearch(e.target.value);
            }}
            placeholder="Search agents by name..."
            className="w-full rounded-lg border border-gray-200 bg-white py-1.5 pl-9 pr-3 text-[12.5px] text-gray-900 focus:border-gray-400 focus:outline-none"
          />
        </div>

        <select
          value={statusFilter}
          onChange={(e) => {
            setPage(1);
            setStatusFilter(e.target.value);
          }}
          className="rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] text-gray-700 focus:border-gray-400 focus:outline-none"
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="draft">Draft</option>
          <option value="paused">Paused</option>
          <option value="archived">Archived</option>
        </select>
      </div>

      {error && (
        <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-[#e5e7eb] bg-white p-8 text-center text-[12.5px] text-gray-500">
          Loading voice agents...
        </div>
      ) : agents.length === 0 ? (
        <div className="rounded-xl border border-dashed border-gray-200 bg-white p-10 text-center">
          <Bot className="mx-auto mb-2.5 h-7 w-7 text-gray-400" />
          <p className="text-[13px] font-medium text-gray-900">No voice agents found</p>
          <p className="mt-1 text-[12px] text-gray-500">
            Create your first AI sales agent to configure prompts, voice providers, and test via WebRTC.
          </p>
          <Link
            href="/agents/new"
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition"
          >
            <Plus className="h-3.5 w-3.5" />
            Create Agent
          </Link>
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
          <table className="min-w-full divide-y divide-[#e5e7eb] text-[12.5px]">
            <thead className="bg-gray-50/80 text-left text-[11px] font-semibold uppercase tracking-wide text-gray-500">
              <tr>
                <th className="px-4 py-2.5">Agent</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Voice Stack</th>
                <th className="px-4 py-2.5">Languages</th>
                <th className="px-4 py-2.5">Updated</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {agents.map((agent) => {
                const ver = agent.active_version;
                return (
                  <tr key={agent.id} className="hover:bg-gray-50/60 transition">
                    <td className="px-4 py-3">
                      <Link
                        href={`/agents/${agent.id}`}
                        className="font-semibold text-gray-900 hover:underline"
                      >
                        {agent.name}
                      </Link>
                      {agent.description && (
                        <p className="mt-0.5 line-clamp-1 text-[11.5px] text-gray-500">
                          {agent.description}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-medium capitalize ${STATUS_BADGE[agent.status]}`}
                      >
                        {agent.status}
                      </span>
                      {ver && (
                        <span className="ml-2 text-[11px] font-mono text-gray-400">v{ver.version_number}</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-[11.5px] font-mono text-gray-600">
                      {ver ? (
                        <span>
                          {ver.stt_provider_key} / {ver.llm_model} / {ver.tts_provider_key}
                        </span>
                      ) : (
                        <span className="text-gray-400">Unconfigured</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-[12px] text-gray-600">
                      {ver ? ver.supported_languages.join(", ") : "-"}
                    </td>
                    <td className="px-4 py-3 text-[12px] text-gray-500">
                      {new Date(agent.updated_at).toLocaleDateString()}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        href={`/agents/${agent.id}`}
                        className="inline-flex items-center rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition"
                      >
                        Open & Test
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
                Page {meta.page} of {meta.total_pages} ({meta.total} agents)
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
