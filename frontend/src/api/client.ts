import type {
  CreateProductRequest,
  CreateProductResponse,
  AppStoreApp,
  AppStoreBoard,
  AppStoreCheckResult,
  AppStoreMarket,
  AppStoreOpportunityScan,
  AppStoreQueryResult,
  AppStoreTermDetail,
} from '../types/api';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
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

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetch(path, {
    ...options,
    headers,
  });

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

/** App Store market intelligence (measured data only; nulls stay null). */
export async function fetchAppStoreMarkets(): Promise<AppStoreMarket[]> {
  const data = await apiFetch<{ markets: AppStoreMarket[] }>('/api/appstore/markets');
  return data.markets;
}

export async function fetchAppStoreApps(): Promise<AppStoreApp[]> {
  const data = await apiFetch<{ apps: AppStoreApp[] }>('/api/appstore/apps');
  return data.apps;
}

export async function addAppStoreApp(
  input: string,
  markets: string[],
  kind: 'mine' | 'competitor' | 'brainstorm' = 'competitor',
): Promise<AppStoreApp> {
  const data = await apiFetch<{ app: AppStoreApp }>('/api/appstore/apps', {
    method: 'POST',
    body: JSON.stringify({ input, markets, kind }),
  });
  return data.app;
}

export async function fetchAppStoreBoard(appId: string): Promise<AppStoreBoard> {
  return apiFetch<AppStoreBoard>(`/api/appstore/board?app_id=${encodeURIComponent(appId)}`);
}

export async function runAppStoreCheck(
  appId: string,
  force = false,
  maxPairs = 10,
): Promise<AppStoreCheckResult> {
  return apiFetch<AppStoreCheckResult>('/api/appstore/check', {
    method: 'POST',
    body: JSON.stringify({ app_id: appId, force, max_pairs: maxPairs }),
  });
}

export async function fetchAppStoreTerm(
  appId: string,
  text: string,
  storefront: string,
): Promise<AppStoreTermDetail> {
  const params = new URLSearchParams({ app_id: appId, text, storefront });
  return apiFetch<AppStoreTermDetail>(`/api/appstore/term?${params.toString()}`);
}

export async function addAppStoreTerm(
  appId: string,
  storefront: string,
  text: string,
): Promise<void> {
  await apiFetch<{ term: unknown }>('/api/appstore/terms', {
    method: 'POST',
    body: JSON.stringify({ app_id: appId, storefront, text }),
  });
}

export async function queryAppStore(
  query: string,
  storefronts: string[],
): Promise<AppStoreQueryResult> {
  return apiFetch<AppStoreQueryResult>('/api/appstore/query', {
    method: 'POST',
    body: JSON.stringify({ query, storefronts }),
  });
}

/**
 * Radar scans are the slowest call in the studio (one paced App Store search
 * per phrase per market). Keep the last answer for the same theme set so the
 * chain and the radar page reuse it instead of rescanning immediately.
 */
const OPPORTUNITY_TTL_MS = 5 * 60_000;
const opportunityCache = new Map<string, { at: number; data: AppStoreOpportunityScan }>();

export async function fetchProductHuntLeaderboard(date?: string): Promise<any> {
  const qs = date ? `?date=${encodeURIComponent(date)}` : '';
  return apiFetch<any>(`/api/producthunt/leaderboard${qs}`);
}

export async function fetchAppStoreOpportunities(
  categories: string[],
  storefronts: string[],
  force = false,
): Promise<AppStoreOpportunityScan> {
  const key = JSON.stringify([[...categories].sort(), [...storefronts].sort()]);
  // A forced scan ignores every cache layer, including this one.
  const cached = force ? undefined : opportunityCache.get(key);
  if (cached && Date.now() - cached.at < OPPORTUNITY_TTL_MS) {
    // Tell the caller this came from the browser cache instead of implying a
    // fresh App Store measurement.
    const previous = cached.data.cache;
    return {
      ...cached.data,
      elapsed_ms: 0,
      cache: previous
        ? {
            ...previous,
            served_from: 'browser',
            pairs_cached: previous.pairs_total,
            pairs_searched: 0,
          }
        : undefined,
    };
  }

  const data = await apiFetch<AppStoreOpportunityScan>('/api/appstore/opportunities', {
    method: 'POST',
    body: JSON.stringify({ categories, storefronts, force }),
  });
  opportunityCache.set(key, { at: Date.now(), data });
  return data;
}
