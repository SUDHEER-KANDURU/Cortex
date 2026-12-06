// =============================================================================
// Cortex API Client
// Axios instance configured to talk exclusively to the local FastAPI backend.
// =============================================================================

import axios, { AxiosError } from 'axios';

export const apiClient = axios.create({
  baseURL: `/api/v1`,
  headers: { 'Content-Type': 'application/json' },
  timeout: 30_000,
});

apiClient.interceptors.response.use(
  response => response,
  (error: AxiosError<{ detail?: string; message?: string; error?: string; retry_after?: number }>) => {
    const status = error.response?.status ?? 0;

    // ── Handle 429 Rate Limit responses with user-friendly messages ──────
    if (status === 429) {
      const data = error.response?.data;
      const rateLimitMessage = data?.message ?? 'Too many requests. Please try again shortly.';
      const normalized = new Error(rateLimitMessage) as Error & {
        status: number;
        retryAfter: number;
        isRateLimited: boolean;
      };
      normalized.status = 429;
      normalized.retryAfter = data?.retry_after ?? 10;
      normalized.isRateLimited = true;
      return Promise.reject(normalized);
    }

    const detail = error.response?.data?.detail;
    const message =
      detail ?? error.message ?? 'An unexpected error occurred. Is the Cortex backend running?';
    const normalized = new Error(message) as Error & { status: number };
    normalized.status = status;
    Object.assign(normalized, { config: error.config });
    return Promise.reject(normalized);
  },
);
