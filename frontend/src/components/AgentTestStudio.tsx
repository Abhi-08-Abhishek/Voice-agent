"use client";

import dynamic from "next/dynamic";

const SandboxCallPanel = dynamic(
  () => import("@/components/SandboxCallPanel").then((mod) => mod.SandboxCallPanel),
  {
    ssr: false,
    loading: () => (
      <div className="rounded-xl border border-[#e5e7eb] bg-white p-6 animate-pulse">
        <div className="h-5 w-44 bg-gray-200 rounded mb-2" />
        <div className="h-3 w-64 bg-gray-100 rounded" />
      </div>
    ),
  },
);

export function AgentTestStudio({
  agentId,
  agentName,
  supportedLanguages,
}: {
  agentId: string;
  agentName: string;
  supportedLanguages: string[];
}) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between px-1 py-0.5">
        <span className="text-[12.5px] font-semibold text-gray-900">Test Agent Before Deploy</span>
        <span className="text-[11px] text-gray-500">Chat &amp; Voice in one session</span>
      </div>
      <SandboxCallPanel
        agentId={agentId}
        agentName={agentName}
        supportedLanguages={supportedLanguages}
      />
    </div>
  );
}
