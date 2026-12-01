"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  Calendar,
  CheckCircle2,
  Clock,
  Cpu,
  ExternalLink,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  UserCheck,
} from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { LeadMemoryCard } from "@/components/LeadMemoryCard";
import { apiFetch } from "@/lib/api";
import type { CallSessionDetail } from "@/lib/types";

export default function CallDetailPage() {
  const params = useParams<{ id: string }>();
  const callId = params.id;

  const [detail, setDetail] = useState<CallSessionDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [evaluatingQa, setEvaluatingQa] = useState(false);
  const [qaError, setQaError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadDetail = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<CallSessionDetail>(`/calls/${callId}`);
      setDetail(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load call detail");
    } finally {
      setLoading(false);
    }
  }, [callId]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  async function handleEvaluateQa() {
    setEvaluatingQa(true);
    setQaError(null);
    try {
      await apiFetch(`/calls/${callId}/evaluate`, { method: "POST" });
      await loadDetail();
    } catch (err) {
      setQaError(err instanceof Error ? err.message : "QA evaluation failed");
    } finally {
      setEvaluatingQa(false);
    }
  }

  return (
    <AppShell
      title={detail ? `Call Session ${detail.id.slice(0, 8)}` : "Call Session"}
      subtitle={
        detail
          ? `${detail.direction} · Stage: ${detail.current_stage} · Status: ${detail.status}`
          : "Full transcript, qualification results, and measured telemetry"
      }
      actions={
        <Link
          href="/calls"
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1.5 text-[12px] font-medium text-gray-800 hover:bg-gray-50 shadow-2xs transition"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Calls
        </Link>
      }
    >
      {error && (
        <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-[12.5px] text-rose-700">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-[#e5e7eb] bg-white p-8 text-center text-[12.5px] text-gray-500">
          Loading call details...
        </div>
      ) : !detail ? (
        <div className="rounded-xl border border-[#e5e7eb] bg-white p-8 text-center text-[12.5px] text-gray-500">
          Call session not found.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
          <div className="lg:col-span-2 rounded-xl border border-[#e5e7eb] bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e5e7eb] px-5 py-3">
              <div className="flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-gray-500" />
                <h2 className="text-[13px] font-semibold text-gray-900">
                  Transcript ({detail.transcripts.length} turns)
                </h2>
              </div>
              <span className="truncate text-[11px] text-gray-500">Room: {detail.livekit_room_name}</span>
            </div>

            <div className="max-h-[540px] space-y-3 overflow-y-auto overscroll-contain p-5">
              {detail.transcripts.length === 0 ? (
                <p className="text-[12.5px] text-gray-500">No transcript segments persisted yet.</p>
              ) : (
                detail.transcripts.map((seg) => {
                  const isCustomer = seg.speaker === "customer";
                  const isSystem = seg.speaker === "system";
                  return (
                    <div
                      key={seg.id}
                      className={`rounded-lg border px-4 py-3 text-[13px] ${
                        isCustomer
                          ? "border-[#e5e7eb] bg-[#fbfbfc] text-gray-900"
                          : isSystem
                            ? "border-amber-200 bg-amber-50 text-amber-900"
                            : "border-blue-200 bg-blue-50/50 text-blue-950"
                      }`}
                    >
                      <div className="mb-1 flex items-center justify-between text-[11px] text-gray-500">
                        <span className="font-semibold uppercase tracking-wider">
                          {seg.speaker}
                        </span>
                        <span>
                          +{(seg.timestamp_ms / 1000).toFixed(1)}s
                          {seg.was_interrupted ? " (interrupted)" : ""}
                        </span>
                      </div>
                      <p className="whitespace-pre-wrap">{seg.text}</p>
                    </div>
                  );
                })
              )}
            </div>
          </div>

          <div className="space-y-5">
            {/* Booked Appointments Card */}
            {detail.appointments && detail.appointments.length > 0 && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-5 shadow-2xs">
                <div className="mb-3 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Calendar className="h-4 w-4 text-emerald-600" />
                    <h3 className="text-[13px] font-semibold text-emerald-950">
                      Appointments Booked ({detail.appointments.length})
                    </h3>
                  </div>
                  <span className="rounded bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800 uppercase">
                    Confirmed
                  </span>
                </div>
                <div className="space-y-3">
                  {detail.appointments.map((appt) => (
                    <div
                      key={appt.id}
                      className="rounded-lg border border-emerald-200 bg-white p-3 text-xs shadow-2xs"
                    >
                      <p className="font-semibold text-gray-900">{appt.meeting_title}</p>
                      <p className="mt-1 text-gray-600">
                        {new Date(appt.scheduled_start).toLocaleString("en-US", {
                          dateStyle: "medium",
                          timeStyle: "short",
                        })}
                      </p>
                      {appt.attendee_name && (
                        <p className="mt-0.5 text-gray-500">Attendee: {appt.attendee_name}</p>
                      )}
                      {appt.meeting_url && (
                        <a
                          href={appt.meeting_url}
                          target="_blank"
                          rel="noreferrer"
                          className="mt-2 inline-flex items-center gap-1 font-medium text-emerald-700 hover:underline"
                        >
                          Join Google Meet <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Session Metadata Card */}
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <div className="mb-3 flex items-center gap-2">
                <Clock className="h-4 w-4 text-gray-500" />
                <h3 className="text-[13px] font-semibold text-gray-900">Session Metadata</h3>
              </div>
              <dl className="space-y-2 text-xs">
                <div className="flex justify-between gap-2">
                  <dt className="text-gray-500">Duration</dt>
                  <dd className="font-medium text-gray-900">{detail.duration_seconds}s</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-gray-500">Direction</dt>
                  <dd className="font-medium text-gray-900">{detail.direction}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-gray-500">Language</dt>
                  <dd className="font-medium text-gray-900">{detail.language_detected ?? "auto"}</dd>
                </div>
                {detail.from_number && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-gray-500">From Number</dt>
                    <dd className="font-mono font-medium text-gray-900">{detail.from_number}</dd>
                  </div>
                )}
                {detail.to_number && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-gray-500">To Number</dt>
                    <dd className="font-mono font-medium text-gray-900">{detail.to_number}</dd>
                  </div>
                )}
                {detail.sip_call_id && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-gray-500">SIP Call ID</dt>
                    <dd className="font-mono text-[11px] font-medium text-gray-900">
                      {detail.sip_call_id}
                    </dd>
                  </div>
                )}
                {detail.twilio_call_sid && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-gray-500">Twilio SID</dt>
                    <dd className="font-mono text-[11px] font-medium text-gray-900">
                      {detail.twilio_call_sid}
                    </dd>
                  </div>
                )}
                {detail.termination_reason && (
                  <div className="flex justify-between gap-2">
                    <dt className="text-gray-500">Ended Reason</dt>
                    <dd className="font-medium text-gray-900">{detail.termination_reason}</dd>
                  </div>
                )}
              </dl>

              {detail.recording && (
                <div className="mt-4 border-t border-gray-100 pt-3 text-xs">
                  <p className="mb-1.5 font-semibold text-gray-800">
                    Encrypted Recording ({detail.recording.format.toUpperCase()})
                  </p>
                  {detail.recording.playback_url ? (
                    <audio controls src={detail.recording.playback_url} className="w-full" />
                  ) : (
                    <p className="font-mono text-[11px] text-gray-500">
                      Key: {detail.recording.storage_key} ({detail.recording.duration_seconds}s)
                    </p>
                  )}
                </div>
              )}
              <div className="mt-4 border-t border-gray-100 pt-3">
                <Link
                  href={`/agents/${detail.agent_id}`}
                  className="text-[12px] font-medium text-gray-900 underline hover:text-gray-700"
                >
                  Open Agent Configuration &rarr;
                </Link>
              </div>
            </div>

            {/* Outcome Card */}
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <div className="mb-3 flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-gray-500" />
                <h3 className="text-[13px] font-semibold text-gray-900">Outcome</h3>
              </div>
              {detail.outcome ? (
                <div className="space-y-2 text-xs">
                  <div className="flex justify-between">
                    <span className="text-gray-500">Outcome Type</span>
                    <span className="font-medium text-gray-900">{detail.outcome.outcome_type}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-gray-500">Sentiment</span>
                    <span className="font-medium text-gray-900">
                      {detail.outcome.sentiment ?? "-"}
                    </span>
                  </div>
                  {detail.outcome.objections_json.length > 0 && (
                    <div>
                      <span className="text-gray-500">Objections:</span>
                      <ul className="mt-1 list-disc pl-4 text-gray-700">
                        {detail.outcome.objections_json.map((obj, idx) => (
                          <li key={idx}>{obj}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {detail.outcome.summary && (
                    <p className="rounded-lg bg-[#fbfbfc] p-2.5 text-gray-700">
                      {detail.outcome.summary}
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-xs text-gray-500">Outcome summary not recorded yet.</p>
              )}
            </div>

            {/* Automated QA Scorecard Card */}
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <div className="mb-3 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-emerald-600" />
                  <h3 className="text-[13px] font-semibold text-gray-900">QA Scorecard</h3>
                </div>
                <button
                  type="button"
                  disabled={evaluatingQa}
                  onClick={() => void handleEvaluateQa()}
                  className="inline-flex items-center gap-1 rounded-md border border-[#e5e7eb] bg-white px-2.5 py-1 text-[11px] font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50 cursor-pointer"
                >
                  <RefreshCw className={`h-3 w-3 ${evaluatingQa ? "animate-spin" : ""}`} />
                  {detail.outcome?.qa_score != null ? "Re-run QA" : "Evaluate QA"}
                </button>
              </div>
              {qaError && (
                <p className="mb-2 rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-700">
                  {qaError}
                </p>
              )}
              {detail.outcome?.qa_score != null && detail.outcome.qa_rubric_json ? (
                <div className="space-y-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-gray-500">Overall Grade</span>
                    <span className="text-sm font-semibold text-gray-900">
                      {detail.outcome.qa_score}/100
                    </span>
                  </div>
                  {(
                    [
                      ["Compliance", detail.outcome.qa_rubric_json.compliance_score],
                      ["KB Grounding", detail.outcome.qa_rubric_json.grounding_score],
                      ["Objections", detail.outcome.qa_rubric_json.objection_score],
                      ["Closing", detail.outcome.qa_rubric_json.closing_score],
                    ] as const
                  ).map(([label, scoreVal]) => (
                    <div key={label} className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-gray-600">{label}</span>
                        <span className="font-mono font-medium text-gray-900">
                          {scoreVal ?? "—"}
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-gray-100">
                        <div
                          className="h-full rounded-full bg-gray-900"
                          style={{ width: `${Math.min(100, Math.max(0, scoreVal ?? 0))}%` }}
                        />
                      </div>
                    </div>
                  ))}
                  {detail.outcome.qa_rubric_json.flagged_issues &&
                    detail.outcome.qa_rubric_json.flagged_issues.length > 0 && (
                      <div className="pt-1">
                        <span className="text-[11px] font-medium text-rose-700">Flagged Issues:</span>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-rose-700">
                          {detail.outcome.qa_rubric_json.flagged_issues.map((iss, i) => (
                            <li key={i}>{iss}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  {detail.outcome.qa_rubric_json.judge_model && (
                    <p className="pt-1 text-[10.5px] text-gray-400">
                      Graded by {detail.outcome.qa_rubric_json.judge_model}
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-xs text-gray-500">
                  Not evaluated yet. Click Evaluate QA to score compliance, grounding, objections, and closing.
                </p>
              )}
            </div>

            {/* Qualification Card */}
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <div className="mb-3 flex items-center gap-2">
                <UserCheck className="h-4 w-4 text-gray-500" />
                <h3 className="text-[13px] font-semibold text-gray-900">Qualification</h3>
              </div>
              {detail.qualification ? (
                <div className="space-y-2 text-xs">
                  <div className="flex justify-between">
                    <span className="text-gray-500">Qualified</span>
                    <span className="font-medium text-gray-900">
                      {detail.qualification.is_qualified ? "Yes" : "No"} (score{" "}
                      {detail.qualification.score})
                    </span>
                  </div>
                  <pre className="overflow-x-auto rounded-lg bg-[#fbfbfc] p-2.5 text-[11px] text-gray-700">
                    {JSON.stringify(detail.qualification.answers_json, null, 2)}
                  </pre>
                </div>
              ) : (
                <p className="text-xs text-gray-500">No qualification answers captured.</p>
              )}
            </div>

            {/* Measured Usage & Latency Card */}
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <div className="mb-3 flex items-center gap-2">
                <Cpu className="h-4 w-4 text-gray-500" />
                <h3 className="text-[13px] font-semibold text-gray-900">Measured Usage & Latency</h3>
              </div>
              {detail.usage ? (
                <dl className="space-y-2 text-xs">
                  <div className="flex justify-between">
                    <dt className="text-gray-500">STT / LLM / TTS</dt>
                    <dd className="font-medium text-gray-900">
                      {detail.usage.stt_provider ?? "-"} / {detail.usage.llm_model ?? "-"} /{" "}
                      {detail.usage.tts_provider ?? "-"}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-gray-500">STT Audio / SIP Minutes</dt>
                    <dd className="font-medium text-gray-900">
                      {detail.usage.stt_seconds !== undefined
                        ? `${detail.usage.stt_seconds.toFixed(1)}s`
                        : "-"}{" "}
                      /{" "}
                      {detail.usage.sip_minutes !== undefined
                        ? `${detail.usage.sip_minutes.toFixed(2)}m`
                        : "-"}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-gray-500">LLM Tokens (In / Out)</dt>
                    <dd className="font-medium text-gray-900">
                      {detail.usage.llm_input_tokens ?? "-"} /{" "}
                      {detail.usage.llm_output_tokens ?? "-"}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-gray-500">TTS Characters</dt>
                    <dd className="font-medium text-gray-900">
                      {detail.usage.tts_characters ?? "-"}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-gray-500">p50 / p95 Latency</dt>
                    <dd className="font-medium text-gray-900">
                      {detail.usage.p50_turn_latency_ms ?? "-"}ms /{" "}
                      {detail.usage.p95_turn_latency_ms ?? "-"}ms
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-gray-500">Cost (USD)</dt>
                    <dd className="font-medium text-gray-900">
                      {detail.usage.measured_cost_usd === null ? "Unavailable" : `$${detail.usage.measured_cost_usd.toFixed(4)}`}
                      {detail.usage.cost_is_estimated ? " (est.)" : " (actual)"}
                    </dd>
                  </div>
                </dl>
              ) : (
                <p className="text-xs text-gray-500">No usage telemetry persisted.</p>
              )}
            </div>

            {/* Tool & MCP Executions Card */}
            <div className="rounded-xl border border-[#e5e7eb] bg-white p-5 shadow-2xs">
              <h3 className="mb-3 text-[13px] font-semibold text-gray-900">
                Tool & MCP Executions ({detail.tool_executions?.length ?? 0})
              </h3>
              {!detail.tool_executions || detail.tool_executions.length === 0 ? (
                <p className="text-xs text-gray-500">No RAG or MCP tools executed during this call.</p>
              ) : (
                <div className="space-y-2.5">
                  {detail.tool_executions.map((te) => (
                    <div
                      key={te.id}
                      className="rounded-lg border border-[#e5e7eb] bg-[#fbfbfc] p-3 text-xs"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-semibold text-gray-900">{te.tool_name}</span>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                            te.status === "success"
                              ? "bg-emerald-100 text-emerald-800"
                              : "bg-rose-100 text-rose-800"
                          }`}
                        >
                          {te.status}
                        </span>
                      </div>
                      <p className="mt-1 text-gray-500 font-mono text-[11px]">
                        provider: {te.provider_type} · latency: {te.latency_ms}ms
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* 4-Tier Caller Memory */}
            {(detail.lead_id || detail.from_number || detail.to_number) && (
              <div className="pt-2">
                <LeadMemoryCard
                  leadId={detail.lead_id ?? undefined}
                  phoneE164={
                    detail.direction === "inbound"
                      ? (detail.from_number ?? undefined)
                      : (detail.to_number ?? undefined)
                  }
                  leadName="Caller Memory"
                />
              </div>
            )}
          </div>
        </div>
      )}
    </AppShell>
  );
}
