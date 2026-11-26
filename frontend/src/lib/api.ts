import axios from "axios";
import {
  axiosClient,
  extractErrorMessage,
  getActiveToken,
  buildWsUrl,
  API_BASE,
} from "./axiosClient";

export {
  axiosClient,
  extractErrorMessage,
  getActiveToken,
  buildWsUrl,
  API_BASE,
};

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code = "api_error") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export function clearApiCache(): void {
  // Maintained for compatibility
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const method = (options.method || "GET").toLowerCase();
  let data: unknown = undefined;

  if (options.body) {
    if (typeof options.body === "string") {
      try {
        data = JSON.parse(options.body);
      } catch {
        data = options.body;
      }
    } else {
      data = options.body;
    }
  }

  try {
    const response = await axiosClient.request<T>({
      url: path,
      method,
      data,
      headers: options.headers as Record<string, string>,
    });
    return response.data;
  } catch (err: unknown) {
    if (axios.isAxiosError(err)) {
      const status = err.response?.status || 500;
      const msg = extractErrorMessage(err, err.message || "Network request failed");
      const code = (err.response?.data as { code?: string })?.code || "api_error";
      throw new ApiError(msg, status, code);
    }
    throw new ApiError(
      err instanceof Error ? err.message : "Network request failed",
      500,
      "unknown_error"
    );
  }
}
