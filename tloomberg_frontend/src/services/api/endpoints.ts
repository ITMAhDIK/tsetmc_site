import { apiDownloadBlob, apiFetch } from './client';
import type {
  AdminErrorRow,
  AdminIdentityQueueRow,
  AdminManifestRow,
  AdminOverviewResponse,
  AuthSession,
  CorporateActionItem,
  DataQualityResponse,
  InvestorNetworkResponse,
  MarketOverviewResponse,
  MarketWatchResponse,
  PortfolioDetailResponse,
  PortfolioHistoryResponse,
  PortfolioInvestorListItem,
  ScreenerCondition,
  ScreenerRow,
  ShareholderSearchGroup,
  StockDetailResponse,
  StockOwnershipSeriesResponse,
  StockPricePoint,
  StockSearchResult,
  StockShareholdersResponse,
  WorkspaceAlertEvent,
  WorkspaceAlertRule,
  WorkspaceEntity,
  WorkspaceSummaryResponse,
  WorkspaceWatchlist,
  WorkspaceWatchlistItem,
} from '../../types/api';

export const marketApi = {
  overview: (signal?: AbortSignal) =>
    apiFetch<MarketOverviewResponse>('/api/v1/market/overview', { signal }),

  watch: (
    params: {
      q?: string;
      market?: string;
      sort_by?: string;
      sort_dir?: 'ASC' | 'DESC';
      limit?: number;
      offset?: number;
    },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set('q', params.q);
    if (params.market) qs.set('market', params.market);
    if (params.sort_by) qs.set('sort_by', params.sort_by);
    if (params.sort_dir) qs.set('sort_dir', params.sort_dir);
    if (params.limit !== undefined) qs.set('limit', String(params.limit));
    if (params.offset !== undefined) qs.set('offset', String(params.offset));
    return apiFetch<MarketWatchResponse>(`/api/v1/market/watch?${qs.toString()}`, { signal });
  },

  searchStocks: (q: string, limit = 8, signal?: AbortSignal) =>
    apiFetch<{ results: StockSearchResult[] }>(
      `/api/v1/stocks/search?q=${encodeURIComponent(q)}&limit=${limit}`,
      { signal },
    ),

  stockDetail: (symbol: string, signal?: AbortSignal) =>
    apiFetch<StockDetailResponse>(`/api/v1/stocks/${encodeURIComponent(symbol)}`, { signal }),

  stockPrices: (symbol: string, signal?: AbortSignal) =>
    apiFetch<{ prices: StockPricePoint[] }>(
      `/api/v1/stocks/${encodeURIComponent(symbol)}/prices`,
      { signal },
    ),

  stockShareholders: (
    symbol: string,
    params: { date_jalali?: string; sort_by?: string; sort_dir?: 'ASC' | 'DESC'; limit?: number },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.date_jalali) qs.set('date_jalali', params.date_jalali);
    if (params.sort_by) qs.set('sort_by', params.sort_by);
    if (params.sort_dir) qs.set('sort_dir', params.sort_dir);
    if (params.limit !== undefined) qs.set('limit', String(params.limit));
    return apiFetch<StockShareholdersResponse>(
      `/api/v1/stocks/${encodeURIComponent(symbol)}/shareholders?${qs.toString()}`,
      { signal },
    );
  },

  stockOwnershipSeries: (
    symbol: string,
    params?: { id_scheme?: string; shareholder_id?: string | number },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params?.id_scheme) qs.set('id_scheme', params.id_scheme);
    if (params?.shareholder_id !== undefined) qs.set('shareholder_id', String(params.shareholder_id));
    const q = qs.toString();
    return apiFetch<StockOwnershipSeriesResponse>(
      `/api/v1/stocks/${encodeURIComponent(symbol)}/ownership-series${q ? `?${q}` : ''}`,
      { signal },
    );
  },

  stockCorporateActions: (symbol: string, signal?: AbortSignal) =>
    apiFetch<{ corporate_actions: CorporateActionItem[] }>(
      `/api/v1/stocks/${encodeURIComponent(symbol)}/corporate-actions`,
      { signal },
    ),

  stockDataQuality: (symbol: string, signal?: AbortSignal) =>
    apiFetch<DataQualityResponse>(
      `/api/v1/stocks/${encodeURIComponent(symbol)}/data-quality`,
      { signal },
    ),
};

