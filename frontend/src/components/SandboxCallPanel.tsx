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
  useRoomContext,
  useTrackVolume,
} from "@livekit/components-react";
import "@livekit/components-styles";
import {
  AlertCircle,
  Clock,
  Mic,
  MicOff,
  PhoneCall,
  PhoneOff,
  Send,
  Volume2,
  VolumeX,
} from "lucide-react";
import { ConnectionState, RoomEvent, Track } from "livekit-client";
import { buildWsUrl, getActiveToken } from "@/lib/axiosClient";
import { VOICE_AUDIO_CAPTURE_OPTIONS, VOICE_ROOM_OPTIONS } from "@/lib/livekit";
import { scrollContainerToBottom } from "@/lib/scroll";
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
    const joined = args.map((a) => (typeof a === "string" ? a : "")).join(" ");
    if (
      joined.includes("error reading from signal stream") ||
      joined.includes("cannot send signal request before connected")
    ) {
      console.debug("LiveKit signal stream teardown notice:", ...args);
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

  // 6 compact LED segments (4 green, 1 amber, 1 red peak)
  const segments = useMemo(() => {
    return Array.from({ length: 6 }, (_, i) => {
      const threshold = (i + 1) * 16.6;
      const isLit = volume >= threshold;
      let litColor = "bg-emerald-500";
      if (i === 4) litColor = "bg-amber-500";
      else if (i === 5) litColor = "bg-rose-500";
      return { isLit, litColor };
    });
  }, [volume]);

  return (
    <div
      title={isMuted ? "Muted" : `Input level: ${volume}%`}
      className="flex shrink-0 items-center gap-[2px] rounded-md border border-[#e5e7eb] bg-white px-1.5 py-1"
    >
      {segments.map((seg, i) => (
        <div
          key={i}
          className={`h-2.5 w-[3px] rounded-[1px] transition-colors duration-75 ${
            seg.isLit ? seg.litColor : "bg-gray-200"
          }`}
        />
      ))}
    </div>
  );
});

// ---------------------------------------------------------------------------
// Shared Speaking Indicator (Agent vs User)
// ---------------------------------------------------------------------------
type RoomParticipant = Parameters<typeof useIsSpeaking>[0];

