import { createSlice, createAsyncThunk, type PayloadAction } from "@reduxjs/toolkit";
import { axiosClient, extractErrorMessage } from "@/lib/axiosClient";
import type { SandboxSession, TranscriptSegment } from "@/lib/types";

export interface CallState {
  session: SandboxSession | null;
  callStatus: "idle" | "connecting" | "in_progress" | "failed" | string;
  currentStage: string;
  terminationReason: string | null;
  segments: TranscriptSegment[];
  elapsedSec: number;
  languageOverride: string;
  starting: boolean;
  error: string | null;
}

const initialState: CallState = {
  session: null,
  callStatus: "idle",
  currentStage: "INTRODUCTION",
  terminationReason: null,
  segments: [],
  elapsedSec: 0,
  languageOverride: "",
  starting: false,
  error: null,
};

// Async Thunk: Start WebRTC Sandbox Call Session
export const startSandboxSession = createAsyncThunk<
  SandboxSession,
  { agentId: string; participantName?: string; languageOverride?: string | null },
  { rejectValue: string }
>("call/startSandboxSession", async (payload, { rejectWithValue }) => {
  try {
    const { data } = await axiosClient.post<SandboxSession>("/sandbox/session", {
      agent_id: payload.agentId,
      participant_name: payload.participantName || "Studio Tester",
      language_override: payload.languageOverride || null,
    });
    return data;
  } catch (error) {
    return rejectWithValue(
      extractErrorMessage(error, "Unable to start WebRTC test call session")
    );
  }
});

// Async Thunk: Fetch Call Diagnostics on Failure
export const fetchCallDiagnostics = createAsyncThunk<
  { termination_reason?: string | null },
  string,
  { rejectValue: string }
>("call/fetchCallDiagnostics", async (callSessionId, { rejectWithValue }) => {
  try {
    const { data } = await axiosClient.get<{ termination_reason?: string | null }>(
      `/calls/${callSessionId}`
    );
    return data;
  } catch (error) {
    return rejectWithValue(extractErrorMessage(error, "Failed to fetch diagnostics"));
  }
});

export const callSlice = createSlice({
  name: "call",
  initialState,
  reducers: {
    setLanguageOverride: (state, action: PayloadAction<string>) => {
      state.languageOverride = action.payload;
    },
    setCallStatus: (state, action: PayloadAction<string>) => {
      state.callStatus = action.payload;
      if (action.payload !== "in_progress" && action.payload !== "connecting") {
        // preserve timer if needed or reset when idle
      }
    },
    setCurrentStage: (state, action: PayloadAction<string>) => {
      state.currentStage = action.payload;
    },
    setTerminationReason: (state, action: PayloadAction<string | null>) => {
      state.terminationReason = action.payload;
    },
    setSegments: (state, action: PayloadAction<TranscriptSegment[]>) => {
      state.segments = action.payload;
    },
    appendOrUpdateSegment: (state, action: PayloadAction<TranscriptSegment>) => {
      const idx = state.segments.findIndex((s) => s.id === action.payload.id);
      if (idx >= 0) {
        state.segments[idx] = action.payload;
      } else {
        state.segments.push(action.payload);
      }
    },
    incrementElapsedSec: (state) => {
      state.elapsedSec += 1;
    },
    resetElapsedSec: (state) => {
      state.elapsedSec = 0;
    },
    setError: (state, action: PayloadAction<string | null>) => {
      state.error = action.payload;
    },
    resetCallSession: (state) => {
      state.session = null;
      state.callStatus = "idle";
      state.elapsedSec = 0;
      state.error = null;
    },
  },
  extraReducers: (builder) => {
    // startSandboxSession
    builder
      .addCase(startSandboxSession.pending, (state) => {
        state.starting = true;
        state.error = null;
        state.terminationReason = null;
        state.segments = [];
        state.elapsedSec = 0;
      })
      .addCase(startSandboxSession.fulfilled, (state, action) => {
        state.starting = false;
        state.session = action.payload;
        state.callStatus = "connecting";
        state.currentStage = "INTRODUCTION";
        state.error = null;
      })
      .addCase(startSandboxSession.rejected, (state, action) => {
        state.starting = false;
        state.session = null;
        state.callStatus = "idle";
        state.error = action.payload ?? "Failed to start call";
      });

    // fetchCallDiagnostics
    builder.addCase(fetchCallDiagnostics.fulfilled, (state, action) => {
      if (action.payload.termination_reason) {
        state.terminationReason = action.payload.termination_reason;
      }
    });
  },
});

export const {
  setLanguageOverride,
  setCallStatus,
  setCurrentStage,
  setTerminationReason,
  setSegments,
  appendOrUpdateSegment,
  incrementElapsedSec,
  resetElapsedSec,
  setError,
  resetCallSession,
} = callSlice.actions;

export default callSlice.reducer;
