"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { AppShell } from "@/components/AppShell";
import { useAuth } from "@/components/AuthProvider";
import { apiFetch } from "@/lib/api";

interface PendingAction {
  id: string;
  call_session_id: string;
  tool_name: string;
  provider_type: string;
  arguments_json: Record<string, unknown>;
  status: string;
  result_json: Record<string, unknown>;
  executed_at: string;
}

export default function ApprovalsPage() {
  const { user } = useAuth();
  const permitted = !!user && ["owner", "admin", "operator"].includes(user.role);
  const [actions, setActions] = useState<PendingAction[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    if (!permitted) return;
    try {
      setActions(await apiFetch<PendingAction[]>("/tool-executions/pending"));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load pending actions.");
    } finally {
      setLoading(false);
    }
  }, [permitted]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => { void load(); }, 10000);
    return () => clearInterval(timer);
  }, [load]);

  async function decide(id: string, approve: boolean) {
    setBusy(id);
    setNotice(null);
    try {
      const result = await apiFetch<PendingAction>(`/tool-executions/${id}/decision`, {
        method: "POST", body: JSON.stringify({ approve }),
      });
      setNotice(`${result.tool_name}: ${result.status}${result.result_json.error ? ` — ${String(result.result_json.error)}` : ""}`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to submit this decision.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <AppShell title="Action approvals" subtitle="Review the exact action before allowing it to run.">
      {!permitted ? <p>You do not have permission to approve actions.</p> : (
        <div className="mx-auto max-w-4xl space-y-4">
          {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
          {notice && <p role="status" className="rounded-lg bg-blue-50 p-3 text-sm text-blue-900">{notice}</p>}
          {loading ? <p>Loading pending actions…</p> : actions.length === 0 && <p className="text-sm text-gray-600">No actions need approval.</p>}
          {actions.map((action) => (
            <article key={action.id} className="rounded-xl border border-gray-200 bg-white p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-semibold">{action.tool_name}</h2>
                <Link href={`/calls/${action.call_session_id}`} className="text-sm text-blue-700 underline">View conversation</Link>
              </div>
              <p className="mt-1 text-xs text-gray-500">{action.provider_type} · {new Date(action.executed_at).toLocaleString()}</p>
              <pre className="my-4 overflow-auto whitespace-pre-wrap rounded-lg bg-gray-50 p-3 text-xs">{JSON.stringify(action.arguments_json, null, 2)}</pre>
              <div className="flex gap-3">
                <button disabled={busy !== null} onClick={() => { void decide(action.id, true); }} className="rounded-lg bg-gray-900 px-4 py-2 text-sm text-white disabled:opacity-50">{busy === action.id ? "Submitting…" : "Approve and execute"}</button>
                <button disabled={busy !== null} onClick={() => { void decide(action.id, false); }} className="rounded-lg border border-gray-300 px-4 py-2 text-sm disabled:opacity-50">Reject</button>
              </div>
            </article>
          ))}
        </div>
      )}
    </AppShell>
  );
}
