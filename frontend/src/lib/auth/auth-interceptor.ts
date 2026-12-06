import { apiClient } from '@/lib/api/client';
import { refreshTokens } from '@/lib/api/auth';

let refreshInFlight: Promise<void> | undefined;

export function refreshSession(): Promise<void> {
  refreshInFlight ??= refreshTokens().finally(() => {
    refreshInFlight = undefined;
  });
  return refreshInFlight;
}

export function installAuthInterceptors(): void {
  apiClient.interceptors.response.use(undefined, async error => {
    const request = error.config;
    if ((error.response?.status ?? error.status) !== 401 || !request || request._retry ||
        request.url?.startsWith('/auth/') && request.url !== '/auth/me') {
      throw error;
    }
    request._retry = true;
    await refreshSession();
    return apiClient(request);
  });
}