export const shareholdersApi = {
  search: (
    params: {
      q?: string;
      symbol?: string;
      shareholder_type?: string;
      min_ownership?: string;
      multi_company_only?: boolean;
      limit?: number;
      offset?: number;
    },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set('q', params.q);
    if (params.symbol) qs.set('symbol', params.symbol);
    if (params.shareholder_type && params.shareholder_type !== 'ALL') {
      qs.set('shareholder_type', params.shareholder_type);
    }
    if (params.min_ownership) qs.set('min_ownership', params.min_ownership);
    if (params.multi_company_only) qs.set('multi_company_only', 'true');
    qs.set('limit', String(params.limit ?? 40));
    qs.set('offset', String(params.offset ?? 0));
    return apiFetch<{ rows: ShareholderSearchGroup[] }>(
      `/api/v1/shareholders/search?${qs.toString()}`,
      { signal },
    );
  },

  observationHistory: (
    params: { symbol: string; id_scheme: string; shareholder_id: string | number },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams({
      symbol: params.symbol,
      id_scheme: params.id_scheme,
      shareholder_id: String(params.shareholder_id),
    });
    return apiFetch<{ history: Array<{ time: string; value: number }> }>(
      `/api/v1/shareholders/observation-history?${qs.toString()}`,
      { signal },
    );
  },
};

export const screenerApi = {
  query: (body: {
    logic: 'AND' | 'OR';
    conditions: ScreenerCondition[];
    sort_by: string;
    sort_dir: 'ASC' | 'DESC';
  }) => apiFetch<{ rows: ScreenerRow[] }>('/api/v1/screener/query', { method: 'POST', body }),

  exportXlsx: (body: {
    logic: 'AND' | 'OR';
    conditions: ScreenerCondition[];
    sort_by: string;
    sort_dir: 'ASC' | 'DESC';
  }) => apiDownloadBlob('/api/v1/screener/export', body),
};

export const portfolioApi = {
  investors: (q: string, limit = 30, signal?: AbortSignal) =>
    apiFetch<{ investors: PortfolioInvestorListItem[] }>(
      `/api/v1/portfolios/investors?q=${encodeURIComponent(q)}&limit=${limit}&sort_by=linked`,
      { signal },
    ),

  detail: (investorId: string, asOfDate?: string, signal?: AbortSignal) => {
    const qs = asOfDate ? `?as_of_date=${encodeURIComponent(asOfDate)}` : '';
    return apiFetch<PortfolioDetailResponse>(
      `/api/v1/portfolios/${encodeURIComponent(investorId)}${qs}`,
      { signal },
    );
  },

  history: (
    investorId: string,
    params: { ins_code: string; as_of_date?: string; limit?: number; offset?: number },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams({
      ins_code: params.ins_code,
      limit: String(params.limit ?? 100),
      offset: String(params.offset ?? 0),
    });
    if (params.as_of_date) qs.set('as_of_date', params.as_of_date);
    return apiFetch<PortfolioHistoryResponse>(
      `/api/v1/portfolios/${encodeURIComponent(investorId)}/history?${qs.toString()}`,
      { signal },
    );
  },

  investorNetwork: (
    params: { days: number; limit: number; min_score?: number },
    signal?: AbortSignal,
  ) => {
    const qs = new URLSearchParams({
      days: String(params.days),
      limit: String(params.limit),
    });
    if (params.min_score !== undefined && params.min_score > 0) {
      qs.set('min_score', String(params.min_score));
    }
    return apiFetch<InvestorNetworkResponse>(`/api/v1/investor-network?${qs.toString()}`, {
      signal,
    });
  },
};

export const watchlistApi = {
  getDefault: (signal?: AbortSignal) =>
    apiFetch<{ items: MarketWatchResponse['rows'] }>('/api/v1/watchlists/default', { signal }),

  addSymbol: (symbol: string) =>
    apiFetch<{ ok: boolean }>('/api/v1/watchlists/default/symbols', {
      method: 'POST',
      body: { symbol },
    }),

  removeSymbol: (symbol: string) =>
    apiFetch<{ ok: boolean }>(
      `/api/v1/watchlists/default/symbols/${encodeURIComponent(symbol)}`,
      { method: 'DELETE' },
    ),
};

