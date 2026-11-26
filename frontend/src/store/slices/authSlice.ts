import { createSlice, createAsyncThunk, type PayloadAction } from "@reduxjs/toolkit";
import {
  axiosClient,
  getActiveToken,
  extractErrorMessage,
} from "@/lib/axiosClient";
import type { AuthMeResponse, Organization, User } from "@/lib/types";

export interface AuthState {
  user: User | null;
  organization: Organization | null;
  isAuthenticated: boolean;
  loading: boolean;
  error: string | null;
}

const initialState: AuthState = {
  user: null,
  organization: null,
  isAuthenticated: false,
  loading: true,
  error: null,
};

// Async Thunk: Fetch Current Authenticated User (via Clerk session)
export const fetchCurrentUser = createAsyncThunk<
  AuthMeResponse,
  void,
  { rejectValue: string }
>("auth/fetchCurrentUser", async (_, { rejectWithValue }) => {
  try {
    const token = await getActiveToken();
    if (!token) {
      return rejectWithValue("No active Clerk session found");
    }
    const { data } = await axiosClient.get<AuthMeResponse>("/auth/me");
    return data;
  } catch (error) {
    return rejectWithValue(extractErrorMessage(error, "Failed to authenticate session"));
  }
});

export const authSlice = createSlice({
  name: "auth",
  initialState,
  reducers: {
    clearAuthError: (state) => {
      state.error = null;
    },
    resetAuthState: (state) => {
      state.user = null;
      state.organization = null;
      state.isAuthenticated = false;
      state.loading = false;
      state.error = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchCurrentUser.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(fetchCurrentUser.fulfilled, (state, action: PayloadAction<AuthMeResponse>) => {
        state.user = action.payload.user;
        state.organization = action.payload.organization;
        state.isAuthenticated = true;
        state.loading = false;
        state.error = null;
      })
      .addCase(fetchCurrentUser.rejected, (state, action) => {
        state.user = null;
        state.organization = null;
        state.isAuthenticated = false;
        state.loading = false;
        state.error = action.payload ?? null;
      });
  },
});

export const { clearAuthError, resetAuthState } = authSlice.actions;
export default authSlice.reducer;
