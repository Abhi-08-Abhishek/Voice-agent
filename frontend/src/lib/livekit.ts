import type { AudioCaptureOptions, RoomOptions } from "livekit-client";

/** Shared mono + WebRTC AEC/NS/AGC defaults for both laptop array mics and external headsets. */
export const VOICE_AUDIO_CAPTURE_OPTIONS: AudioCaptureOptions = {
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
  channelCount: 1,
};

export const VOICE_ROOM_OPTIONS: RoomOptions = {
  audioCaptureDefaults: VOICE_AUDIO_CAPTURE_OPTIONS,
  stopLocalTrackOnUnpublish: true,
};
