"use client";

import React, { useState } from "react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  VoiceAssistantControlBar,
  useLocalParticipant,
} from "@livekit/components-react";
import "@livekit/components-styles";
import { Headphones, MessageSquare, ShieldAlert, UserCheck } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { VOICE_AUDIO_CAPTURE_OPTIONS, VOICE_ROOM_OPTIONS } from "@/lib/livekit";

interface SupervisorLiveKitPanelProps {
  session: {
    token: string;
    url: string;
    roomName: string;
  };
  callId?: string;
  onDisconnected: () => void;
}

function SupervisorControlDeck({ callId }: { callId?: string }) {
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const [whisperText, setWhisperText] = useState("");
  const [whispering, setWhispering] = useState(false);
  const [whisperNotice, setWhisperNotice] = useState<string | null>(null);
  const [isTakenOver, setIsTakenOver] = useState(false);
  const [takeoverBusy, setTakeoverBusy] = useState(false);

  async function handleSendWhisper(e: React.FormEvent) {
    e.preventDefault();
    if (!callId || !whisperText.trim()) return;
    setWhispering(true);
    setWhisperNotice(null);
    try {
      await apiFetch<{ success: boolean; message: string }>(`/calls/${callId}/whisper`, {
        method: "POST",
        body: JSON.stringify({ guidance: whisperText.trim() }),
      });
      setWhisperNotice("Whisper guidance delivered to AI agent context!");
      setWhisperText("");
      setTimeout(() => setWhisperNotice(null), 4000);
    } catch (err) {
      setWhisperNotice(err instanceof Error ? err.message : "Failed to deliver whisper");
    } finally {
      setWhispering(false);
    }
  }

  async function handleTakeover() {
    if (!callId) return;
    setTakeoverBusy(true);
    try {
      await apiFetch<{ success: boolean; message: string }>(`/calls/${callId}/takeover`, {
        method: "POST",
      });
      setIsTakenOver(true);
      // Unmute supervisor microphone so customer hears the supervisor
      if (localParticipant && !isMicrophoneEnabled) {
        await localParticipant.setMicrophoneEnabled(true);
      }
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to takeover call");
    } finally {
      setTakeoverBusy(false);
    }
  }

  return (
    <div className="space-y-4 pt-2">
      {/* Status Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700 pb-3">
        <div className="flex items-center gap-2">
          <span
            className={`h-2.5 w-2.5 rounded-full ${
              isTakenOver ? "bg-amber-400 animate-pulse" : "bg-emerald-400"
            }`}
          />
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            {isTakenOver ? "Human Takeover Active" : "Silent Monitor Mode (Listening)"}
          </span>
        </div>

        {!isTakenOver ? (
          <button
            type="button"
            disabled={takeoverBusy || !callId}
            onClick={handleTakeover}
            className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-red-700 disabled:opacity-50"
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            {takeoverBusy ? "Taking over..." : "Take Over Call (Mute AI)"}
          </button>
        ) : (
          <div className="inline-flex items-center gap-1.5 rounded-md bg-amber-500/20 px-2.5 py-1 text-xs font-medium text-amber-300 border border-amber-500/40">
            <UserCheck className="h-3.5 w-3.5" />
            You are speaking directly with customer
          </div>
        )}
      </div>

      {/* Whisper Input Form */}
      {!isTakenOver && callId && (
        <form onSubmit={handleSendWhisper} className="space-y-2">
          <label className="flex items-center gap-1.5 text-xs font-medium text-slate-300">
            <MessageSquare className="h-3.5 w-3.5 text-blue-400" />
            <span>Whisper Coaching to AI Agent (Private guidance, customer will NOT hear this)</span>
          </label>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={whisperText}
              onChange={(e) => setWhisperText(e.target.value)}
              placeholder="e.g. Offer 15% annual discount if they commit today..."
              className="flex-1 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-white placeholder-slate-400 focus:border-blue-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={whispering || !whisperText.trim()}
              className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {whispering ? "Injecting..." : "Send Whisper"}
            </button>
          </div>
          {whisperNotice && (
            <p className="text-[11px] font-medium text-emerald-400">
              {whisperNotice}
            </p>
          )}
        </form>
      )}

      {/* Voice Assistant Audio Control Bar */}
      <div className="rounded-lg bg-slate-800/80 p-2 flex items-center justify-between">
        <span className="text-[11px] text-slate-400 flex items-center gap-1">
          <Headphones className="h-3 w-3 text-slate-400" />
          Supervisor Audio Controls
        </span>
        <VoiceAssistantControlBar saveUserChoices={true} />
      </div>
    </div>
  );
}

export function SupervisorLiveKitPanel({
  session,
  callId,
  onDisconnected,
}: SupervisorLiveKitPanelProps) {
  return (
    <LiveKitRoom
      token={session.token}
      serverUrl={session.url}
      connect={true}
      audio={VOICE_AUDIO_CAPTURE_OPTIONS}
      video={false}
      options={VOICE_ROOM_OPTIONS}
      onDisconnected={onDisconnected}
      onError={(err) => {
        console.warn("Supervisor LiveKit Room Notice:", err);
      }}
      className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-white shadow-md"
    >
      <RoomAudioRenderer />
      <SupervisorControlDeck callId={callId} />
    </LiveKitRoom>
  );
}