function SpeakingStatusBadge({
  participant,
  label,
  title,
  colorClass,
  dotClass,
}: {
  participant: RoomParticipant;
  label: string;
  title?: string;
  colorClass: string;
  dotClass: string;
}) {
  const isSpeaking = useIsSpeaking(participant);
  if (!isSpeaking) return null;
  return (
    <span
      title={title}
      className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-[10.5px] font-medium ${colorClass}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full animate-pulse ${dotClass}`} />
      <span>{label}</span>
    </span>
  );
}

// ---------------------------------------------------------------------------
// Hardware Audio & Chat Bridge Controller (LiveKit Context)
// ---------------------------------------------------------------------------
interface AudioBridgeState {
  micEnabled: boolean;
  toggleMic: () => Promise<void>;
}

function SandboxAudioController({
  agentName,
  queuedTexts,
  onTextDispatched,
  onBridgeChange,
  onMicTurnedOn,
}: {
  agentName: string;
  queuedTexts: Array<{ id: string; text: string }>;
  onTextDispatched: (id: string) => void;
  onBridgeChange: (bridge: AudioBridgeState | null) => void;
  onMicTurnedOn: () => void;
}) {
  const room = useRoomContext();
  const { isMicrophoneEnabled, localParticipant, microphoneTrack } = useLocalParticipant();
  const remoteParticipants = useRemoteParticipants();
  const agentParticipant = remoteParticipants[0];
  const [permissionError, setPermissionError] = useState<string | null>(null);
  const [agentReady, setAgentReady] = useState(false);
  const flushingIdsRef = useRef<Set<string>>(new Set());

  const handleDeviceError = useCallback((err: Error) => {
    setPermissionError(err.message);
  }, []);

  // Pass room + requestPermissions: false so LiveKitRoom's track is reused without a duplicate getUserMedia lock
  const { devices, activeDeviceId, setActiveMediaDevice } = useMediaDeviceSelect({
    kind: "audioinput",
    room,
    requestPermissions: false,
    onError: handleDeviceError,
  });

  // Track when the worker has finished session.start() and registered the lk.chat stream handler
  useEffect(() => {
    const checkReady = () => {
      const hasAgentState = remoteParticipants.some((p) =>
        Boolean(p.attributes?.["lk.agent.state"])
      );
      setAgentReady(hasAgentState && room.state === ConnectionState.Connected);
    };
    checkReady();
    room.on(RoomEvent.Connected, checkReady);
    room.on(RoomEvent.ParticipantAttributesChanged, checkReady);
    room.on(RoomEvent.ParticipantConnected, checkReady);
    return () => {
      room.off(RoomEvent.Connected, checkReady);
      room.off(RoomEvent.ParticipantAttributesChanged, checkReady);
      room.off(RoomEvent.ParticipantConnected, checkReady);
    };
  }, [room, remoteParticipants]);

  // Flush queued user text messages onto LiveKit's lk.chat stream once agent is ready
  useEffect(() => {
    if (!agentReady || !localParticipant || queuedTexts.length === 0) return;
    let cancelled = false;
    (async () => {
      for (const item of queuedTexts) {
        if (cancelled || flushingIdsRef.current.has(item.id)) continue;
        flushingIdsRef.current.add(item.id);
        try {
          await localParticipant.sendText(item.text, { topic: "lk.chat" });
          onTextDispatched(item.id);
        } catch (err) {
          flushingIdsRef.current.delete(item.id);
          console.error("Failed to send chat text over LiveKit:", err);
          break;
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [agentReady, localParticipant, queuedTexts, onTextDispatched]);

  // Auto-fallback to OS default mic when a wired headset is plugged or unplugged
  useEffect(() => {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.addEventListener) return;
    const onDeviceChange = async () => {
      try {
        const list = await navigator.mediaDevices.enumerateDevices();
        const stillPresent = list.some(
          (d) => d.kind === "audioinput" && d.deviceId === activeDeviceId
        );
        if (!stillPresent) {
          await setActiveMediaDevice("default");
        }
      } catch {
        // ignore transient device enumeration errors during plug/unplug
      }
    };
    navigator.mediaDevices.addEventListener("devicechange", onDeviceChange);
    return () => navigator.mediaDevices.removeEventListener("devicechange", onDeviceChange);
  }, [activeDeviceId, setActiveMediaDevice]);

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
    const nextEnabled = !isMicrophoneEnabled;
    try {
      await localParticipant.setMicrophoneEnabled(
        nextEnabled,
        nextEnabled ? VOICE_AUDIO_CAPTURE_OPTIONS : undefined
      );
      setPermissionError(null);
      if (nextEnabled) {
        onMicTurnedOn();
      }
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : String(err);
      setPermissionError(message);
    }
  }, [localParticipant, isMicrophoneEnabled, onMicTurnedOn]);

  useEffect(() => {
    onBridgeChange({ micEnabled: isMicrophoneEnabled, toggleMic });
    return () => onBridgeChange(null);
  }, [isMicrophoneEnabled, toggleMic, onBridgeChange]);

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

  return (
    <div className="border-b border-[#e5e7eb] bg-[#fbfbfc] px-3 py-2 text-gray-800">
      <div className="flex items-center gap-1.5 min-w-0">
        <button
          type="button"
          onClick={toggleMic}
          className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md border px-2 py-1 text-[11px] font-medium transition cursor-pointer ${
            isMicrophoneEnabled
              ? "border-[#e5e7eb] bg-white text-gray-800 hover:bg-gray-50 shadow-2xs"
              : "border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100"
          }`}
        >
          {isMicrophoneEnabled ? (
            <>
              <Mic className="h-3 w-3 text-emerald-600" />
              <span>Mic</span>
            </>
          ) : (
            <>
              <MicOff className="h-3 w-3 text-rose-600" />
              <span>Muted</span>
            </>
          )}
        </button>

        <HardwareVuMeter trackRef={micTrackRef} isMuted={!isMicrophoneEnabled} />

        {devices.length > 0 && (
          <select
            value={activeDeviceId}
            onChange={(e) => switchDevice(e.target.value)}
            aria-label="Select microphone input device"
            className="min-w-0 max-w-[130px] flex-1 truncate rounded-md border border-[#e5e7eb] bg-white px-2 py-1 text-[11px] text-gray-700 focus:border-gray-400 focus:outline-none"
            title="Select Audio Input Device"
          >
            {devices.map((d, idx) => (
              <option key={d.deviceId || idx} value={d.deviceId}>
                {d.label || `Mic ${idx + 1}`}
              </option>
            ))}
          </select>
        )}

        {agentParticipant && (
          <SpeakingStatusBadge
            participant={agentParticipant}
            label="Speaking"
            title={`${agentName} is speaking`}
            colorClass="text-emerald-700"
            dotClass="bg-emerald-500"
          />
        )}
        {localParticipant && (
          <SpeakingStatusBadge
            participant={localParticipant}
            label="Listening"
            colorClass="text-blue-600"
            dotClass="bg-blue-500"
          />
        )}
      </div>

      {permissionError && (
        <div className="mt-1.5 flex items-start gap-1.5 rounded-md border border-rose-200 bg-rose-50 p-1.5 text-[11px] text-rose-700">
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-500 mt-0.5" />
          <span>
            {permissionError} — Please allow microphone permission in your browser.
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
  const transcriptContainerRef = useRef<HTMLDivElement>(null);

  const [chatInput, setChatInput] = useState("");
  const [connectWithAudio, setConnectWithAudio] = useState(true);
  const [speakerEnabled, setSpeakerEnabled] = useState(true);
  const [audioBridge, setAudioBridge] = useState<AudioBridgeState | null>(null);
  const [queuedTexts, setQueuedTexts] = useState<Array<{ id: string; text: string }>>([]);
  const [pendingOptimistic, setPendingOptimistic] = useState<
    Array<{ id: string; text: string; baselineCustomerCount: number }>
  >([]);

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

  // Drop optimistic user bubbles once confirmed in WebSocket transcript segments
  useEffect(() => {
    if (pendingOptimistic.length === 0) return;
    const customerSegs = segments.filter((s) => s.speaker === "customer");
    setPendingOptimistic((prev) =>
      prev.filter(
        (item) =>
          !customerSegs
            .slice(item.baselineCustomerCount)
            .some((seg) => seg.text.trim() === item.text.trim())
      )
    );
  }, [segments, pendingOptimistic.length]);

  // Auto-scroll only the inner transcript container when segments or optimistic turns arrive
  useEffect(() => {
    if (segments.length === 0 && pendingOptimistic.length === 0) return;
    requestAnimationFrame(() => scrollContainerToBottom(transcriptContainerRef.current));
  }, [segments, pendingOptimistic.length]);

  // Fetch termination diagnostics if call fails
  useEffect(() => {
    if (callStatus === "failed" && session?.call_session_id && !terminationReason) {
      const timer = setTimeout(() => {
        dispatch(fetchCallDiagnostics(session.call_session_id));
      }, 500);
      return () => clearTimeout(timer);
    }
  }, [callStatus, session?.call_session_id, terminationReason, dispatch]);

  const handleTextDispatched = useCallback((id: string) => {
    setQueuedTexts((prev) => prev.filter((q) => q.id !== id));
  }, []);

  const handleMicTurnedOn = useCallback(() => {
    setSpeakerEnabled(true);
  }, []);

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

  async function startSession({
    withMic,
    initialMessage,
  }: {
    withMic: boolean;
    initialMessage?: string;
  }) {
    setConnectWithAudio(withMic);
    setSpeakerEnabled(withMic);
    setQueuedTexts([]);
    try {
      const [created, token] = await Promise.all([
        dispatch(
          startSandboxSession({
            agentId,
            languageOverride: languageOverride || null,
            initialMessage: initialMessage || null,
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
    setQueuedTexts([]);
    setPendingOptimistic([]);
    setAudioBridge(null);
    dispatch(resetCallSession());
  }

  async function handleSendText(e: React.FormEvent) {
    e.preventDefault();
    const cleanText = chatInput.trim();
    if (!cleanText || starting) return;

    const msgId = `msg-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const baselineCustomerCount =
      !session || callStatus === "failed"
        ? 0
        : segments.filter((s) => s.speaker === "customer").length;

    setChatInput("");
    setPendingOptimistic((prev) => [
      ...prev,
      { id: msgId, text: cleanText, baselineCustomerCount },
    ]);

    if (!session || callStatus === "failed") {
      if (callStatus === "failed") {
        wsRef.current?.close();
        wsRef.current = null;
        dispatch(resetCallSession());
      }
      await startSession({ withMic: false, initialMessage: cleanText });
      return;
    }

    setQueuedTexts((prev) => [...prev, { id: msgId, text: cleanText }]);
  }

  async function handleComposerMicClick() {
    if (starting) return;
    if (!session || callStatus === "failed") {
      setPendingOptimistic([]);
      await startSession({ withMic: true });
      return;
    }
    if (audioBridge) {
      await audioBridge.toggleMic();
    }
  }

  const isLive = callStatus === "in_progress";
  const isConnecting = callStatus === "connecting" || callStatus === "initiated";
  const isFailed = callStatus === "failed";
  const [connectingStalled, setConnectingStalled] = useState(false);

  useEffect(() => {
    if (!session || !isConnecting) {
      setConnectingStalled(false);
      return;
    }
    const timer = setTimeout(() => setConnectingStalled(true), 10_000);
    return () => clearTimeout(timer);
  }, [session, isConnecting]);

  // Calculate current stage index for clean 0-overflow progress dots
  const activeStageIdx = Math.max(
    0,
    STAGES.findIndex((s) => s.toUpperCase() === currentStage.toUpperCase())
  );
  const micActive = Boolean(audioBridge?.micEnabled);
  const totalTurns = segments.length + pendingOptimistic.length;

  return (
    <div className="flex h-[560px] flex-col overflow-hidden rounded-xl border border-[#e5e7eb] bg-white shadow-2xs font-sans">
      {/* Zone 1: Compact Light Header + Controls */}
      <div className="shrink-0 border-b border-[#e5e7eb] bg-white px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${
                isLive
                  ? "bg-emerald-500 animate-pulse"
                  : isConnecting
                  ? "bg-amber-400 animate-pulse"
                  : isFailed
                  ? "bg-rose-500"
                  : "bg-gray-300"
              }`}
            />
            <h2 className="truncate text-[13px] font-semibold text-gray-900">
              Voice &amp; Chat Sandbox
            </h2>
            <span className="rounded-md bg-gray-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-gray-600">
              {isLive
                ? "ON AIR"
                : isConnecting
                ? "CONNECTING"
                : isFailed
                ? "FAILED"
                : "READY"}
            </span>
          </div>

          <div className="inline-flex shrink-0 items-center gap-2 font-mono text-[11.5px] font-medium text-gray-600 tabular-nums">
            <button
              type="button"
              onClick={() => setSpeakerEnabled((prev) => !prev)}
              title={speakerEnabled ? "Mute agent audio output" : "Unmute agent audio output"}
              aria-label={speakerEnabled ? "Mute agent speaker" : "Unmute agent speaker"}
              className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-sans text-[10.5px] font-medium transition cursor-pointer ${
                speakerEnabled
                  ? "border-[#e5e7eb] bg-white text-gray-700 hover:bg-gray-50"
                  : "border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100"
              }`}
            >
              {speakerEnabled ? (
                <Volume2 className="h-3 w-3 text-emerald-600" />
              ) : (
                <VolumeX className="h-3 w-3 text-amber-600" />
              )}
              <span>{speakerEnabled ? "Audio On" : "Muted"}</span>
            </button>
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5 text-gray-400" />
              <span>{formatTime(elapsedSec)}</span>
            </span>
          </div>
        </div>

        <div className="mt-2.5 flex items-center justify-between gap-2">
          <select
            value={languageOverride}
            onChange={(e) => dispatch(setLanguageOverride(e.target.value))}
            disabled={Boolean(session)}
            aria-label="Conversation language"
            className="min-w-0 max-w-[165px] truncate rounded-lg border border-[#e5e7eb] bg-white px-2 py-1 text-[11.5px] text-gray-800 focus:border-gray-400 focus:outline-none disabled:opacity-50"
          >
            <option value="">Auto ({supportedLanguages.join("/")})</option>
            {supportedLanguages.map((lang) => (
              <option key={lang} value={lang}>
                Force: {lang}
              </option>
            ))}
          </select>

          {!session ? (
            <button
              type="button"
              onClick={() => startSession({ withMic: true })}
              disabled={starting}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-black px-3 py-1 text-[11.5px] font-medium text-white transition hover:bg-gray-800 cursor-pointer disabled:opacity-50"
            >
              <PhoneCall className="h-3.5 w-3.5" />
              <span>{starting ? "Connecting..." : "Start Voice"}</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={endTestCall}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-rose-600 px-3 py-1 text-[11.5px] font-medium text-white transition hover:bg-rose-700 cursor-pointer"
            >
              <PhoneOff className="h-3.5 w-3.5" />
              <span>End Session</span>
            </button>
          )}
        </div>

        {/* Hairline Stage Progress */}
        <div
          className="mt-2.5 flex items-center justify-between gap-3 text-[11px]"
          title={`Stage ${activeStageIdx + 1} of ${STAGES.length}: ${currentStage}`}
        >
          <span className="truncate font-medium text-gray-600">
            Stage: <span className="text-gray-900">{currentStage.replace(/_/g, " ")}</span>
          </span>
          <div className="flex shrink-0 items-center gap-1.5">
            <div className="flex items-center gap-1 w-24">
              {STAGES.map((stg, i) => (
                <div
                  key={stg}
                  className={`h-1 flex-1 rounded-full transition-colors ${
                    i === activeStageIdx
                      ? "bg-gray-900"
                      : i < activeStageIdx
                      ? "bg-emerald-500"
                      : "bg-gray-200"
                  }`}
                />
              ))}
            </div>
            <span className="font-mono text-[10px] text-gray-400">
              {activeStageIdx + 1}/{STAGES.length}
            </span>
          </div>
        </div>
      </div>

      {/* Zone 2: Pinned 1-Row Audio Controller / Error Strip (Never Clipped) */}
      {error && (
        <div className="flex shrink-0 items-center gap-2 border-b border-rose-200 bg-rose-50 px-4 py-2 text-[12px] text-rose-700">
          <AlertCircle className="h-3.5 w-3.5 shrink-0 text-rose-500" />
          <span className="truncate">{error}</span>
        </div>
      )}

      {session && (
        <div className="shrink-0">
          {callStatus === "failed" ? (
            <div className="border-b border-rose-200 bg-rose-50 p-3.5 text-[12px] text-rose-700">
              <div className="flex items-center gap-2 font-semibold text-rose-800">
                <span className="h-2 w-2 rounded-full bg-rose-600 animate-ping" />
                Session Terminated or Failed
              </div>
              <div className="mt-1.5 rounded-md border border-rose-200 bg-white p-2 font-mono text-[11px] text-rose-700 break-words">
                {terminationReason ||
                  "Connecting failed. Check AI provider credentials and LiveKit worker status."}
              </div>
              <p className="mt-2 text-[11px] text-gray-600">
                Verify STT, LLM, and TTS keys in{" "}
                <a
                  href="/settings?tab=providers"
                  className="font-medium text-gray-900 underline hover:text-gray-700"
                >
                  Settings &rarr; AI Providers
                </a>
                .
              </p>
            </div>
          ) : (
            <LiveKitRoom
              token={session.participant_token}
              serverUrl={session.livekit_url}
              connect={true}
              audio={connectWithAudio ? VOICE_AUDIO_CAPTURE_OPTIONS : false}
              video={false}
              options={VOICE_ROOM_OPTIONS}
              onDisconnected={endTestCall}
              onError={(err) => {
                console.warn("LiveKit Room Notice:", err);
              }}
            >
              <RoomAudioRenderer muted={!speakerEnabled} />
              {speakerEnabled && (
                <StartMediaButton className="mx-4 mt-2 rounded-lg border border-[#e5e7eb] bg-white px-3 py-1 text-[11.5px] font-medium text-gray-800" />
              )}
              <SafeErrorBoundary>
                <SandboxAudioController
                  agentName={agentName}
                  queuedTexts={queuedTexts}
                  onTextDispatched={handleTextDispatched}
                  onBridgeChange={setAudioBridge}
                  onMicTurnedOn={handleMicTurnedOn}
                />
              </SafeErrorBoundary>
            </LiveKitRoom>
          )}
        </div>
      )}

      {/* Zone 3: Single-Scroll Light Multimodal Chat + Voice Transcript */}
      <div
        ref={transcriptContainerRef}
        className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden overscroll-contain bg-[#fbfbfc] p-4"
      >
        <div className="mb-3 flex items-center justify-between text-[11px] text-gray-500">
          <span className="font-semibold uppercase tracking-wider text-gray-500">
            Live Conversation
          </span>
          <span className="font-mono text-[10.5px] text-gray-400">
            {totalTurns} {totalTurns === 1 ? "turn" : "turns"}
          </span>
        </div>

        {totalTurns === 0 ? (
          <div className="flex flex-col items-center justify-center py-8 text-center">
            {!session ? (
              <button
                type="button"
                onClick={() => startSession({ withMic: true })}
                disabled={starting}
                aria-label={`Start voice session with ${agentName}`}
                className="group relative mb-4 flex h-16 w-16 items-center justify-center rounded-full border border-[#e5e7eb] bg-white shadow-2xs transition hover:border-gray-400 hover:shadow-xs cursor-pointer disabled:opacity-50"
              >
                <span className="absolute inset-1 rounded-full border border-gray-100 transition group-hover:scale-105" />
                <Mic className="h-6 w-6 text-gray-700 transition group-hover:text-black" />
              </button>
            ) : (
              <div className="relative mb-4 flex h-16 w-16 items-center justify-center rounded-full border border-emerald-200 bg-emerald-50/70 shadow-2xs">
                <span className="absolute inset-0 rounded-full border border-emerald-300/60 animate-ping" />
                <Mic className="h-6 w-6 text-emerald-700" />
              </div>
            )}
            <p className="text-[13px] font-medium text-gray-900">
              {session
                ? isLive
                  ? `Connected — speak or type to ${agentName}`
                  : `Connecting session with ${agentName}...`
                : `Talk or type to test ${agentName}`}
            </p>
            <p className="mt-1 max-w-xs text-[11.5px] text-gray-500 leading-relaxed">
              {session
                ? connectingStalled && isConnecting
                  ? "Still waiting for voice worker — ensure voice_worker is running."
                  : "Speak on mic, type below, or switch between both in the same conversation."
                : "Type a message below to chat silently, or tap the mic to talk over live WebRTC audio."}
            </p>
          </div>
        ) : (
          <div className="space-y-2.5">
            {segments.map((seg) => {
              const isAgent = seg.speaker === "agent";
              const timeOffset = (seg.timestamp_ms / 1000).toFixed(1);

              return (
                <div
                  key={seg.id}
                  className={`flex flex-col ${isAgent ? "items-start" : "items-end"}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-[12.5px] shadow-2xs ${
                      isAgent
                        ? "rounded-tl-xs border border-[#e5e7eb] bg-white text-gray-800"
                        : "rounded-tr-xs bg-black text-white"
                    }`}
                  >
                    <div
                      className={`mb-1 flex items-center justify-between gap-4 border-b pb-1 text-[10px] font-medium ${
                        isAgent
                          ? "border-gray-100 text-gray-400"
                          : "border-white/15 text-gray-300"
                      }`}
                    >
                      <span className="font-semibold tracking-wide">
                        {isAgent ? agentName : "You"}
                      </span>
                      <span className="font-mono text-[9.5px] opacity-80">
                        +{timeOffset}s{seg.was_interrupted ? " · interrupted" : ""}
                      </span>
                    </div>
                    <p className="leading-relaxed whitespace-pre-wrap">{seg.text}</p>
                  </div>
                </div>
              );
            })}

            {pendingOptimistic.map((opt) => (
              <div key={opt.id} className="flex flex-col items-end">
                <div className="max-w-[88%] rounded-2xl rounded-tr-xs bg-black/85 px-3.5 py-2.5 text-[12.5px] text-white shadow-2xs">
                  <div className="mb-1 flex items-center justify-between gap-4 border-b border-white/15 pb-1 text-[10px] font-medium text-gray-300">
                    <span className="font-semibold tracking-wide">You</span>
                    <span className="font-mono text-[9.5px] opacity-80">sending...</span>
                  </div>
                  <p className="leading-relaxed whitespace-pre-wrap">{opt.text}</p>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Zone 4: Pinned Unified Chat + Mic Composer Bar */}
      <form
        onSubmit={handleSendText}
        className="flex shrink-0 items-center gap-2 border-t border-[#e5e7eb] bg-white p-3"
      >
        <input
          type="text"
          value={chatInput}
          onChange={(e) => setChatInput(e.target.value)}
          disabled={starting}
          placeholder={
            micActive
              ? `Listening on mic — or type to ${agentName}...`
              : `Message ${agentName} or tap mic to talk...`
          }
          className="min-w-0 flex-1 rounded-lg border border-gray-200 px-3 py-1.5 text-[12.5px] focus:border-gray-400 focus:outline-none disabled:bg-gray-50"
        />
        <button
          type="button"
          onClick={handleComposerMicClick}
          disabled={starting}
          title={
            !session || isFailed
              ? "Start voice session with microphone"
              : micActive
              ? "Mute microphone (stay in session to chat)"
              : "Unmute microphone to speak"
          }
          aria-label={micActive ? "Mute microphone" : "Enable microphone"}
          className={`inline-flex shrink-0 items-center justify-center rounded-lg border p-1.5 transition cursor-pointer disabled:opacity-50 ${
            micActive
              ? "border-emerald-300 bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
              : "border-gray-200 bg-white text-gray-600 hover:bg-gray-50 hover:text-gray-900"
          }`}
        >
          {micActive ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />}
        </button>
        <button
          type="submit"
          disabled={starting || !chatInput.trim()}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-black px-3 py-1.5 text-[12px] font-medium text-white hover:bg-gray-800 disabled:opacity-50 cursor-pointer"
        >
          <Send className="h-3.5 w-3.5" />
          <span>{starting ? "..." : "Send"}</span>
        </button>
      </form>
    </div>
  );
}
