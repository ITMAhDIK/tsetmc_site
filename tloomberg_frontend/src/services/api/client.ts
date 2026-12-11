import { getApiBase, getAuthApiBase } from './config';
import { resolvePreviewFixture } from './previewFixtures';

export class ApiRequestError extends Error {
  status: number;
  isBackendMissing: boolean;

  constructor(message: string, status = 500, isBackendMissing = false) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.isBackendMissing = isBackendMissing;
  }
}

let previewModeActive = false;
const previewListeners = new Set<(active: boolean) => void>();

export function isPreviewMode(): boolean {
  return previewModeActive;
}

export function setPreviewMode(active: boolean): void {
  if (previewModeActive === active) return;
  previewModeActive = active;
  responseCache.clear();
  for (const listener of previewListeners) listener(active);
}

export function subscribePreviewMode(listener: (active: boolean) => void): () => void {
  previewListeners.add(listener);
  return () => previewListeners.delete(listener);
}

interface CacheEntry {
  at: number;
  data: unknown;
}

const responseCache = new Map<string, CacheEntry>();
const inflightRequests = new Map<string, Promise<unknown>>();
const DEFAULT_CACHE_TTL_MS = 15_000;

export function clearApiCache(): void {
  responseCache.clear();
}

export interface ApiFetchOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
  cacheTtlMs?: number;
  baseType?: 'api' | 'auth';
}

export async function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<T> {
  const method = (options.method || 'GET').toUpperCase() as NonNullable<ApiFetchOptions['method']>;
  const baseType = options.baseType || 'api';
  const baseUrl = baseType === 'auth' ? getAuthApiBase() : getApiBase();

  if (previewModeActive && baseType === 'api') {
    const fixture = resolvePreviewFixture(method, path, options.body);
    if (fixture) {
      return fixture.data as T;
    }
    if (path.includes('/admin/ingestion/trigger') || path.includes('/admin/identity/resolve')) {
      throw new ApiRequestError(
        'این عملیات در بک‌اند پیاده‌سازی نشده است (HTTP 501).',
        501,
        false,
      );
    }
  }

  const cacheKey = `${baseType}:${method}:${path}`;
  const cacheTtl = options.cacheTtlMs ?? (method === 'GET' ? DEFAULT_CACHE_TTL_MS : 0);

  if (method === 'GET' && cacheTtl > 0) {
    const cached = responseCache.get(cacheKey);
    if (cached && Date.now() - cached.at < cacheTtl) {
      return cached.data as T;
    }
    const inflight = inflightRequests.get(cacheKey);
    if (inflight && !options.signal) {
      return inflight as Promise<T>;
    }
  }

  const controller = new AbortController();
  const timeoutMs = options.timeoutMs ?? 20_000;
  const timer = globalThis.setTimeout(() => controller.abort(), timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (options.signal) {
    if (options.signal.aborted) {
      globalThis.clearTimeout(timer);
      throw new DOMException('Aborted', 'AbortError');
    }
    options.signal.addEventListener('abort', onExternalAbort, { once: true });
  }

  const execute = async (): Promise<T> => {
    try {
      const headers: Record<string, string> = { Accept: 'application/json' };
      let payload: string | undefined;
      if (options.body !== undefined) {
        headers['Content-Type'] = 'application/json';
        payload = typeof options.body === 'string' ? options.body : JSON.stringify(options.body);
      }

      const response = await fetch(`${baseUrl}${path}`, {
        method,
        credentials: 'include',
        headers,
        body: payload,
        signal: controller.signal,
      });

      const contentType = response.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) {
        // Vite dev/preview serves index.html (text/html) when no Python API gateway is mounted.
        throw new ApiRequestError(
          'سرور API تلومبرگ در این نشانی متصل نیست یا پاسخ JSON برنگرداند.',
          response.status || 503,
          true,
        );
      }

      const data = await response.json();
      if (!response.ok) {
        const msg =
          (data && (data.detail || data.error || data.message)) ||
          `خطای سرور (${response.status})`;
        throw new ApiRequestError(String(msg), response.status, false);
      }

      if (method === 'GET' && cacheTtl > 0) {
        responseCache.set(cacheKey, { at: Date.now(), data });
      } else if (method !== 'GET') {
        responseCache.clear();
      }
      return data as T;
    } catch (error) {
      if (error instanceof ApiRequestError) throw error;
      if (error instanceof DOMException && error.name === 'AbortError') throw error;
      throw new ApiRequestError(
        error instanceof Error ? error.message : 'خطا در ارتباط با سرور',
        503,
        true,
      );
    } finally {
      globalThis.clearTimeout(timer);
      if (options.signal) {
        options.signal.removeEventListener('abort', onExternalAbort);
      }
      inflightRequests.delete(cacheKey);
    }
  };

  const promise = execute();
  if (method === 'GET' && !options.signal) {
    inflightRequests.set(cacheKey, promise);
  }
  return promise;
}

export async function apiDownloadBlob(path: string, body: unknown): Promise<Blob> {
  if (previewModeActive) {
    throw new ApiRequestError(
      'ساخت فایل واقعی اکسل (.xlsx) نیازمند اتصال به سرویس Screener در بک‌اند است.',
      503,
      false,
    );
  }
  const response = await fetch(`${getApiBase()}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new ApiRequestError(
      err.detail || err.error || 'ساخت فایل اکسل ناموفق بود.',
      response.status,
    );
  }
  return response.blob();
}
