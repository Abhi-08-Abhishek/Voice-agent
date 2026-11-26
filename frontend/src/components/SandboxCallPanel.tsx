"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  StartMediaButton,
  useIsSpeaking,
  useLocalParticipant,
  useMediaDeviceSelect,
  useRemoteParticipants,
  useTrackVolume,
} from "@livekit/components-react";
import "@livekit/components-styles";
import {
  AlertCircle,
  Headphones,
  Laptop,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Radio,
} from "lucide-react";
import { Track } from "livekit-client";
import { buildWsUrl, getActiveToken } from "@/lib/axiosClient";
import type { TranscriptSegment } from "@/lib/types";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import {
  appendOrUpdateSegment,
  fetchCallDiagnostics,
  incrementElapsedSec,
  resetCallSession,
  setCallStatus,
  setCurrentStage,
  setLanguageOverride,
  setSegments,
  setTerminationReason,
  startSandboxSession,
} from "@/store/slices/callSlice";

// Standard Sales Workflow Stages for tracking progression
const STAGES = [
  "INTRODUCTION",
  "DISCOVERY",
  "QUALIFICATION",
  "PRODUCT_DISCUSSION",
  "OBJECTION_HANDLING",
  "CLOSING",
];

// Suppress benign WebRTC signal-stream disconnect errors from triggering Next.js dev overlay
if (typeof window !== "undefined") {
  const originalConsoleError = console.error;
  console.error = (...args: unknown[]) => {
    if (
      typeof args[0] === "string" &&
      args[0].includes("error reading from signal stream")
    ) {
      console.debug("LiveKit signal stream closed on teardown:", ...args.slice(1));
      return;
    }
    originalConsoleError(...args);
  };
}

