import { configureStore } from "@reduxjs/toolkit";
import authReducer from "./slices/authSlice";
import callReducer from "./slices/callSlice";
import agentReducer from "./slices/agentSlice";

export const store = configureStore({
  reducer: {
    auth: authReducer,
    call: callReducer,
    agent: agentReducer,
  },
  middleware: (getDefaultMiddleware) =>
    getDefaultMiddleware({
      serializableCheck: false, // Allows flexible date strings and timestamps
    }),
});

export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