export const workspaceApi = {
  summary: (signal?: AbortSignal) =>
    apiFetch<WorkspaceSummaryResponse>('/api/v1/workspace/summary', { signal, cacheTtlMs: 0 }),

  watchlists: (signal?: AbortSignal) =>
    apiFetch<{ watchlists: WorkspaceWatchlist[] }>('/api/v1/workspace/watchlists', {
      signal,
      cacheTtlMs: 0,
    }),

  createWatchlist: (name: string, description?: string) =>
    apiFetch<{ watchlist: WorkspaceWatchlist }>('/api/v1/workspace/watchlists', {
      method: 'POST',
      body: { name, description },
    }),

  watchlistDetail: (listId: string, signal?: AbortSignal) =>
    apiFetch<{ watchlist: WorkspaceWatchlist; items: WorkspaceWatchlistItem[] }>(
      `/api/v1/workspace/watchlists/${encodeURIComponent(listId)}`,
      { signal, cacheTtlMs: 0 },
    ),

  deleteWatchlist: (listId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/v1/workspace/watchlists/${encodeURIComponent(listId)}`, {
      method: 'DELETE',
    }),

  addWatchlistSymbol: (listId: string, payload: { instrument_key: string; symbol: string; note?: string }) =>
    apiFetch<{ item: WorkspaceWatchlistItem }>(
      `/api/v1/workspace/watchlists/${encodeURIComponent(listId)}/symbols`,
      { method: 'POST', body: payload },
    ),

  removeWatchlistSymbol: (listId: string, instrumentKey: string) =>
    apiFetch<{ deleted: boolean }>(
      `/api/v1/workspace/watchlists/${encodeURIComponent(listId)}/symbols/${encodeURIComponent(instrumentKey)}`,
      { method: 'DELETE' },
    ),

  entities: (entityType?: 'investor' | 'company', signal?: AbortSignal) => {
    const q = entityType ? `?entity_type=${entityType}` : '';
    return apiFetch<{ entities: WorkspaceEntity[] }>(`/api/v1/workspace/entities${q}`, {
      signal,
      cacheTtlMs: 0,
    });
  },

  followEntity: (body: {
    entity_type: 'investor' | 'company';
    display_name: string;
    id_scheme?: string;
    shareholder_id?: string;
    instrument_key?: string;
    note?: string;
  }) => apiFetch<{ entity: WorkspaceEntity }>('/api/v1/workspace/entities', { method: 'POST', body }),

  unfollowEntity: (entityId: string) =>
    apiFetch<{ deleted: boolean }>(`/api/v1/workspace/entities/${encodeURIComponent(entityId)}`, {
      method: 'DELETE',
    }),

  entityDossier: (entityId: string, signal?: AbortSignal) =>
    apiFetch<PortfolioDetailResponse & { entity: WorkspaceEntity }>(
      `/api/v1/workspace/entities/${encodeURIComponent(entityId)}/dossier`,
      { signal, cacheTtlMs: 0 },
    ),

  alerts: (signal?: AbortSignal) =>
    apiFetch<{ rules: WorkspaceAlertRule[] }>('/api/v1/workspace/alerts', {
      signal,
      cacheTtlMs: 0,
    }),

  createAlert: (body: {
    scope: 'watchlist' | 'entity' | 'global';
    scope_id?: string | null;
    event_type: string;
    threshold: Record<string, unknown>;
    cooldown_seconds: number;
    channels?: string[];
  }) => apiFetch<{ rule: WorkspaceAlertRule }>('/api/v1/workspace/alerts', { method: 'POST', body }),

  alertEvents: (limit = 50, offset = 0, signal?: AbortSignal) =>
    apiFetch<{ events: WorkspaceAlertEvent[]; limit: number; offset: number }>(
      `/api/v1/workspace/alert-events?limit=${limit}&offset=${offset}`,
      { signal, cacheTtlMs: 0 },
    ),
};

export const authApi = {
  me: (signal?: AbortSignal) =>
    apiFetch<AuthSession>('/api/v1/auth/me', { baseType: 'auth', signal, cacheTtlMs: 0 }),

  logout: () =>
    apiFetch<{ ok?: boolean }>('/api/v1/auth/logout', {
      baseType: 'auth',
      method: 'POST',
      body: {},
    }),

  referrals: (signal?: AbortSignal) =>
    apiFetch<{ referral_code?: string; invitations?: unknown[] }>('/api/v1/wallet/referrals', {
      baseType: 'auth',
      signal,
      cacheTtlMs: 0,
    }),
};

export const adminApi = {
  overview: (signal?: AbortSignal) =>
    apiFetch<AdminOverviewResponse>('/api/v1/admin/overview', { signal, cacheTtlMs: 0 }),

  manifests: (params: { status?: string; q?: string; limit?: number }, signal?: AbortSignal) => {
    const qs = new URLSearchParams({
      status: params.status || 'ALL',
      q: params.q || '',
      limit: String(params.limit ?? 50),
    });
    return apiFetch<{ rows: AdminManifestRow[] }>(`/api/v1/admin/manifests?${qs.toString()}`, {
      signal,
      cacheTtlMs: 0,
    });
  },

  errors: (limit = 30, signal?: AbortSignal) =>
    apiFetch<{ errors: AdminErrorRow[] }>(`/api/v1/admin/errors?limit=${limit}`, {
      signal,
      cacheTtlMs: 0,
    }),

  identityQueue: (limit = 30, signal?: AbortSignal) =>
    apiFetch<{ queue: AdminIdentityQueueRow[] }>(
      `/api/v1/admin/identity/queue?limit=${limit}`,
      { signal, cacheTtlMs: 0 },
    ),
};
