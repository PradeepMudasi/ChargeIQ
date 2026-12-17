import { QueryClient } from '@tanstack/react-query';
import createClient from 'openapi-fetch';
import type { paths } from './schema';

type ErrorBody = { code: string; message: string; dataset?: string; details?: unknown };

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly body: ErrorBody) {
    super(body.message);
    this.name = 'ApiError';
  }
}

const messages: Record<string, string> = {
  network_error: 'ChargeIQ could not reach the API. Check the connection and try again.',
  server_busy: 'ChargeIQ is busy. Try again in a moment.',
  providers_disabled: 'Live providers are disabled.',
  provider_unconfigured: 'A live provider is missing its server configuration.',
  invalid_response: 'ChargeIQ received an unexpected response.',
};

function isErrorBody(value: unknown): value is ErrorBody {
  return Boolean(value && typeof value === 'object' && 'code' in value && 'message' in value
    && typeof value.code === 'string' && typeof value.message === 'string');
}

export const api = createClient<paths>({
  baseUrl: (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1').replace(/\/+$/, ''),
  credentials: 'omit',
  async fetch(request) {
    try {
      return await fetch(request);
    } catch (error) {
      if (request.signal.aborted) throw error;
      throw new ApiError(0, { code: 'network_error', message: messages.network_error! });
    }
  },
});

api.use({
  async onResponse({ response, schemaPath }) {
    if (response.ok) return;
    const payload: unknown = await response.clone().json().catch(() => null);
    if (payload && typeof payload === 'object') {
      // Readiness can include an error alongside a usable capability inventory.
      if (schemaPath === '/ready' && response.status === 503 && 'capabilities' in payload
        && 'status' in payload && (payload.status === 'degraded' || payload.status === 'unavailable')) return;
      if ('error' in payload && isErrorBody(payload.error)) {
        throw new ApiError(response.status, {
          ...payload.error,
          message: messages[payload.error.code] ?? payload.error.message,
        });
      }
    }

    throw new ApiError(response.status, { code: 'invalid_response', message: messages.invalid_response! });
  },
});

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      retry: (count, error) => count < 2 && error instanceof ApiError && error.body.code === 'server_busy',
      retryDelay: (attempt) => 350 * 2 ** attempt + Math.random() * 150,
    },
    mutations: { retry: false },
  },
});
