import { createSlice, createAsyncThunk, type PayloadAction } from "@reduxjs/toolkit";
import { axiosClient, extractErrorMessage } from "@/lib/axiosClient";
import type { Agent, AgentVersion, AgentVersionConfig } from "@/lib/types";

export interface AgentState {
  agents: Agent[];
  currentAgent: Agent | null;
  versions: AgentVersion[];
  loading: boolean;
  publishingId: string | null;
  deletingVersionId: string | null;
  error: string | null;
  notice: string | null;
}

const initialState: AgentState = {
  agents: [],
  currentAgent: null,
  versions: [],
  loading: false,
  publishingId: null,
  deletingVersionId: null,
  error: null,
  notice: null,
};

// Async Thunks
export const fetchAgents = createAsyncThunk<
  Agent[],
  void,
  { rejectValue: string }
>("agent/fetchAgents", async (_, { rejectWithValue }) => {
  try {
    const { data } = await axiosClient.get<Agent[]>("/agents");
    return data;
  } catch (error) {
    return rejectWithValue(extractErrorMessage(error, "Failed to load agents"));
  }
});

export const fetchAgentDetails = createAsyncThunk<
  { agent: Agent; versions: AgentVersion[] },
  string,
  { rejectValue: string }
>("agent/fetchAgentDetails", async (agentId, { rejectWithValue }) => {
  try {
    const [agentRes, versionsRes] = await Promise.all([
      axiosClient.get<Agent>(`/agents/${agentId}`),
      axiosClient.get<AgentVersion[]>(`/agents/${agentId}/versions`),
    ]);
    return { agent: agentRes.data, versions: versionsRes.data };
  } catch (error) {
    return rejectWithValue(extractErrorMessage(error, "Failed to load agent configuration"));
  }
});

export const updateAgentConfig = createAsyncThunk<
  { agent: Agent; versions: AgentVersion[] },
  {
    agentId: string;
    payload: {
      name: string;
      description?: string;
      status?: string;
      config?: Partial<AgentVersionConfig>;
    };
  },
  { rejectValue: string }
>("agent/updateAgentConfig", async ({ agentId, payload }, { rejectWithValue, dispatch }) => {
  try {
    await axiosClient.put(`/agents/${agentId}`, payload);
    const updated = await dispatch(fetchAgentDetails(agentId)).unwrap();
    return updated;
  } catch (error) {
    return rejectWithValue(extractErrorMessage(error, "Failed to update agent"));
  }
});

export const publishAgentVersion = createAsyncThunk<
  { agent: Agent; versions: AgentVersion[] },
  { agentId: string; versionId: string },
  { rejectValue: string }
>("agent/publishAgentVersion", async ({ agentId, versionId }, { rejectWithValue, dispatch }) => {
  try {
    await axiosClient.post(`/agents/${agentId}/versions/${versionId}/publish`);
    const updated = await dispatch(fetchAgentDetails(agentId)).unwrap();
    return updated;
  } catch (error) {
    return rejectWithValue(extractErrorMessage(error, "Failed to activate version"));
  }
});

export const deleteAgentVersion = createAsyncThunk<
  { agent: Agent; versions: AgentVersion[] },
  { agentId: string; versionId: string },
  { rejectValue: string }
>("agent/deleteAgentVersion", async ({ agentId, versionId }, { rejectWithValue, dispatch }) => {
  try {
    await axiosClient.delete(`/agents/${agentId}/versions/${versionId}`);
    const updated = await dispatch(fetchAgentDetails(agentId)).unwrap();
    return updated;
  } catch (error) {
    return rejectWithValue(extractErrorMessage(error, "Failed to delete version"));
  }
});

export const agentSlice = createSlice({
  name: "agent",
  initialState,
  reducers: {
    clearAgentNotice: (state) => {
      state.notice = null;
    },
    clearAgentError: (state) => {
      state.error = null;
    },
    setNotice: (state, action: PayloadAction<string | null>) => {
      state.notice = action.payload;
    },
  },
  extraReducers: (builder) => {
    // fetchAgents
    builder
      .addCase(fetchAgents.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(fetchAgents.fulfilled, (state, action) => {
        state.loading = false;
        state.agents = action.payload;
      })
      .addCase(fetchAgents.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload ?? "Failed to load agents";
      });

    // fetchAgentDetails
    builder
      .addCase(fetchAgentDetails.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(fetchAgentDetails.fulfilled, (state, action) => {
        state.loading = false;
        state.currentAgent = action.payload.agent;
        state.versions = action.payload.versions;
      })
      .addCase(fetchAgentDetails.rejected, (state, action) => {
        state.loading = false;
        state.error = action.payload ?? "Failed to load agent details";
      });

    // updateAgentConfig
    builder
      .addCase(updateAgentConfig.pending, (state) => {
        state.error = null;
        state.notice = null;
      })
      .addCase(updateAgentConfig.fulfilled, (state, action) => {
        state.currentAgent = action.payload.agent;
        state.versions = action.payload.versions;
        state.notice = "Agent configuration updated and new version created successfully.";
      })
      .addCase(updateAgentConfig.rejected, (state, action) => {
        state.error = action.payload ?? "Failed to update agent";
      });

    // publishAgentVersion
    builder
      .addCase(publishAgentVersion.pending, (state, action) => {
        state.publishingId = action.meta.arg.versionId;
        state.error = null;
        state.notice = null;
      })
      .addCase(publishAgentVersion.fulfilled, (state, action) => {
        state.publishingId = null;
        state.currentAgent = action.payload.agent;
        state.versions = action.payload.versions;
        state.notice = "Active version switched successfully.";
      })
      .addCase(publishAgentVersion.rejected, (state, action) => {
        state.publishingId = null;
        state.error = action.payload ?? "Failed to activate version";
      });

    // deleteAgentVersion
    builder
      .addCase(deleteAgentVersion.pending, (state, action) => {
        state.deletingVersionId = action.meta.arg.versionId;
        state.error = null;
        state.notice = null;
      })
      .addCase(deleteAgentVersion.fulfilled, (state, action) => {
        state.deletingVersionId = null;
        state.currentAgent = action.payload.agent;
        state.versions = action.payload.versions;
        state.notice = "Version deleted successfully.";
      })
      .addCase(deleteAgentVersion.rejected, (state, action) => {
        state.deletingVersionId = null;
        state.error = action.payload ?? "Failed to delete version";
      });
  },
});

export const { clearAgentNotice, clearAgentError, setNotice } = agentSlice.actions;
export default agentSlice.reducer;
