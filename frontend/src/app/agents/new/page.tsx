"use client";

import React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { AgentForm } from "@/components/AgentForm";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type { Agent, AgentVersionConfig } from "@/lib/types";

export default function NewAgentPage() {
  const router = useRouter();

  async function handleCreate(payload: {
    name: string;
    description: string | null;
    status: "draft" | "active" | "paused" | "archived";
    config: AgentVersionConfig;
  }) {
    const created = await apiFetch<Agent>("/agents", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    router.push(`/agents/${created.id}`);
  }

  return (
    <AppShell
      title="New AI Voice Agent"
      subtitle="Configure instructions, STT/LLM/TTS providers, qualification schema, and workflow stages"
      actions={
        <Link
          href="/agents"
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Agents
        </Link>
      }
    >
      <div className="max-w-4xl">
        <AgentForm submitLabel="Create Voice Agent" onSubmit={handleCreate} />
      </div>
    </AppShell>
  );
}
