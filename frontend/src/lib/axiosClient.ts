import axios, { type AxiosError, type InternalAxiosRequestConfig } from "axios";

declare global {
  interface Window {
    Clerk?: {
      session?: {
        getToken: (options?: { skipCache?: boolean }) => Promise<string | null>;
      };
      user?: unknown;
    };
  }
}

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL;
if (!apiBase) throw new Error("NEXT_PUBLIC_API_BASE_URL is required");
export const API_BASE = apiBase.replace(/\/$/, "");

/**
 * Retrieve active authentication token from Clerk session or Clerk __session cookie.
 */
export async function getActiveToken(skipCache = false): Promise<string | null> {
  if (typeof window === "undefined") return null;

  // 1. Clerk SDK Session Token
  try {
    if (window.Clerk?.session?.getToken) {
      const token = await window.Clerk.session.getToken({ skipCache });
      if (token) return token;
    }
  } catch {
    // ignore
  }

  // 2. Clerk __session Cookie
  const match = document.cookie.match(/(?:^|;\s*)__session=([^;]+)/);
  if (match && match[1]) {
    return match[1];
  }

  return null;
}

export function buildWsUrl(path: string, tokenOverride?: string | null): string {
  let token = tokenOverride || "";
  if (!token && typeof window !== "undefined") {
    const match = document.cookie.match(/(?:^|;\s*)__session=([^;]+)/);
    if (match && match[1]) {
      token = match[1];
    }
  }
  const wsBase = API_BASE.replace(/^http/i, "ws");
  const separator = path.includes("?") ? "&" : "?";
  return `${wsBase}${path}${token ? `${separator}token=${encodeURIComponent(token)}` : ""}`;
}

// Create custom Axios instance
export const axiosClient = axios.create({
  baseURL: API_BASE,
  timeout: 20000,
  headers: {
    "Content-Type": "application/json",
  },
});

// Request Interceptor: Inject Clerk RS256 Bearer Token
axiosClient.interceptors.request.use(
  async (config: InternalAxiosRequestConfig) => {
    const token = await getActiveToken();
    if (token && config.headers) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// Response Interceptor: If 401, retry once with fresh Clerk token
axiosClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const originalRequest = error.config as InternalAxiosRequestConfig & {
      _retry?: boolean;
    };

    if (error.response?.status === 401 && originalRequest && !originalRequest._retry) {
      originalRequest._retry = true;
      const freshToken = await getActiveToken(true);
      if (freshToken && originalRequest.headers) {
        originalRequest.headers.Authorization = `Bearer ${freshToken}`;
        return axiosClient(originalRequest);
      }
    }

    return Promise.reject(error);
  }
);

export function extractErrorMessage(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as Record<string, unknown> | undefined;
    const errObj = data?.error as Record<string, unknown> | undefined;
    const detail =
      (typeof errObj?.message === "string" ? errObj.message : undefined) ??
      (typeof data?.detail === "string" ? data.detail : undefined) ??
      (typeof data?.message === "string" ? data.message : undefined);
    if (typeof detail === "string") return detail;
    if (Array.isArray(data?.detail) && data?.detail[0]?.msg) return String(data.detail[0].msg);
  }
  if (error instanceof Error) {
    return error.message;
  }
  return fallback;
}
