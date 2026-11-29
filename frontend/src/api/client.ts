import type { OAuthTokenResponse, CreateProductRequest, CreateProductResponse } from '../types/api';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export interface TokenAccessor {
  getAccessToken: () => string | null;
  refreshAccessToken: () => Promise<OAuthTokenResponse | null>;
}

let tokenAccessor: TokenAccessor | null = null;

export function registerTokenAccessor(accessor: TokenAccessor): void {
  tokenAccessor = accessor;
}

function parseErrorMessage(body: unknown, status: number): string {
  if (typeof body === 'string' && body) return body;
  if (body && typeof body === 'object') {
    const obj = body as Record<string, unknown>;
    if (typeof obj.detail === 'string') return obj.detail;
    if (obj.detail && typeof obj.detail === 'object') {
      const d = obj.detail as Record<string, unknown>;
      if (typeof d.message === 'string') return d.message;
      if (typeof d.error_description === 'string') return d.error_description;
      if (typeof d.error === 'string') return d.error;
    }
    if (typeof obj.message === 'string') return obj.message;
  }
  return `Request failed with HTTP ${status}`;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  retryOn401 = true,
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  const accessToken = tokenAccessor?.getAccessToken();
  if (accessToken && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${accessToken}`);
  }

  const response = await fetch(path, {
    ...options,
    headers,
  });

  if (response.status === 401 && retryOn401 && tokenAccessor) {
    const refreshed = await tokenAccessor.refreshAccessToken();
    if (refreshed?.access_token) {
      headers.set('Authorization', `Bearer ${refreshed.access_token}`);
      const retryResp = await fetch(path, { ...options, headers });
      if (!retryResp.ok) {
        const errBody = await retryResp.json().catch(() => null);
        throw new ApiError(retryResp.status, parseErrorMessage(errBody, retryResp.status), errBody);
      }
      return (await retryResp.json()) as T;
    }
  }

  if (!response.ok) {
    const errBody = await response.json().catch(() => null);
    throw new ApiError(response.status, parseErrorMessage(errBody, response.status), errBody);
  }

  return (await response.json()) as T;
}

/** Shared helper for the create-your-product flow. */
export async function createProduct(
  request: CreateProductRequest,
): Promise<CreateProductResponse> {
  const data = await apiFetch<CreateProductResponse>('/api/products/create', {
    method: 'POST',
    body: JSON.stringify(request),
  });
  return data;
}
