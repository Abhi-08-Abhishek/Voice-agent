"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Bot, History, KeyRound, PhoneCall, Plus } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type {
  Agent,
  CallSession,
  PaginatedResponse,
  ProviderConfig,
  TelephonyTrunk,
} from "@/lib/types";

export default function OverviewPage() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [agentTotal, setAgentTotal] = useState(0);
  const [calls, setCalls] = useState<CallSession[]>([]);
  const [callTotal, setCallTotal] = useState(0);
  const [providerCount, setProviderCount] = useState(0);
  const [trunkCount, setTrunkCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const [agentsRes, callsRes, providersRes, trunksRes] = await Promise.all([
          apiFetch<PaginatedResponse<Agent>>("/agents?page_size=5"),
          apiFetch<PaginatedResponse<CallSession>>("/calls?page_size=5"),
          apiFetch<PaginatedResponse<ProviderConfig>>("/providers?page_size=1"),
          apiFetch<PaginatedResponse<TelephonyTrunk>>("/telephony/trunks?page_size=1"),
        ]);
        if (!active) return;
        setAgents(agentsRes.items);
        setAgentTotal(agentsRes.meta.total);
        setCalls(callsRes.items);
        setCallTotal(callsRes.meta.total);
        setProviderCount(providersRes.meta.total);
        setTrunkCount(trunksRes.meta.total);
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load dashboard data");
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  const stats = [
    { label: "AI Voice Agents", value: agentTotal, icon: Bot, href: "/agents" },
    { label: "Recorded Calls", value: callTotal, icon: History, href: "/calls" },
    { label: "Configured Providers", value: providerCount, icon: KeyRound, href: "/settings/providers" },
    { label: "Twilio / SIP Trunks", value: trunkCount, icon: PhoneCall, href: "/settings/trunks" },
  ];

  return (
    <AppShell
      title="Overview"
      subtitle="Live control-plane metrics pulled directly from your backend database"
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
      {error && (
        <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
        {stats.map((stat) => {
          const Icon = stat.icon;
          return (
            <Link
              key={stat.label}
              href={stat.href}
              className="rounded-xl border border-[#e5e7eb] bg-white p-4 transition-colors hover:border-gray-300 shadow-2xs"
            >
              <div className="flex items-center justify-between">
                <p className="text-[12px] font-medium text-gray-500">{stat.label}</p>
                <Icon className="h-4 w-4 text-gray-400" />
              </div>
              <p className="mt-2 text-2xl font-semibold text-gray-900">
                {loading ? "—" : stat.value}
              </p>
            </Link>
          );
        })}
      </div>

      <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
          <div className="mb-3.5 flex items-center justify-between border-b border-[#e5e7eb] pb-2.5">
            <h2 className="text-[13px] font-semibold text-gray-900">Recent AI Agents</h2>
            <Link href="/agents" className="text-[11.5px] font-medium text-gray-600 hover:text-gray-900 hover:underline">
              View all
            </Link>
          </div>
          {loading ? (
            <p className="text-[12.5px] text-gray-500">Loading agents...</p>
          ) : agents.length === 0 ? (
            <div className="rounded-lg border border-dashed border-gray-200 p-6 text-center text-[12.5px] text-gray-500">
              No voice agents created yet.{" "}
              <Link href="/agents/new" className="font-medium text-gray-900 underline">
                Create your first agent
              </Link>
            </div>
          ) : (
            <ul className="divide-y divide-gray-100">
              {agents.map((agent) => (
                <li key={agent.id} className="flex items-center justify-between py-2.5">
                  <div>
                    <Link
                      href={`/agents/${agent.id}`}
                      className="text-[13px] font-medium text-gray-900 hover:underline"
                    >
                      {agent.name}
                    </Link>
                    <p className="text-[11.5px] text-gray-500">{agent.description || agent.slug}</p>
                  </div>
                  <span className="rounded-md bg-gray-100 border border-[#e5e7eb] px-2 py-0.5 text-[11px] font-mono font-medium text-gray-700">
                    {agent.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
          <div className="mb-3.5 flex items-center justify-between border-b border-[#e5e7eb] pb-2.5">
            <h2 className="text-[13px] font-semibold text-gray-900">Recent Call Sessions</h2>
            <Link href="/calls" className="text-[11.5px] font-medium text-gray-600 hover:text-gray-900 hover:underline">
              View all
            </Link>
          </div>
          {loading ? (
            <p className="text-[12.5px] text-gray-500">Loading calls...</p>
          ) : calls.length === 0 ? (
            <div className="rounded-lg border border-dashed border-gray-200 p-6 text-center text-[12.5px] text-gray-500">
              No calls recorded yet. Open any AI Agent and run a WebRTC Browser Test Call.
            </div>
          ) : (
            <ul className="divide-y divide-gray-100">
              {calls.map((call) => (
                <li key={call.id} className="flex items-center justify-between py-2.5">
                  <div>
                    <Link
                      href={`/calls/${call.id}`}
                      className="font-mono text-[12px] font-medium text-gray-900 hover:underline"
                    >
                      {call.livekit_room_name}
                    </Link>
                    <p className="text-[11.5px] text-gray-500">
                      {call.direction} · Stage: {call.current_stage} · {call.duration_seconds}s
                    </p>
                  </div>
                  <span className="rounded-md bg-gray-100 border border-[#e5e7eb] px-2 py-0.5 text-[11px] font-mono font-medium text-gray-700">
                    {call.status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </AppShell>
  );
}