function formatTime(seconds: number): string {
  const m = Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0");
  const s = (seconds % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}

// ---------------------------------------------------------------------------
// Isolated VU Meter Leaf Component
// CRITICAL: Isolating useTrackVolume into this leaf component prevents 30-50Hz
// React re-render cascades across the rest of the application, eliminating
// UI buffering, stuttering, and dropped audio frames.
// ---------------------------------------------------------------------------
interface HardwareVuMeterProps {
  trackRef: Parameters<typeof useTrackVolume>[0];
  isMuted: boolean;
}

const HardwareVuMeter = React.memo(function HardwareVuMeter({
  trackRef,
  isMuted,
}: HardwareVuMeterProps) {
  const rawVolume = useTrackVolume(trackRef);
  const volume = isMuted ? 0 : Math.min(100, Math.round((rawVolume || 0) * 100));

  // 12 discrete hardware LED segments (8 green, 3 amber, 1 red peak)
  const segments = useMemo(() => {
    return Array.from({ length: 12 }, (_, i) => {
      const threshold = (i + 1) * 8.33;
      const isLit = volume >= threshold;
      let litColor = "bg-emerald-500 shadow-[0_0_4px_rgba(16,185,129,0.7)]";
      let unlitColor = "bg-slate-200";

      if (i >= 8 && i <= 10) {
        litColor = "bg-amber-500 shadow-[0_0_4px_rgba(245,158,11,0.7)]";
        unlitColor = "bg-slate-200";
      } else if (i === 11) {
        litColor = "bg-rose-500 shadow-[0_0_5px_rgba(244,63,94,0.8)]";
        unlitColor = "bg-slate-200";
      }

      return { isLit, litColor, unlitColor };
    });
  }, [volume]);

  return (
    <div className="flex items-center gap-2">
      <div className="flex items-center gap-1 rounded bg-slate-100 p-1 border border-slate-200 shadow-inner">
        {segments.map((seg, i) => (
          <div
            key={i}
            className={`h-4 w-1.5 rounded-[1px] transition-all duration-75 ${
              seg.isLit ? seg.litColor : seg.unlitColor
            }`}
          />
        ))}
      </div>
      <div className="w-9 text-right font-mono text-[11px] font-semibold text-slate-600">
        {isMuted ? "MUTED" : volume > 0 ? `${volume}%` : "0%"}
      </div>
    </div>
  );
});

// ---------------------------------------------------------------------------
// Real-time Speaking Voice Waves (Agent vs User)
// Safely wrapped to ensure useIsSpeaking is NEVER invoked with undefined
// ---------------------------------------------------------------------------
function AgentSpeakingWave({ agentName }: { agentName: string }) {
  const remoteParticipants = useRemoteParticipants();
  const agentParticipant = remoteParticipants[0];

  if (!agentParticipant) return null;
  return <AgentSpeakingWaveInner agentName={agentName} participant={agentParticipant} />;
}

function AgentSpeakingWaveInner({
  agentName,
  participant,
}: {
  agentName: string;
  participant: NonNullable<ReturnType<typeof useRemoteParticipants>[0]>;
}) {
  const isAgentSpeaking = useIsSpeaking(participant);

  if (!isAgentSpeaking) return null;

  return (
    <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700">
      <span className="flex items-end gap-0.5 h-3">
        <span className="w-1 h-2 bg-emerald-500 rounded-full animate-bounce [animation-delay:-0.3s]" />
        <span className="w-1 h-3.5 bg-emerald-500 rounded-full animate-bounce [animation-delay:-0.15s]" />
        <span className="w-1 h-2.5 bg-emerald-500 rounded-full animate-bounce" />
      </span>
      <span>{agentName} is speaking...</span>
    </div>
  );
}

function UserSpeakingWave() {
  const { localParticipant } = useLocalParticipant();
  if (!localParticipant) return null;
  return <UserSpeakingWaveInner participant={localParticipant} />;
}

function UserSpeakingWaveInner({
  participant,
}: {
  participant: NonNullable<ReturnType<typeof useLocalParticipant>["localParticipant"]>;
}) {
  const isUserSpeaking = useIsSpeaking(participant);

  if (!isUserSpeaking) return null;

  return (
    <div className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-700">
      <span className="flex items-end gap-0.5 h-3">
        <span className="w-1 h-2 bg-blue-500 rounded-full animate-bounce [animation-delay:-0.3s]" />
        <span className="w-1 h-3.5 bg-blue-500 rounded-full animate-bounce [animation-delay:-0.15s]" />
        <span className="w-1 h-2.5 bg-blue-500 rounded-full animate-bounce" />
      </span>
      <span>Listening to you...</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Hardware Audio Controller (LiveKit Context)
// ---------------------------------------------------------------------------
function SandboxAudioController({ agentName }: { agentName: string }) {
  const { isMicrophoneEnabled, localParticipant, microphoneTrack } = useLocalParticipant();
  const [permissionError, setPermissionError] = useState<string | null>(null);

  const handleDeviceError = useCallback((err: Error) => {
    setPermissionError(err.message);
  }, []);

  const { devices, activeDeviceId, setActiveMediaDevice } = useMediaDeviceSelect({
    kind: "audioinput",
    requestPermissions: true,
    onError: handleDeviceError,
  });

  const micTrackRef = useMemo<Parameters<typeof useTrackVolume>[0]>(() => {
    if (!localParticipant || !microphoneTrack) return undefined;
    return {
      participant: localParticipant,
      source: Track.Source.Microphone,
      publication: microphoneTrack,
    };
  }, [localParticipant, microphoneTrack]);

  const toggleMic = useCallback(async () => {
    if (!localParticipant) return;
    try {
      await localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled);
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : String(err);
      setPermissionError(message);
    }
  }, [localParticipant, isMicrophoneEnabled]);

  const switchDevice = useCallback(
    async (deviceId: string) => {
      try {
        await setActiveMediaDevice(deviceId);
      } catch (err) {
        console.error("switchDevice error:", err);
      }
    },
    [setActiveMediaDevice]
  );

  // Identify internal laptop array vs 3.5mm external headset jack
  const laptopMicDevice = devices.find(
    (d) =>
      d.label.toLowerCase().includes("array") ||
      d.label.toLowerCase().includes("internal") ||
      d.label.toLowerCase().includes("built-in")
  );
  const headsetMicDevice = devices.find(
    (d) =>
      d.label.toLowerCase().includes("jack") ||
      d.label.toLowerCase().includes("headset") ||
      d.label.toLowerCase().includes("external")
  );

  const isLaptopActive =
    (laptopMicDevice && activeDeviceId === laptopMicDevice.deviceId) ||
    (!activeDeviceId && laptopMicDevice);
  const isHeadsetActive =
    headsetMicDevice && activeDeviceId === headsetMicDevice.deviceId;

  const currentDeviceLabel =
    devices.find((d) => d.deviceId === activeDeviceId)?.label || "Default Input Mic";

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/90 p-4 text-slate-800 shadow-xs">
      {/* Top Deck: Master Mic Switch + Peak VU Meter */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Tactile Toggle Button */}
        <button
          type="button"
          onClick={toggleMic}
          className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-semibold tracking-wide transition-all select-none shadow-xs ${
            isMicrophoneEnabled
              ? "bg-white border border-emerald-300 text-emerald-700 hover:bg-emerald-50 active:translate-y-0.5"
              : "bg-red-50 border border-red-300 text-red-700 hover:bg-red-100 active:translate-y-0.5"
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              isMicrophoneEnabled
                ? "bg-emerald-500 shadow-[0_0_6px_rgba(16,185,129,0.8)] animate-pulse"
                : "bg-red-500"
            }`}
          />
          {isMicrophoneEnabled ? (
            <span className="flex items-center gap-1.5">
              <Mic className="h-3.5 w-3.5 text-emerald-600" />
              <span>Mic Active</span>
            </span>
          ) : (
            <span className="flex items-center gap-1.5">
              <MicOff className="h-3.5 w-3.5 text-red-600" />
              <span>Mic Muted (Click to Talk)</span>
            </span>
          )}
        </button>

        {/* Studio Peak VU Meter (Isolated Leaf Component - Zero Re-render Lag) */}
        <div className="flex items-center gap-2">
          <span className="text-[10px] font-mono font-medium tracking-wider text-slate-500">
            INPUT:
          </span>
          <HardwareVuMeter trackRef={micTrackRef} isMuted={!isMicrophoneEnabled} />
        </div>
      </div>

      {/* Hardware Channel Switcher (Laptop Mic vs Jack Headset) */}
      <div className="mt-3 border-t border-slate-200/80 pt-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <span className="text-[11px] font-medium text-slate-500">Channel:</span>
            {laptopMicDevice && (
              <button
                type="button"
                onClick={() => switchDevice(laptopMicDevice.deviceId)}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11.5px] font-medium transition cursor-pointer ${
                  isLaptopActive
                    ? "bg-black text-white shadow-2xs"
                    : "bg-white text-gray-700 border border-[#e5e7eb] hover:bg-gray-100"
                }`}
              >
                <Laptop className="h-3.5 w-3.5" />
                <span>Laptop Mic</span>
                {isLaptopActive && (
                  <span className="rounded bg-white/20 px-1 py-0.2 text-[9px] font-bold text-white">
                    ON
                  </span>
                )}
              </button>
            )}

            {headsetMicDevice && (
              <button
                type="button"
                onClick={() => switchDevice(headsetMicDevice.deviceId)}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11.5px] font-medium transition cursor-pointer ${
                  isHeadsetActive
                    ? "bg-black text-white shadow-2xs"
                    : "bg-white text-gray-700 border border-[#e5e7eb] hover:bg-gray-100"
                }`}
              >
                <Headphones className="h-3.5 w-3.5" />
                <span>Headset (Jack)</span>
                {isHeadsetActive && (
                  <span className="rounded bg-white/20 px-1 py-0.2 text-[9px] font-bold text-white">
                    ON
                  </span>
                )}
              </button>
            )}
          </div>

          {/* Full Device Dropdown */}
          {devices.length > 0 && (
            <select
              value={activeDeviceId}
              onChange={(e) => switchDevice(e.target.value)}
              className="max-w-[190px] truncate rounded-md border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-700 focus:outline-none focus:ring-1 focus:ring-blue-500"
              title="Select Specific Audio Input Device"
            >
              {devices.map((d, idx) => (
                <option key={d.deviceId || idx} value={d.deviceId}>
                  {d.label || `Mic ${idx + 1}`}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Live Audio Status and Active Speaking Indicators */}
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div className="flex items-center gap-2">
            <AgentSpeakingWave agentName={agentName} />
            <UserSpeakingWave />
            {!isMicrophoneEnabled && (
              <span className="text-red-600 font-medium">● Mic muted. Click button above to talk.</span>
            )}
          </div>

          <div className="text-[10px] text-slate-400 font-mono">
            {currentDeviceLabel.slice(0, 28)} · WebRTC 48kHz
          </div>
        </div>
      </div>

      {permissionError && (
        <div className="mt-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-2.5 text-xs text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0 text-red-500" />
          <span>
            {permissionError} — Please ensure microphone permission is granted in your browser.
          </span>
        </div>
      )}
    </div>
  );
}

class SafeErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean; error: string | null }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error: error.message };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error("Audio Controller Error caught by boundary:", error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs text-red-700">
          <p className="font-semibold">Audio Controller Encountered an Issue</p>
          <p className="mt-1 font-mono text-[11px]">{this.state.error}</p>
        </div>
      );
    }
    return this.props.children;
  }
}

// ---------------------------------------------------------------------------
// Main Studio Test Call Interface (Clean Light Studio Aesthetic)
// ---------------------------------------------------------------------------
export function SandboxCallPanel({
  agentId,
  agentName,
  supportedLanguages,
}: {
  agentId: string;
  agentName: string;
  supportedLanguages: string[];
}) {
  const dispatch = useAppDispatch();
  const {
    session,
    callStatus,
    currentStage,
    terminationReason,
    segments,
    elapsedSec,
    languageOverride,
    starting,
    error,
  } = useAppSelector((state) => state.call);

  const wsRef = useRef<WebSocket | null>(null);
  const transcriptBottomRef = useRef<HTMLDivElement>(null);

  // Track session timer cleanly via Redux
  useEffect(() => {
    if (callStatus === "in_progress") {
      const timer = setInterval(() => {
        dispatch(incrementElapsedSec());
      }, 1000);
      return () => clearInterval(timer);
    }
  }, [callStatus, dispatch]);

  // Cleanly teardown WebSocket on unmount
  useEffect(() => {
    return () => {
      wsRef.current?.close();
    };
  }, []);

  // Auto-scroll transcript feed smoothly when new segments arrive
  useEffect(() => {
    transcriptBottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [segments]);

  // Fetch termination diagnostics if call fails
  useEffect(() => {
    if (callStatus === "failed" && session?.call_session_id && !terminationReason) {
      const timer = setTimeout(() => {
        dispatch(fetchCallDiagnostics(session.call_session_id));
      }, 500);
      return () => clearTimeout(timer);
    }
  }, [callStatus, session?.call_session_id, terminationReason, dispatch]);

  function connectTranscriptSocket(callSessionId: string, token?: string | null) {
    wsRef.current?.close();
    const ws = new WebSocket(buildWsUrl(`/ws/calls/${callSessionId}`, token));
    wsRef.current = ws;

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data as string) as {
          type: string;
          status?: string;
          current_stage?: string;
          termination_reason?: string | null;
          segments?: TranscriptSegment[];
          segment?: TranscriptSegment;
        };
        if (msg.type === "snapshot") {
          if (msg.status) dispatch(setCallStatus(msg.status));
          if (msg.current_stage) dispatch(setCurrentStage(msg.current_stage));
          if (msg.termination_reason) dispatch(setTerminationReason(msg.termination_reason));
          if (msg.segments) dispatch(setSegments(msg.segments));
        } else if (msg.type === "call_state") {
          if (msg.status) dispatch(setCallStatus(msg.status));
          if (msg.current_stage) dispatch(setCurrentStage(msg.current_stage));
          if (msg.termination_reason) dispatch(setTerminationReason(msg.termination_reason));
        } else if (msg.type === "transcript_segment" && msg.segment) {
          dispatch(appendOrUpdateSegment(msg.segment));
        }
      } catch {
        // ignore malformed websocket payload
      }
    };
  }

  async function startTestCall() {
    try {
      const [created, token] = await Promise.all([
        dispatch(
          startSandboxSession({
            agentId,
            languageOverride: languageOverride || null,
          })
        ).unwrap(),
        getActiveToken(),
      ]);
      connectTranscriptSocket(created.call_session_id, token);
    } catch {
      // error is automatically captured in callSlice.error
    }
  }

  function endTestCall() {
    wsRef.current?.close();
    wsRef.current = null;
    dispatch(resetCallSession());
  }

  const isLive = callStatus === "in_progress";
  const isConnecting = callStatus === "connecting" || callStatus === "initiated";
  const isFailed = callStatus === "failed";

  // Calculate current stage index for clean 0-overflow progress dots
  const activeStageIdx = Math.max(
    0,
    STAGES.findIndex((s) => s.toUpperCase() === currentStage.toUpperCase())
  );

  return (
    <div className="rounded-xl border border-[#e5e7eb] bg-white shadow-2xs overflow-hidden font-sans">
      {/* Studio Master Header Deck */}
      <div className="border-b border-[#e5e7eb] bg-gray-50/70 px-5 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* Hardware Tally Status Indicator */}
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 rounded-full border border-[#e5e7eb] bg-white px-3 py-1 shadow-2xs">
              <span
                className={`h-2 w-2 rounded-full ${
                  isLive
                    ? "bg-emerald-500 animate-pulse"
                    : isConnecting
                    ? "bg-amber-400 animate-ping"
                    : isFailed
                    ? "bg-rose-500"
                    : "bg-gray-400"
                }`}
              />
              <span className="font-mono text-[10.5px] font-semibold tracking-wider text-gray-800">
                {isLive
                  ? "ON AIR"
                  : isConnecting
                  ? "CONNECTING"
                  : isFailed
                  ? "DISCONNECTED"
                  : "READY"}
              </span>
            </div>

            <div>
              <h2 className="text-[13px] font-semibold text-gray-900">
                Studio Call Deck
              </h2>
              <p className="text-[11.5px] text-gray-500">
                Live interactive test with <strong className="text-gray-800">{agentName}</strong>
              </p>
            </div>
          </div>

          {/* Controls: Timer, Language Selector, and Action Switch */}
          <div className="flex items-center gap-2">
            {/* Tabular Monospace Hardware Timer */}
            <div className="rounded-lg border border-[#e5e7eb] bg-white px-2.5 py-1.5 font-mono text-[11.5px] font-semibold text-gray-800 shadow-2xs">
              ⏱ {formatTime(elapsedSec)}
            </div>

            {/* Language Selector */}
            <select
              value={languageOverride}
              onChange={(e) => dispatch(setLanguageOverride(e.target.value))}
              disabled={Boolean(session)}
              className="rounded-lg border border-[#e5e7eb] bg-white px-2.5 py-1.5 text-[12px] text-gray-800 shadow-2xs focus:border-gray-400 focus:outline-none disabled:opacity-50"
              title="Force Conversation Language"
            >
              <option value="">Auto ({supportedLanguages.join("/")})</option>
              {supportedLanguages.map((lang) => (
                <option key={lang} value={lang}>
                  Force: {lang}
                </option>
              ))}
            </select>

            {/* Tactile Master Push Switch */}
            {!session ? (
              <button
                type="button"
                onClick={startTestCall}
                disabled={starting}
                className="inline-flex items-center gap-2 rounded-lg bg-black px-3.5 py-1.5 text-[12px] font-medium text-white shadow-2xs transition hover:bg-gray-800 cursor-pointer disabled:opacity-50"
              >
                <PhoneCall className="h-3.5 w-3.5" />
                {starting ? "Connecting..." : "Start Session"}
              </button>
            ) : (
              <button
                type="button"
                onClick={endTestCall}
                className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-3.5 py-1.5 text-[12px] font-medium text-white shadow-2xs transition hover:bg-rose-700 cursor-pointer"
              >
                <PhoneOff className="h-3.5 w-3.5" />
                End Session
              </button>
            )}
          </div>
        </div>

        {/* Workflow Stage Tracker */}
        <div className="mt-3 flex items-center justify-between gap-2 rounded-lg border border-[#e5e7eb] bg-white px-3 py-2 shadow-2xs">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-500 shrink-0">
              STAGE:
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-md bg-gray-100 border border-[#e5e7eb] px-2.5 py-0.5 text-[11.5px] font-semibold text-gray-900 truncate">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse shrink-0" />
              <span className="truncate">{currentStage.replace(/_/g, " ")}</span>
            </span>
          </div>

          <div
            className="flex items-center gap-1 shrink-0"
            title={`Stage ${activeStageIdx + 1} of ${STAGES.length}: ${currentStage}`}
          >
            {STAGES.map((stg, i) => (
              <div
                key={stg}
                className={`h-1.5 rounded-full transition-all duration-200 ${
                  i === activeStageIdx
                    ? "w-4 bg-gray-900"
                    : i < activeStageIdx
                    ? "w-2 bg-emerald-500"
                    : "w-2 bg-gray-200"
                }`}
              />
            ))}
            <span className="ml-1 text-[10px] font-mono font-medium text-gray-500">
              {activeStageIdx + 1}/{STAGES.length}
            </span>
          </div>
        </div>
      </div>

      {/* Error Banner */}
      {error && (
        <div className="mx-5 mt-4 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0 text-red-500" />
          <span>{error}</span>
        </div>
      )}

      {/* Active Call LiveKit Audio Deck */}
      {session && (
        <div className="px-5 pt-4">
          {callStatus === "failed" ? (
            <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-xs text-red-700 shadow-2xs">
              <div className="flex items-center gap-2 font-semibold text-red-800">
                <span className="h-2 w-2 rounded-full bg-red-600 animate-ping" />
                Session Terminated or Failed
              </div>
              <div className="mt-2 rounded bg-white p-2.5 font-mono text-[11px] text-red-700 border border-red-200 break-words">
                {terminationReason || "Connecting failed. LiveKit worker or AI provider configuration error."}
              </div>
              <div className="mt-3 space-y-1 text-slate-600 text-[11px]">
                <p className="font-medium text-slate-900">How to resolve:</p>
                <p>
                  1. Check API credentials under{" "}
                  <a
                    href="/settings?tab=providers"
                    className="font-semibold text-blue-600 underline hover:text-blue-800"
                  >
                    Settings &rarr; AI Providers
                  </a>
                  .
                </p>
                <p>
                  2. Ensure your STT (Whisper), LLM, and TTS models are configured and funded.
                </p>
              </div>
            </div>
          ) : (
            <LiveKitRoom
              token={session.participant_token}
              serverUrl={session.livekit_url}
              connect={true}
              audio={true}
              video={false}
              onDisconnected={endTestCall}
              onError={(err) => {
                console.warn("LiveKit Room Notice:", err);
              }}
              className="rounded-xl overflow-hidden"
            >
              <RoomAudioRenderer />
              <StartMediaButton />
              <SafeErrorBoundary>
                <SandboxAudioController agentName={agentName} />
              </SafeErrorBoundary>
            </LiveKitRoom>
          )}
        </div>
      )}

      {/* Humanized Live Dialogue Stream */}
      <div className="p-5">
        <div className="flex items-center justify-between text-[12px] text-gray-500 border-b border-gray-100 pb-2 mb-3">
          <div className="flex items-center gap-1.5 font-semibold uppercase tracking-wider text-[11px] text-gray-600">
            <Radio className="h-3.5 w-3.5 text-gray-700" />
            <span>Live Conversation Stream</span>
          </div>
          <span className="font-mono text-[10px] text-gray-400">
            {segments.length} {segments.length === 1 ? "turn" : "turns"} recorded
          </span>
        </div>

        {/* Scrollable Dialogue Deck */}
        <div className="max-h-80 min-h-[220px] space-y-3 overflow-y-auto overflow-x-hidden rounded-xl border border-[#e5e7eb] bg-gray-50/50 p-4">
          {segments.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 text-center">
              <div className="rounded-full bg-white border border-[#e5e7eb] p-3 text-gray-400 mb-2 shadow-2xs">
                <Mic className="h-5 w-5" />
              </div>
              <p className="text-[12.5px] font-medium text-gray-700">
                {session
                  ? "Channel open. Speak into your microphone to converse."
                  : "Audio channel idle. Click 'Start Session' to begin."}
              </p>
              <p className="mt-1 text-[11.5px] text-gray-500 max-w-sm">
                Try asking: &quot;What are your pricing plans?&quot; or &quot;Can you tell me about CloudScale?&quot;
              </p>
            </div>
          ) : (
            segments.map((seg) => {
              const isAgent = seg.speaker === "agent";
              const timeOffset = (seg.timestamp_ms / 1000).toFixed(1);

              return (
                <div
                  key={seg.id}
                  className={`flex flex-col ${isAgent ? "items-start" : "items-end"}`}
                >
                  <div
                    className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-[12.5px] shadow-2xs transition-all ${
                      isAgent
                        ? "bg-white border border-[#e5e7eb] text-gray-800 rounded-tl-xs"
                        : "bg-black text-white border border-black rounded-tr-xs"
                    }`}
                  >
                    {/* Speaker Header with Monospace Timestamp */}
                    <div
                      className={`flex items-center justify-between gap-4 text-[10px] font-medium pb-1 mb-1 border-b ${
                        isAgent
                          ? "border-gray-100 text-gray-400"
                          : "border-white/15 text-gray-300"
                      }`}
                    >
                      <span className="font-semibold tracking-wide">
                        {isAgent ? `${agentName} (Advisor)` : "You (Caller)"}
                      </span>
                      <span className="font-mono text-[9.5px] opacity-80">
                        +{timeOffset}s
                        {seg.was_interrupted ? " · interrupted" : ""}
                      </span>
                    </div>

                    {/* Dialogue Text */}
                    <p
                      className={`text-[12.5px] leading-relaxed font-sans ${
                        isAgent ? "text-gray-800" : "text-white"
                      }`}
                    >
                      {seg.text}
                    </p>
                  </div>
                </div>
              );
            })
          )}
          <div ref={transcriptBottomRef} />
        </div>
      </div>
    </div>
  );
}
