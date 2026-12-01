"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, CheckCircle2, History, RotateCcw, Trash2 } from "lucide-react";
import { AgentCapabilitiesPanel } from "@/components/AgentCapabilitiesPanel";
import { AgentForm } from "@/components/AgentForm";
import { AgentTestStudio } from "@/components/AgentTestStudio";
import { AgentWidgetPanel } from "@/components/AgentWidgetPanel";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/api";
import type {
  Agent,
  AgentVersion,
  AgentVersionConfig,
  PaginatedResponse,
  ProviderConfig,
} from "@/lib/types";

type WorkspaceTab = "settings" | "capabilities" | "widget";

export default function AgentDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const agentId = params.id;

  const [agent, setAgent] = useState<Agent | null>(null);
  const [versions, setVersions] = useState<AgentVersion[]>([]);
  const [providers, setProviders] = useState<ProviderConfig[]>([]);
  const [workspaceTab, setWorkspaceTab] = useState<WorkspaceTab>("settings");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [publishingId, setPublishingId] = useState<string | null>(null);
  const [deletingVersionId, setDeletingVersionId] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const loadAgent = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [agentData, versionList, providersRes] = await Promise.all([
        apiFetch<Agent>(`/agents/${agentId}`),
        apiFetch<AgentVersion[]>(`/agents/${agentId}/versions`),
        apiFetch<PaginatedResponse<ProviderConfig>>("/providers?page_size=100").catch(() => ({
          items: [] as ProviderConfig[],
        })),
      ]);
      setAgent(agentData);
      setVersions(versionList);
      setProviders(providersRes.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load voice agent");
    } finally {
      setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    void loadAgent();
  }, [loadAgent]);

  async function handleUpdate(payload: {
    name: string;
    description: string | null;
    status: "draft" | "active" | "paused" | "archived";
    config: AgentVersionConfig;
  }) {
    setNotice(null);
    const updated = await apiFetch<Agent>(`/agents/${agentId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    const versionList = await apiFetch<AgentVersion[]>(`/agents/${agentId}/versions`);
    setAgent(updated);
    setVersions(versionList);
    setNotice(
      `Saved changes${updated.active_version ? ` (active: v${updated.active_version.version_number})` : ""}.`,
    );
  }

  async function handlePublishVersion(versionId: string) {
    setPublishingId(versionId);
    setError(null);
    setNotice(null);
    try {
      const updated = await apiFetch<Agent>(`/agents/${agentId}/publish/${versionId}`, {
        method: "POST",
      });
      const versionList = await apiFetch<AgentVersion[]>(`/agents/${agentId}/versions`);
      setAgent(updated);
      setVersions(versionList);
      setNotice(
        `Switched active version${updated.active_version ? ` to v${updated.active_version.version_number}` : ""}.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch version");
    } finally {
      setPublishingId(null);
    }
  }

  async function handleDeleteVersion(versionId: string, versionNumber: number) {
    if (!window.confirm(`Are you sure you want to delete version v${versionNumber}?`)) {
      return;
    }
    setDeletingVersionId(versionId);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<{ message: string }>(
        `/agents/${agentId}/versions/${versionId}`,
        { method: "DELETE" },
      );
      const versionList = await apiFetch<AgentVersion[]>(`/agents/${agentId}/versions`);
      setVersions(versionList);
      setNotice(res.message || `Version v${versionNumber} deleted successfully.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete version");
    } finally {
      setDeletingVersionId(null);
    }
  }

  async function handleDelete() {
    setDeleting(true);
    setError(null);
    try {
      await apiFetch(`/agents/${agentId}`, { method: "DELETE" });
      router.push("/agents");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete agent");
      setDeleting(false);
    }
  }

  return (
    <AppShell
      title={agent ? agent.name : "Voice Agent"}
      subtitle={
        agent?.active_version
          ? `Active version v${agent.active_version.version_number} · ${agent.active_version.engine_mode}`
          : "Configure prompts, voice providers, and test live in browser"
      }
      actions={
        <Link
          href="/agents"
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          All Agents
        </Link>
      }
    >
      {error && (
        <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}

      {notice && (
        <div className="mb-5 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[12.5px] text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-[#e5e7eb] bg-white p-8 text-center text-[12.5px] text-gray-500">
          Loading agent configuration...
        </div>
      ) : !agent ? (
        <div className="rounded-xl border border-[#e5e7eb] bg-white p-8 text-center text-[12.5px] text-gray-500">
          Agent not found.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
          <div className="space-y-3 lg:col-span-2">
            <div
              role="tablist"
              aria-label="Agent workspace sections"
              className="flex flex-wrap items-center gap-1 rounded-lg bg-gray-100 p-0.5 text-[12px] font-medium w-fit"
            >
              {(
                [
                  { id: "settings", label: "Agent Settings" },
                  { id: "capabilities", label: "Knowledge & Tools" },
                  { id: "widget", label: "Website Widget" },
                ] as const
              ).map((tabItem) => {
                const isSelected = workspaceTab === tabItem.id;
                return (
                  <button
                    key={tabItem.id}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    onClick={() => setWorkspaceTab(tabItem.id)}
                    className={`rounded-md px-3 py-1 transition cursor-pointer ${
                      isSelected
                        ? "bg-white text-gray-900 shadow-2xs font-semibold"
                        : "text-gray-600 hover:text-gray-900"
                    }`}
                  >
                    {tabItem.label}
                  </button>
                );
              })}
            </div>

            <div className={workspaceTab === "settings" ? "block" : "hidden"}>
              <AgentForm
                key={agent.active_version_id ?? agent.updated_at}
                initialName={agent.name}
                initialDescription={agent.description ?? ""}
                initialStatus={agent.status}
                initialConfig={agent.active_version ?? undefined}
                initialProviders={providers}
                submitLabel="Save New Version"
                onSubmit={handleUpdate}
              />
            </div>
            <div className={workspaceTab === "capabilities" ? "[&>div]:mt-0" : "hidden"}>
              <AgentCapabilitiesPanel agentId={agent.id} initialProviders={providers} />
            </div>
            <div className={workspaceTab === "widget" ? "[&>div]:mt-0" : "hidden"}>
              <AgentWidgetPanel agentId={agent.id} agentName={agent.name} />
            </div>
          </div>

          <div className="space-y-5">
            <AgentTestStudio
              agentId={agent.id}
              agentName={agent.name}
              supportedLanguages={agent.active_version?.supported_languages ?? ["en"]}
            />

            <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
              <div className="flex items-center gap-2 border-b border-[#e5e7eb] px-5 py-3">
                <History className="h-4 w-4 text-gray-500" />
                <h2 className="text-[13px] font-semibold text-gray-900">Version History</h2>
              </div>
              <div className="divide-y divide-gray-100 max-h-80 overflow-y-auto">
                {versions.length === 0 ? (
                  <p className="p-5 text-[12px] text-gray-500">No versions recorded.</p>
                ) : (
                  versions.map((ver) => {
                    const isActive = agent.active_version_id === ver.id;
                    return (
                      <div key={ver.id} className="flex items-start justify-between gap-3 px-5 py-3">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="text-[12px] font-semibold font-mono text-gray-900">
                              v{ver.version_number}
                            </span>
                            {isActive && (
                              <span className="rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[10.5px] font-medium text-emerald-700">
                                Active
                              </span>
                            )}
                          </div>
                          <p className="mt-0.5 truncate text-[11.5px] font-mono text-gray-500">
                            {ver.stt_provider_key} / {ver.llm_model} / {ver.tts_provider_key}
                          </p>
                          <p className="mt-0.5 text-[11px] text-gray-400">
                            {new Date(ver.created_at).toLocaleString()}
                          </p>
                        </div>

                        {!isActive && (
                          <div className="flex shrink-0 items-center gap-1.5">
                            <button
                              type="button"
                              disabled={publishingId === ver.id || deletingVersionId === ver.id}
                              onClick={() => handlePublishVersion(ver.id)}
                              className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11.5px] font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50 cursor-pointer"
                              title="Set as active version"
                            >
                              <RotateCcw className="h-3 w-3" />
                              {publishingId === ver.id ? "Applying..." : "Activate"}
                            </button>
                            <button
                              type="button"
                              disabled={publishingId === ver.id || deletingVersionId === ver.id}
                              onClick={() => handleDeleteVersion(ver.id, ver.version_number)}
                              className="inline-flex shrink-0 items-center justify-center rounded-md border border-rose-200 bg-white p-1 text-gray-400 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-50 transition-colors cursor-pointer"
                              title={`Delete version v${ver.version_number}`}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </div>

            <div className="rounded-xl border border-rose-200 bg-white p-5 shadow-2xs">
              <h3 className="text-[13px] font-semibold text-rose-700">Danger Zone</h3>
              <p className="mt-1 text-[12px] text-gray-600">
                Permanently remove this agent and its configuration versions.
              </p>
              {!confirmDelete ? (
                <button
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                  className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-[12px] font-medium text-rose-700 hover:bg-rose-100 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete Agent
                </button>
              ) : (
                <div className="mt-3 flex items-center gap-2">
                  <button
                    type="button"
                    disabled={deleting}
                    onClick={handleDelete}
                    className="rounded-lg bg-rose-600 px-3 py-1.5 text-[12px] font-medium text-white hover:bg-rose-700 disabled:opacity-50 cursor-pointer"
                  >
                    {deleting ? "Deleting..." : "Confirm Delete"}
                  </button>
                  <button
                    type="button"
                    disabled={deleting}
                    onClick={() => setConfirmDelete(false)}
                    className="rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-700 hover:bg-gray-50 cursor-pointer"
                  >
                    Cancel
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </AppShell>
  );
}
