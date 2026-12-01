"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import dynamic from "next/dynamic";
import {
  Headphones,
  PhoneForwarded,
  PhoneOff,
  PhoneOutgoing,
  Radio,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { apiFetch, ApiError, buildWsUrl, getActiveToken } from "@/lib/api";
import type {
  Agent,
  CallSession,
  CallTransferResponse,
  Lead,
  OutboundCallResponse,
  PaginatedResponse,
  TelephonyTrunk,
  TranscriptSegment,
} from "@/lib/types";

const SupervisorLiveKitPanel = dynamic(
  () => import("@/components/SupervisorLiveKitPanel").then((m) => m.SupervisorLiveKitPanel),
  { ssr: false }
);

export default function LiveCallsPage() {
  const [activeCalls, setActiveCalls] = useState<CallSession[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [trunks, setTrunks] = useState<TelephonyTrunk[]>([]);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [selectedCallId, setSelectedCallId] = useState<string | null>(null);

  // Live stream state for selected call
  const [callStatus, setCallStatus] = useState<string>("");
  const [currentStage, setCurrentStage] = useState<string>("");
  const [segments, setSegments] = useState<TranscriptSegment[]>([]);
  const [operatorSession, setOperatorSession] = useState<{
    token: string;
    url: string;
    roomName: string;
  } | null>(null);

  // Outbound dial form
  const [dialAgentId, setDialAgentId] = useState("");
  const [dialTrunkId, setDialTrunkId] = useState("");
  const [dialLeadId, setDialLeadId] = useState("");
  const [dialNumber, setDialNumber] = useState("");
  const [dialCallType, setDialCallType] = useState<
    "promotional_140" | "transactional_160" | "internal_test"
  >("promotional_140");
  const [bypassHours, setBypassHours] = useState(false);
  const [dialing, setDialing] = useState(false);
  const [filterByAgent, setFilterByAgent] = useState(false);

  // Transfer / Handoff form
  const [coldTarget, setColdTarget] = useState("");
  const [handoffReason, setHandoffReason] = useState("Escalated to sales specialist");
  const [actionBusy, setActionBusy] = useState(false);
  const [deletingCallId, setDeletingCallId] = useState<string | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);

  const loadMetadataAndCalls = useCallback(async () => {
    try {
      const [callsRes, agentsRes, trunksRes, leadsRes] = await Promise.all([
        apiFetch<CallSession[]>("/calls/live"),
        apiFetch<PaginatedResponse<Agent>>("/agents?page_size=100"),
        apiFetch<PaginatedResponse<TelephonyTrunk>>("/telephony/trunks?page_size=100"),
        apiFetch<PaginatedResponse<Lead>>("/leads?page_size=100"),
      ]);
      setActiveCalls(callsRes);
      setAgents(agentsRes.items);
      setTrunks(trunksRes.items);
      setLeads(leadsRes.items);

      setDialAgentId((prev) => prev || agentsRes.items[0]?.id || "");
      setDialTrunkId((prev) => prev || trunksRes.items[0]?.id || "");
      setSelectedCallId((prev) => {
        if (prev && callsRes.some((c) => c.id === prev)) return prev;
        return callsRes[0]?.id ?? null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load live calls monitor");
    }
  }, []);

  useEffect(() => {
    void loadMetadataAndCalls();
    const timer = setInterval(() => {
      void loadMetadataAndCalls();
    }, 5000);
    return () => clearInterval(timer);
  }, [loadMetadataAndCalls]);

  useEffect(() => {
    let active = true;
    wsRef.current?.close();
    wsRef.current = null;
    if (!selectedCallId) {
      setSegments([]);
      setCallStatus("");
      setCurrentStage("");
      return;
    }

    (async () => {
      const token = await getActiveToken();
      if (!active) return;
      const ws = new WebSocket(buildWsUrl(`/ws/calls/${selectedCallId}`, token));
      wsRef.current = ws;
      ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data as string) as {
          type: string;
          status?: string;
          current_stage?: string;
          segments?: TranscriptSegment[];
          segment?: TranscriptSegment;
          reason?: string;
        };
        if (msg.type === "snapshot") {
          if (msg.status) setCallStatus(msg.status);
          if (msg.current_stage) setCurrentStage(msg.current_stage);
          if (msg.segments) setSegments(msg.segments);
        } else if (msg.type === "call_state") {
          if (msg.status) setCallStatus(msg.status);
          if (msg.current_stage) setCurrentStage(msg.current_stage);
        } else if (msg.type === "transcript_segment" && msg.segment) {
          setSegments((prev) =>
            prev.some((s) => s.id === msg.segment!.id) ? prev : [...prev, msg.segment!]
          );
        } else if (msg.type === "compliance_opt_out") {
          setNotice(`Caller opted out via ${msg.reason ?? "opt_out"}; number suppressed.`);
        }
      } catch {
        // ignore malformed websocket event
      }
    };
  })();

    return () => {
      active = false;
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [selectedCallId]);

  async function handleOutboundDial(e: React.FormEvent) {
    e.preventDefault();
    setDialing(true);
    setError(null);
    setNotice(null);
    try {
      const created = await apiFetch<OutboundCallResponse>("/calls/outbound", {
        method: "POST",
        body: JSON.stringify({
          agent_id: dialAgentId,
          telephony_trunk_id: dialTrunkId || null,
          lead_id: dialLeadId || null,
          to_number: dialLeadId ? null : dialNumber.trim() || null,
          call_type: dialCallType,
          bypass_calling_hours: dialCallType === "internal_test" ? bypassHours : false,
          record_call: true,
        }),
      });
      setNotice(
        `Outbound SIP call dispatched to ${created.to_number} (Room: ${created.room_name}).`
      );
      setSelectedCallId(created.call_session_id);
      await loadMetadataAndCalls();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to initiate compliant outbound call"
      );
    } finally {
      setDialing(false);
    }
  }

  async function handleColdTransfer() {
    if (!selectedCallId || !coldTarget.trim()) return;
    setActionBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<CallTransferResponse>(`/calls/${selectedCallId}/transfer`, {
        method: "POST",
        body: JSON.stringify({
          mode: "cold_sip",
          target_phone_or_sip_uri: coldTarget.trim(),
          reason: handoffReason.trim() || "Operator cold SIP transfer",
        }),
      });
      setNotice(`Cold SIP transfer initiated to ${res.transfer_target}.`);
      await loadMetadataAndCalls();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cold SIP transfer failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function handleWarmOperatorJoin() {
    if (!selectedCallId) return;
    setActionBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiFetch<CallTransferResponse>(`/calls/${selectedCallId}/transfer`, {
        method: "POST",
        body: JSON.stringify({
          mode: "warm_operator",
          reason: handoffReason.trim() || "Supervisor warm takeover",
        }),
      });
      if (res.operator_token && res.livekit_url) {
        setOperatorSession({
          token: res.operator_token,
          url: res.livekit_url,
          roomName: res.room_name,
        });
        setNotice("Joined active room via WebRTC for warm supervisor handoff.");
      }
      await loadMetadataAndCalls();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Warm operator join failed");
    } finally {
      setActionBusy(false);
    }
  }

  async function handleTerminate() {
    if (!selectedCallId) return;
    setActionBusy(true);
    setError(null);
    try {
      await apiFetch(`/calls/${selectedCallId}/terminate`, { method: "POST" });
      setOperatorSession(null);
      setNotice("Call terminated gracefully.");
      await loadMetadataAndCalls();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to terminate call");
    } finally {
      setActionBusy(false);
    }
  }

  async function handleDeleteSession(call: CallSession) {
    setDeletingCallId(call.id);
    setError(null);
    try {
      await apiFetch(`/calls/${call.id}`, { method: "DELETE" });
      setActiveCalls((prev) => {
        const remaining = prev.filter((item) => item.id !== call.id);
        if (selectedCallId === call.id) {
          setSelectedCallId(remaining[0]?.id ?? null);
          setOperatorSession(null);
        }
        return remaining;
      });
      setNotice("Session deleted.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete session");
    } finally {
      setDeletingCallId(null);
    }
  }

  const selectedCall = activeCalls.find((c) => c.id === selectedCallId) ?? null;

  return (
    <AppShell
      title="Live Calls & Human Handoff"
      subtitle="Monitor real-time SIP/WebRTC conversations, place compliant outbound calls, and trigger Cold or Warm transfers"
      actions={
        <button
          type="button"
          onClick={() => void loadMetadataAndCalls()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition cursor-pointer"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      }
    >
      {error && (
        <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}
      {notice && (
        <div className="mb-4 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[12.5px] text-emerald-700">
          {notice}
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:h-[calc(100vh-7.75rem)] xl:grid-cols-[270px_220px_minmax(0,1fr)] 2xl:grid-cols-[290px_240px_minmax(0,1fr)] xl:items-stretch">
        <div className="min-w-0 rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-2xs xl:overflow-y-auto overscroll-contain">
          <div className="mb-3.5 flex items-center gap-2">
            <PhoneOutgoing className="h-4 w-4 text-gray-700" />
            <h2 className="text-[13px] font-semibold text-gray-900">
              Place Compliant Outbound Call
            </h2>
          </div>

          <form onSubmit={handleOutboundDial} className="space-y-3">
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-gray-700">AI Agent</label>
              <select
                required
                value={dialAgentId}
                onChange={(e) => setDialAgentId(e.target.value)}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
              >
                <option value="">Select agent...</option>
                {agents.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} ({a.status})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                SIP Trunk (Twilio / BYOC)
              </label>
              <select
                required
                value={dialTrunkId}
                onChange={(e) => setDialTrunkId(e.target.value)}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
              >
                <option value="">Select SIP trunk...</option>
                {trunks.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} ({t.caller_id})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                Target Lead (Agent-Scoped)
              </label>
              <select
                value={dialLeadId}
                onChange={(e) => setDialLeadId(e.target.value)}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
              >
                <option value="">Dial raw E.164 phone below</option>
                {leads
                  .filter((l) => !l.assigned_agent_id || l.assigned_agent_id === dialAgentId)
                  .map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.full_name} ({l.phone_e164}){l.assigned_agent_id ? " [Assigned]" : ""}
                    </option>
                  ))}
              </select>
            </div>

            {!dialLeadId && (
              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                  Destination Number (E.164)
                </label>
                <input
                  required={!dialLeadId}
                  type="text"
                  value={dialNumber}
                  onChange={(e) => setDialNumber(e.target.value)}
                  placeholder="+919876543210"
                  className="w-full rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] font-mono focus:border-gray-400 focus:outline-none"
                />
              </div>
            )}

            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-gray-700">
                Call Compliance Category
              </label>
              <select
                value={dialCallType}
                onChange={(e) => setDialCallType(e.target.value as typeof dialCallType)}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none"
              >
                <option value="promotional_140">Promotional (TRAI 140 + Consent)</option>
                <option value="transactional_160">Transactional (TRAI 160 + Consent)</option>
                <option value="internal_test">Internal Test Call</option>
              </select>
            </div>

            {dialCallType === "internal_test" && (
              <label className="flex items-center gap-2 text-[12px] text-gray-700">
                <input
                  type="checkbox"
                  checked={bypassHours}
                  onChange={(e) => setBypassHours(e.target.checked)}
                  className="rounded border-gray-300"
                />
                Allow outside default 09:00-21:00 window (DND still enforced)
              </label>
            )}

            <button
              type="submit"
              disabled={dialing || !dialAgentId || !dialTrunkId}
              className="w-full rounded-lg bg-black px-4 py-2 text-[12px] font-medium text-white hover:bg-gray-800 shadow-2xs transition cursor-pointer disabled:opacity-50"
            >
              {dialing ? "Checking Compliance & Dialing..." : "Dial Outbound SIP Call"}
            </button>
          </form>
        </div>

        <div className="min-w-0 flex flex-col overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs max-h-[420px] xl:h-full xl:max-h-none">
          <div className="shrink-0 flex flex-wrap items-center justify-between gap-2 border-b border-[#e5e7eb] px-3.5 py-2.5">
            <div className="flex items-center gap-1.5 min-w-0">
              <Radio className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
              <h2 className="truncate text-[12.5px] font-semibold text-gray-900">
                Sessions ({activeCalls.length})
              </h2>
            </div>
            <label className="flex items-center gap-1.5 text-[11px] text-gray-600 cursor-pointer">
              <input
                type="checkbox"
                checked={filterByAgent}
                onChange={(e) => setFilterByAgent(e.target.checked)}
                className="rounded border-gray-300"
              />
              Agent only
            </label>
          </div>

          {(() => {
            const displayed = filterByAgent && dialAgentId
              ? activeCalls.filter((c) => c.agent_id === dialAgentId)
              : activeCalls;
            if (displayed.length === 0) {
              return (
                <p className="p-5 text-center text-[12px] text-gray-500">
                  {filterByAgent ? "No active calls for this agent." : "No active calls right now."}
                </p>
              );
            }
            return (
              <div className="flex-1 divide-y divide-gray-100 overflow-y-auto overscroll-contain">
                {displayed.map((call) => {
                  const selected = call.id === selectedCallId;
                  const isDeleting = deletingCallId === call.id;
                  return (
                    <div
                      key={call.id}
                      className={`group relative flex items-center transition-colors ${
                        selected ? "bg-[#e5e7eb]" : "hover:bg-gray-50"
                      }`}
                    >
                      <button
                        type="button"
                        aria-pressed={selected}
                        onClick={() => setSelectedCallId(call.id)}
                        className="min-h-[44px] min-w-0 flex-1 px-3.5 py-2.5 text-left cursor-pointer"
                      >
                        <div className="flex items-center justify-between gap-1.5 text-[11.5px] font-medium text-gray-900">
                          <span className="min-w-0 flex-1 truncate">
                            {call.direction} · {call.to_number ?? call.from_number ?? call.livekit_room_name}
                          </span>
                          <span className="shrink-0 rounded border border-[#e5e7eb] bg-white px-1.5 py-0.5 text-[10px] font-mono text-gray-700">
                            {call.status}
                          </span>
                        </div>
                        <p className="mt-0.5 truncate text-[10.5px] text-gray-500">
                          {call.current_stage} · {new Date(call.started_at).toLocaleTimeString()}
                        </p>
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete session ${call.id.slice(0, 8)}`}
                        title="Delete session"
                        disabled={isDeleting}
                        onClick={() => void handleDeleteSession(call)}
                        className={`mr-2 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-gray-400 hover:bg-rose-50 hover:text-rose-600 focus:opacity-100 transition cursor-pointer disabled:opacity-50 ${
                          isDeleting
                            ? "opacity-100"
                            : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
                        }`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  );
                })}
              </div>
            );
          })()}
        </div>

        <div className="min-w-0 md:col-span-2 xl:col-span-1 flex flex-col overflow-hidden rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs xl:h-full">
          {!selectedCall ? (
            <div className="flex flex-1 items-center justify-center py-16 text-center text-[12.5px] text-gray-500">
              Select an active call or initiate an outbound PSTN call to inspect real-time
              transcripts and supervisor handoff controls.
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col gap-4">
              <div className="shrink-0 flex flex-wrap items-center justify-between gap-3 border-b border-[#e5e7eb] pb-3.5">
                <div className="min-w-0">
                  <h2 className="truncate text-[14px] font-semibold text-gray-900">
                    Session {selectedCall.id.slice(0, 8)} ({selectedCall.direction})
                  </h2>
                  <p className="truncate text-[11.5px] text-gray-500">
                    Room: {selectedCall.livekit_room_name} · Status:{" "}
                    {callStatus || selectedCall.status} · Stage:{" "}
                    {currentStage || selectedCall.current_stage}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={handleWarmOperatorJoin}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-[12px] font-medium text-white hover:bg-emerald-700 shadow-2xs transition cursor-pointer disabled:opacity-50"
                  >
                    <Headphones className="h-3.5 w-3.5" />
                    Warm Supervisor Join
                  </button>
                  <button
                    type="button"
                    disabled={actionBusy}
                    onClick={handleTerminate}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-[12px] font-medium text-white hover:bg-rose-700 shadow-2xs transition cursor-pointer disabled:opacity-50"
                  >
                    <PhoneOff className="h-3.5 w-3.5" />
                    Terminate
                  </button>
                </div>
              </div>

              <div className="shrink-0 flex flex-wrap items-center gap-2 rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3">
                <input
                  type="text"
                  value={coldTarget}
                  onChange={(e) => setColdTarget(e.target.value)}
                  placeholder="Cold SIP target (+91... or sip:desk@pbx)"
                  className="min-w-0 flex-1 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none sm:min-w-[180px]"
                />
                <input
                  type="text"
                  value={handoffReason}
                  onChange={(e) => setHandoffReason(e.target.value)}
                  placeholder="Transfer note"
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-[12px] focus:border-gray-400 focus:outline-none sm:w-44"
                />
                <button
                  type="button"
                  disabled={actionBusy || !coldTarget.trim()}
                  onClick={handleColdTransfer}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition cursor-pointer disabled:opacity-50"
                >
                  <PhoneForwarded className="h-3.5 w-3.5" />
                  Cold SIP Transfer
                </button>
              </div>

              {operatorSession && (
                <div className="shrink-0">
                  <SupervisorLiveKitPanel
                    session={operatorSession}
                    callId={selectedCall.id}
                    onDisconnected={() => setOperatorSession(null)}
                  />
                </div>
              )}

              <div className="flex min-h-0 flex-1 flex-col">
                <h3 className="shrink-0 mb-2 text-[11px] font-semibold uppercase tracking-wide text-gray-500">
                  Real-Time Transcript
                </h3>
                <div className="min-h-72 flex-1 space-y-2 overflow-y-auto overscroll-contain rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-4">
                  {segments.length === 0 ? (
                    <p className="text-[12px] text-gray-500">
                      Waiting for speech segments over WebSocket...
                    </p>
                  ) : (
                    segments.map((seg) => (
                      <div
                        key={seg.id}
                        className={`rounded-lg border px-3 py-2 text-[12px] ${
                          seg.speaker === "customer"
                            ? "border-[#e5e7eb] bg-white"
                            : seg.speaker === "system"
                              ? "border-amber-200 bg-amber-50"
                              : "border-blue-200 bg-blue-50/70"
                        }`}
                      >
                        <div className="flex justify-between text-[11px] font-semibold uppercase text-gray-500">
                          <span>{seg.speaker}</span>
                          <span>{new Date(seg.created_at).toLocaleTimeString()}</span>
                        </div>
                        <p className="mt-1 text-[13px] text-gray-800">{seg.text}</p>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </AppShell>
  );
}
