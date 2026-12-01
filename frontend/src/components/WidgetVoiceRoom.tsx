"use client";

import { LiveKitRoom, RoomAudioRenderer, StartMediaButton } from "@livekit/components-react";
import "@livekit/components-styles";
import { PhoneOff } from "lucide-react";
import { VOICE_AUDIO_CAPTURE_OPTIONS, VOICE_ROOM_OPTIONS } from "@/lib/livekit";

interface WidgetVoiceRoomProps {
  token: string;
  serverUrl: string;
  onDisconnected: () => void;
}

/** Lazy-loaded LiveKit voice room for the public website widget. */
export function WidgetVoiceRoom({ token, serverUrl, onDisconnected }: WidgetVoiceRoomProps) {
  return (
    <LiveKitRoom
      token={token}
      serverUrl={serverUrl}
      connect={true}
      audio={VOICE_AUDIO_CAPTURE_OPTIONS}
      video={false}
      options={VOICE_ROOM_OPTIONS}
      onDisconnected={onDisconnected}
      className="flex flex-col items-center gap-3"
    >
      <RoomAudioRenderer />
      <div className="flex items-center gap-2 rounded-full bg-emerald-50 border border-emerald-200 px-4 py-1.5 text-[12px] font-medium text-emerald-700">
        <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
        Live Voice Connected
      </div>
      <StartMediaButton
        label="Enable Audio Playback"
        className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-[12px]"
      />
      <button
        type="button"
        onClick={onDisconnected}
        className="mt-2 inline-flex items-center gap-1.5 rounded-full bg-rose-600 px-5 py-2 text-[12px] font-medium text-white hover:bg-rose-700 cursor-pointer"
      >
        <PhoneOff className="h-4 w-4" />
        End Call
      </button>
    </LiveKitRoom>
  );
}
