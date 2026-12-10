import type {
  AdminErrorRow,
  AdminIdentityQueueRow,
  AdminManifestRow,
  AdminOverviewResponse,
  CorporateActionItem,
  DataQualityResponse,
  InvestorNetworkResponse,
  MarketOverviewResponse,
  MarketWatchResponse,
  PortfolioDetailResponse,
  PortfolioHistoryResponse,
  PortfolioInvestorListItem,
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

// Deterministic UI-preview sandbox fixtures.
// NEVER used silently in production; only active when explicit Preview Mode (?preview=1 or manual toggle) is enabled.

const SAMPLE_WATCH: MarketWatchResponse['rows'] = [
  {
    symbol: 'فولاد',
    company_name: 'فولاد مبارکه اصفهان',
    market: 'TSE',
    total_company_shares: 132_000_000_000,
    disclosed_shareholder_count: 9,
    disclosed_ownership_percent_sum: 71.4,
    resolved_shareholder_count: 7,
    resolved_ownership_percent_sum: 68.12,
    resolved_unresolved_count: 0,
    resolved_status: 'ok',
    resolved_status_note: null,
    raw_ownership_percent_sum: 71.4,
    latest_price: 4_820,
    latest_price_date: '2026-12-09',
    market_value: 636_240_000_000_000,
    total_shareholder_count: 940_000,
    latest_date_jalali: '1405/09/18',
  },
  {
    symbol: 'فملی',
    company_name: 'ملی صنایع مس ایران',
    market: 'TSE',
    total_company_shares: 105_000_000_000,
    disclosed_shareholder_count: 8,
    disclosed_ownership_percent_sum: 73.2,
    resolved_shareholder_count: 6,
    resolved_ownership_percent_sum: 72.18,
    resolved_unresolved_count: 0,
    resolved_status: 'ok',
    resolved_status_note: null,
    raw_ownership_percent_sum: 73.2,
    latest_price: 6_150,
    latest_price_date: '2026-12-09',
    market_value: 645_750_000_000_000,
    total_shareholder_count: 810_000,
    latest_date_jalali: '1405/09/18',
  },
  {
    symbol: 'شپنا',
    company_name: 'پالایش نفت اصفهان',
    market: 'TSE',
    total_company_shares: 65_000_000_000,
    disclosed_shareholder_count: 6,
    disclosed_ownership_percent_sum: 64.9,
    resolved_shareholder_count: 5,
    resolved_ownership_percent_sum: 61.35,
    resolved_unresolved_count: 1,
    resolved_status: 'review',
    resolved_status_note: 'رکوردهای تکراری حل‌نشده با سهام و نام یکسان وجود دارد.',
    raw_ownership_percent_sum: 64.9,
    latest_price: 5_290,
    latest_price_date: '2026-12-09',
    market_value: 343_850_000_000_000,
    total_shareholder_count: 685_000,
    latest_date_jalali: '1405/09/18',
  },
  {
    symbol: 'وبملت',
    company_name: 'بانک ملت',
    market: 'TSE',
    total_company_shares: 72_000_000_000,
    disclosed_shareholder_count: 7,
    disclosed_ownership_percent_sum: 56.4,
    resolved_shareholder_count: 7,
    resolved_ownership_percent_sum: 56.4,
    resolved_unresolved_count: 0,
    resolved_status: 'ok',
    resolved_status_note: null,
    raw_ownership_percent_sum: 56.4,
    latest_price: 3_410,
    latest_price_date: '2026-12-09',
    market_value: 245_520_000_000_000,
    total_shareholder_count: 720_000,
    latest_date_jalali: '1405/09/18',
  },
  {
    symbol: 'آریا',
    company_name: 'پلیمر آریا ساسول',
    market: 'IFB',
    total_company_shares: 18_000_000_000,
    disclosed_shareholder_count: 5,
    disclosed_ownership_percent_sum: 81.25,
    resolved_shareholder_count: 5,
    resolved_ownership_percent_sum: 81.25,
    resolved_unresolved_count: 0,
    resolved_status: 'ok',
    resolved_status_note: null,
    raw_ownership_percent_sum: 81.25,
    latest_price: 12_480,
    latest_price_date: '2026-12-09',
    market_value: 224_640_000_000_000,
    total_shareholder_count: 215_000,
    latest_date_jalali: '1405/09/18',
  },
  {
    symbol: 'زاگرس',
    company_name: 'پتروشیمی زاگرس',
    market: 'IFB',
    total_company_shares: 9_600_000_000,
    disclosed_shareholder_count: 6,
    disclosed_ownership_percent_sum: 78.6,
    resolved_shareholder_count: 6,
    resolved_ownership_percent_sum: 78.6,
    resolved_unresolved_count: 0,
    resolved_status: 'ok',
    resolved_status_note: null,
    raw_ownership_percent_sum: 78.6,
    latest_price: 18_720,
    latest_price_date: '2026-12-09',
    market_value: 179_712_000_000_000,
    total_shareholder_count: 142_000,
    latest_date_jalali: '1405/09/18',
  },
  {
    symbol: 'کمند',
    company_name: 'صندوق سرمایه‌گذاری با درآمد ثابت کمند',
    market: 'IFB',
    total_company_shares: 14_000_000_000,
    disclosed_shareholder_count: 4,
    disclosed_ownership_percent_sum: 42.15,
    resolved_shareholder_count: 4,
    resolved_ownership_percent_sum: 42.15,
    resolved_unresolved_count: 0,
    resolved_status: 'ok',
    resolved_status_note: null,
    raw_ownership_percent_sum: 42.15,
    latest_price: 10_210,
    latest_price_date: '2026-12-09',
    market_value: 142_940_000_000_000,
    total_shareholder_count: 68_000,
    latest_date_jalali: '1405/09/18',
  },
];

const state = {
  watchlist: ['فولاد', 'فملی', 'آریا'],
  proWatchlists: [
    {
      id: '11111111-1111-1111-1111-111111111111',
      name: 'صنایع فلزی و معدنی',
      description: 'رصد سهام‌داران عمده فلزات اساسی',
      sort_order: 0,
      is_default: true,
      created_at: '2026-11-01T08:00:00Z',
    },
    {
      id: '22222222-2222-2222-2222-222222222222',
      name: 'پتروشیمی فرابورس',
      description: 'نمادهای صادرات‌محور فرابورس',
      sort_order: 1,
      is_default: false,
      created_at: '2026-11-12T10:30:00Z',
    },
  ] as WorkspaceWatchlist[],
  proWatchlistItems: {
    '11111111-1111-1111-1111-111111111111': [
      {
        id: 'item-1',
        instrument_key: 'فولاد',
        symbol_snapshot: 'فولاد',
        note: 'افزایش مالکیت صندوق بازنشستگی در آذر',
        tags: ['فلزات', 'بورس'],
        position: 0,
        created_at: '2026-11-01T09:00:00Z',
      },
      {
        id: 'item-2',
        instrument_key: 'فملی',
        symbol_snapshot: 'فملی',
        note: null,
        tags: ['مس'],
        position: 1,
        created_at: '2026-11-03T09:00:00Z',
      },
    ],
    '22222222-2222-2222-2222-222222222222': [
      {
        id: 'item-3',
        instrument_key: 'آریا',
        symbol_snapshot: 'آریا',
        note: 'تمرکز بالای حقوقی',
        tags: ['پتروشیمی'],
        position: 0,
        created_at: '2026-11-15T12:00:00Z',
      },
    ],
  } as Record<string, WorkspaceWatchlistItem[]>,
  entities: [
    {
      id: 'aaaa1111-1111-1111-1111-111111111111',
      entity_type: 'investor',
      id_scheme: 'share_id',
      shareholder_id: '10421',
      instrument_key: null,
      stable_entity_key: 'investor:share_id:10421',
      display_snapshot: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
      folder: 'نهادهای معدنی',
      note: 'سهام‌دار راهبردی فولاد و فملی',
      created_at: '2026-11-05T09:00:00Z',
      updated_at: '2026-12-08T14:00:00Z',
    },
    {
      id: 'bbbb2222-2222-2222-2222-222222222222',
      entity_type: 'company',
      id_scheme: null,
      shareholder_id: null,
      instrument_key: 'فولاد',
      stable_entity_key: 'company:فولاد',
      display_snapshot: 'فولاد مبارکه اصفهان (فولاد)',
      folder: 'فلزات',
      note: 'رصد تغییرات ترکیب سهام‌داران عمده',
      created_at: '2026-11-06T11:00:00Z',
      updated_at: '2026-12-09T11:00:00Z',
    },
  ] as WorkspaceEntity[],
  alerts: [
    {
      id: 'rule-1',
      scope: 'entity',
      scope_id: 'aaaa1111-1111-1111-1111-111111111111',
      event_type: 'position_change_pct',
      threshold: { min_pct_delta: 0.5 },
      comparison_window: 'latest',
      cooldown_seconds: 86400,
      channels: ['in_app'],
      is_enabled: true,
      last_triggered_at: '2026-12-07T09:00:00Z',
      created_at: '2026-11-10T08:00:00Z',
    },
  ] as WorkspaceAlertRule[],
  alertEvents: [
    {
      id: 'ev-1',
      rule_id: 'rule-1',
      event_key: 'share_id:10421:فولاد:2026-12-07',
      source_event_ref: 'فولاد · 1405/09/16',
      observed_at: '2026-12-07T09:00:00Z',
      payload: {
        title: 'افزایش ۰.۶۲ واحد درصدی مالکیت توسعه معادن در نماد فولاد',
        symbol: 'فولاد',
      },
      created_at: '2026-12-07T09:05:00Z',
    },
  ] as WorkspaceAlertEvent[],
};

function buildPriceSeries(basePrice: number): StockPricePoint[] {
  const out: StockPricePoint[] = [];
  let price = Math.round(basePrice * 0.84);
  const start = new Date('2026-07-01T00:00:00Z');
  for (let i = 0; i < 90; i += 1) {
    const dt = new Date(start.getTime() + i * 86400_000);
    if (dt.getUTCDay() === 4 || dt.getUTCDay() === 5) continue;
    const wave = Math.sin(i * 0.23) * 0.018 + 0.0025;
    const open = price;
    const close = Math.max(100, Math.round(open * (1 + wave)));
    const high = Math.round(Math.max(open, close) * 1.014);
    const low = Math.round(Math.min(open, close) * 0.986);
    price = close;
    out.push({
      time: dt.toISOString().slice(0, 10),
      date_jalali: null,
      open,
      high,
      low,
      close,
      volume: Math.round(45_000_000 + Math.abs(Math.cos(i * 0.4)) * 90_000_000),
    });
  }
  return out;
}

export function resolvePreviewFixture(
  method: string,
  path: string,
  body?: unknown,
): { kind: 'json' | 'xlsx'; data: unknown } | null {
  const [rawPath, rawQs = ''] = path.split('?');
  const qs = new URLSearchParams(rawQs);
  const seg = rawPath.split('/').filter(Boolean);
  if (seg[0] !== 'api' || seg[1] !== 'v1') return null;
  const rest = seg.slice(2);

  if (method === 'GET' && rest[0] === 'market' && rest[1] === 'overview') {
    const payload: MarketOverviewResponse = {
      summary: {
        total_companies: 742,
        tse_companies: 418,
        ifb_companies: 312,
        unknown_market_companies: 12,
        earliest_date_jalali: '1398/01/15',
        latest_date_jalali: '1405/09/18',
        total_holdings_rows: 4_820_190,
        last_updated_at: '2026-12-09T14:30:00Z',
      },
      top_changes_date_jalali: '1405/09/18',
      top_ownership_changes: [
        {
          symbol: 'فولاد',
          shareholder_name: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
          shares_change: 42_500_000,
          value_rial: 204_850_000_000,
          id_scheme: 'share_id',
          shareholder_id: 10421,
        },
        {
          symbol: 'شپنا',
          shareholder_name: 'صندوق سرمایه‌گذاری بازنشستگی صنعت نفت',
          shares_change: -18_200_000,
          value_rial: 96_278_000_000,
          id_scheme: 'share_id',
          shareholder_id: 20814,
        },
        {
          symbol: 'فملی',
          shareholder_name: 'سازمان توسعه و نوسازی معادن (ایمیدرو)',
          shares_change: 25_000_000,
          value_rial: 153_750_000_000,
          id_scheme: 'share_id',
          shareholder_id: 10002,
        },
      ],
      recently_observed_shareholders: [
        {
          symbol: 'آریا',
          shareholder_name: 'صندوق بازارگردانی تدبیرگران فردا',
          ownership_percent_calculated: 1.14,
          id_scheme: 'share_id',
          shareholder_id: 55102,
        },
        {
          symbol: 'وبملت',
          shareholder_name: 'شرکت سرمایه‌گذاری صبا تأمین',
          ownership_percent_calculated: 2.08,
          id_scheme: 'share_id',
          shareholder_id: 10944,
        },
      ],
    };
    return { kind: 'json', data: payload };
  }

  if (method === 'GET' && rest[0] === 'market' && rest[1] === 'watch') {
    const q = (qs.get('q') || '').trim();
    const market = qs.get('market') || 'ALL';
    const sortBy = qs.get('sort_by') || 'market_value';
    const sortDir = (qs.get('sort_dir') || 'DESC').toUpperCase();
    const limit = Number(qs.get('limit') || '30');
    const offset = Number(qs.get('offset') || '0');
    let rows = SAMPLE_WATCH.filter((r) => {
      if (market !== 'ALL' && r.market !== market) return false;
      if (q && !r.symbol.includes(q) && !(r.company_name || '').includes(q)) return false;
      return true;
    });
    const keyMap: Record<string, keyof MarketWatchResponse['rows'][number]> = {
      symbol: 'symbol',
      total_shares: 'total_company_shares',
      disclosed_count: 'resolved_shareholder_count',
      disclosed_pct: 'resolved_ownership_percent_sum',
      latest_date: 'latest_date_jalali',
      market_value: 'market_value',
    };
    const key = keyMap[sortBy] || 'market_value';
    rows = [...rows].sort((a, b) => {
      const va = a[key] ?? 0;
      const vb = b[key] ?? 0;
      if (typeof va === 'string' && typeof vb === 'string') {
        return sortDir === 'ASC' ? va.localeCompare(vb, 'fa') : vb.localeCompare(va, 'fa');
      }
      return sortDir === 'ASC' ? Number(va) - Number(vb) : Number(vb) - Number(va);
    });
    return {
      kind: 'json',
      data: { total: rows.length, rows: rows.slice(offset, offset + limit) },
    };
  }

  if (method === 'GET' && rest[0] === 'stocks' && rest[1] === 'search') {
    const q = (qs.get('q') || '').trim();
    const limit = Number(qs.get('limit') || '8');
    const results: StockSearchResult[] = SAMPLE_WATCH.filter(
      (r) => !q || r.symbol.includes(q) || (r.company_name || '').includes(q),
    )
      .slice(0, limit)
      .map((r) => ({ symbol: r.symbol, company_name: r.company_name, market: r.market }));
    return { kind: 'json', data: { results } };
  }

  if (method === 'GET' && rest[0] === 'stocks' && rest.length >= 2) {
    const sym = decodeURIComponent(rest[1]);
    const w = SAMPLE_WATCH.find((r) => r.symbol === sym) || SAMPLE_WATCH[0];
    if (rest.length === 2) {
      const payload: StockDetailResponse = {
        instrument: {
          symbol: w.symbol,
          company_name: w.company_name,
          market: w.market,
          ins_code: '46348559193224090',
          cisin: 'IRO1FOLD0001',
          current_issued_shares: w.total_company_shares,
          first_holding_date_jalali: '1399/02/10',
          latest_holding_date_jalali: w.latest_date_jalali,
        },
        latest_snapshot: {
          total_company_shares: w.total_company_shares,
          disclosed_shareholder_count: w.resolved_shareholder_count,
          raw_disclosed_shareholder_count: w.disclosed_shareholder_count,
          total_shareholder_count: w.total_shareholder_count,
          total_shareholder_count_note: null,
          disclosed_ownership_percent_sum: w.resolved_ownership_percent_sum,
          raw_ownership_percent_sum: w.raw_ownership_percent_sum,
          unresolved_count: w.resolved_unresolved_count,
          status: w.resolved_status,
          status_note: w.resolved_status_note,
          data_completeness: 'partial_major_holders_only',
          latest_price: w.latest_price,
          latest_price_date: w.latest_price_date,
          market_value: w.market_value,
        },
        company_history: [
          {
            date_jalali: '1405/09/18',
            disclosed_shareholder_count: w.resolved_shareholder_count,
            disclosed_ownership_percent_sum: w.resolved_ownership_percent_sum,
            raw_ownership_percent_sum: w.raw_ownership_percent_sum,
            raw_shareholder_count: w.disclosed_shareholder_count,
            resolved_shares: Math.round((w.total_company_shares || 0) * 0.68),
            resolved: true,
            unquantified_count: 0,
            unresolved_count: 0,
            unresolved_shares: 0,
            total_shares: w.total_company_shares,
            status: 'ok',
            status_note: null,
          },
        ],
        available_dates: ['1405/09/18', '1405/09/17', '1405/09/16'],
      };
      return { kind: 'json', data: payload };
    }
    if (rest[2] === 'prices') {
      return { kind: 'json', data: { prices: buildPriceSeries(w.latest_price || 5000) } };
    }
    if (rest[2] === 'shareholders') {
      const groups: StockShareholdersResponse['groups'] = [
        {
          group_key: 'share_id:10421',
          shareholder_name: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
          shareholder_type: 'legal',
          shares: Math.round((w.total_company_shares || 1e10) * 0.241),
          ownership_percent: 24.1,
          shares_change: 42_500_000,
          change_type: 'increase',
          basis: 'verified',
          unresolved: false,
          merged_count: 2,
          members: [
            { id_scheme: 'share_id', shareholder_id: 10421 },
            { id_scheme: 'ondate', shareholder_id: 99124 },
          ],
        },
        {
          group_key: 'share_id:10002',
          shareholder_name: 'سازمان توسعه و نوسازی معادن و صنایع معدنی (ایمیدرو)',
          shareholder_type: 'legal',
          shares: Math.round((w.total_company_shares || 1e10) * 0.175),
          ownership_percent: 17.5,
          shares_change: 0,
          change_type: 'unchanged',
          basis: 'single',
          unresolved: false,
          merged_count: 1,
          members: [{ id_scheme: 'share_id', shareholder_id: 10002 }],
        },
        {
          group_key: 'share_id:10944',
          shareholder_name: 'شرکت سرمایه‌گذاری صبا تأمین',
          shareholder_type: 'legal',
          shares: Math.round((w.total_company_shares || 1e10) * 0.084),
          ownership_percent: 8.4,
          shares_change: -5_100_000,
          change_type: 'decrease',
          basis: 'inferred',
          unresolved: false,
          merged_count: 2,
          members: [{ id_scheme: 'share_id', shareholder_id: 10944 }],
        },
        {
          group_key: 'share_id:88310',
          shareholder_name: 'شخص حقیقی',
          shareholder_type: 'individual',
          shares: Math.round((w.total_company_shares || 1e10) * 0.013),
          ownership_percent: 1.3,
          shares_change: 1_200_000,
          change_type: 'increase',
          basis: 'single',
          unresolved: false,
          merged_count: 1,
          members: [{ id_scheme: 'share_id', shareholder_id: 88310 }],
        },
        {
          group_key: 'share_id:88991',
          shareholder_name: 'شخص حقیقی',
          shareholder_type: 'individual',
          shares: Math.round((w.total_company_shares || 1e10) * 0.011),
          ownership_percent: 1.1,
          shares_change: 0,
          change_type: 'unchanged',
          basis: 'single',
          unresolved: false,
          merged_count: 1,
          members: [{ id_scheme: 'share_id', shareholder_id: 88991 }],
        },
      ];
      const payload: StockShareholdersResponse = {
        total: groups.length,
        rows: groups,
        date_jalali: qs.get('date_jalali') || '1405/09/18',
        groups,
        resolved_shareholder_count: groups.length,
        unquantified_count: 0,
        resolved_shares: groups.reduce((acc, g) => acc + (g.shares || 0), 0),
        resolved_ownership_percent_sum: w.resolved_ownership_percent_sum,
        unresolved_count: 0,
        status: 'ok',
        status_note: null,
      };
      return { kind: 'json', data: payload };
    }
    if (rest[2] === 'ownership-series') {
      const prices = buildPriceSeries(w.latest_price || 5000);
      const company_series = prices.map((p, i) => ({
        time: p.time,
        value: Number((66.5 + Math.sin(i * 0.14) * 1.8).toFixed(2)),
      }));
      const company_shares_series = prices.map((p, i) => ({
        time: p.time,
        value: Math.round((w.total_company_shares || 1e10) * (0.66 + Math.sin(i * 0.14) * 0.015)),
      }));
      const holder_series = qs.get('shareholder_id')
        ? prices.map((p, i) => ({
            time: p.time,
            value: Number((18.2 + Math.cos(i * 0.12) * 0.9).toFixed(2)),
          }))
        : [];
      const payload: StockOwnershipSeriesResponse = {
        company_series,
        company_shares_series,
        holder_series,
        events: [
          {
            date_jalali: '1405/09/16',
            date_gregorian: prices[prices.length - 3]?.time || '2026-12-07',
            shareholder_name: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
            change_type: 'increase',
            shares_change: 42_500_000,
            ownership_percent_calculated: 24.1,
            value_rial: 204_850_000_000,
          },
          {
            date_jalali: '1405/08/25',
            date_gregorian: prices[Math.max(0, prices.length - 18)]?.time || '2026-11-16',
            shareholder_name: 'شرکت سرمایه‌گذاری صبا تأمین',
            change_type: 'decrease',
            shares_change: -5_100_000,
            ownership_percent_calculated: 8.4,
            value_rial: 24_500_000_000,
          },
        ],
      };
      return { kind: 'json', data: payload };
    }
    if (rest[2] === 'corporate-actions') {
      const payload: { corporate_actions: CorporateActionItem[] } = {
        corporate_actions: [
          {
            event_date_gregorian: '2026-09-20',
            event_date_jalali: '1405/06/29',
            effective_date_jalali: '1405/07/04',
            action_type: 'capital_increase',
            old_total_shares: 100_000_000_000,
            new_total_shares: 132_000_000_000,
            capital_increase_ratio: 1.32,
            share_ratio_new_over_old: 1.32,
            verification_status: 'verified',
          },
        ],
      };
      return { kind: 'json', data: payload };
    }
    if (rest[2] === 'data-quality') {
      const payload: DataQualityResponse = {
        data_gaps: [
          {
            field: 'holdings',
            date_from: '1404/12/25',
            date_to: '1405/01/04',
            reason: 'تعطیلات رسمی پایان سال و عدم انتشار فهرست عمده',
          },
        ],
        reconciliation: [
          {
            category: 'identity_dedup',
            description: 'تطبیق شناسه دوقلوی ondate با share_id:10421 با دقت ۱۰۰٪ سهام و نام',
            date_jalali: '1405/09/18',
          },
        ],
      };
      return { kind: 'json', data: payload };
    }
  }

  if (method === 'GET' && rest[0] === 'shareholders' && rest[1] === 'search') {
    const q = (qs.get('q') || '').trim();
    const sym = (qs.get('symbol') || '').trim();
    const stype = qs.get('shareholder_type') || 'ALL';
    const minPct = Number(qs.get('min_ownership') || '0');
    const multi = qs.get('multi_company_only') === 'true';
    const rows: ShareholderSearchGroup[] = [
      {
        group_id: 'share_id:10421',
        id_scheme: 'share_id',
        shareholder_id: 10421,
        shareholder_name: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
        shareholder_type: 'legal',
        n_companies: 3,
        latest_ownership_pct: 24.1,
        latest_shares_change: 42_500_000,
        first_observed_date_jalali: '1398/04/10',
        last_observed_date_jalali: '1405/09/18',
        symbols: [
          {
            ins_code: '46348559193224090',
            symbol: 'فولاد',
            id_scheme: 'share_id',
            shareholder_id: 10421,
            latest_date: '2026-12-09',
            shares: 31_812_000_000,
            market_value: 153_333_840_000_000,
            latest_ownership_pct: 24.1,
            latest_shares_change: 42_500_000,
          },
          {
            ins_code: '35425587644337450',
            symbol: 'فملی',
            id_scheme: 'share_id',
            shareholder_id: 10421,
            latest_date: '2026-12-09',
            shares: 12_400_000_000,
            market_value: 76_260_000_000_000,
            latest_ownership_pct: 11.81,
            latest_shares_change: 0,
          },
        ],
      },
      {
        group_id: 'share_id:10944',
        id_scheme: 'share_id',
        shareholder_id: 10944,
        shareholder_name: 'شرکت سرمایه‌گذاری صبا تأمین',
        shareholder_type: 'legal',
        n_companies: 2,
        latest_ownership_pct: 8.4,
        latest_shares_change: -5_100_000,
        first_observed_date_jalali: '1399/01/20',
        last_observed_date_jalali: '1405/09/18',
        symbols: [
          {
            ins_code: '46348559193224090',
            symbol: 'فولاد',
            id_scheme: 'share_id',
            shareholder_id: 10944,
            latest_date: '2026-12-09',
            shares: 11_088_000_000,
            market_value: 53_444_160_000_000,
            latest_ownership_pct: 8.4,
            latest_shares_change: -5_100_000,
          },
          {
            ins_code: '778253364357513',
            symbol: 'وبملت',
            id_scheme: 'share_id',
            shareholder_id: 10944,
            latest_date: '2026-12-09',
            shares: 1_497_600_000,
            market_value: 5_106_816_000_000,
            latest_ownership_pct: 2.08,
            latest_shares_change: 0,
          },
        ],
      },
      {
        group_id: 'share_id:88310',
        id_scheme: 'share_id',
        shareholder_id: 88310,
        shareholder_name: 'شخص حقیقی',
        shareholder_type: 'individual',
        n_companies: 1,
        latest_ownership_pct: 1.3,
        latest_shares_change: 1_200_000,
        first_observed_date_jalali: '1403/05/12',
        last_observed_date_jalali: '1405/09/18',
        symbols: [
          {
            ins_code: '46348559193224090',
            symbol: 'فولاد',
            id_scheme: 'share_id',
            shareholder_id: 88310,
            latest_date: '2026-12-09',
            shares: 1_716_000_000,
            market_value: 8_271_120_000_000,
            latest_ownership_pct: 1.3,
            latest_shares_change: 1_200_000,
          },
        ],
      },
    ].filter((g) => {
      if (q && !(g.shareholder_name || '').includes(q) && !g.group_id.includes(q)) return false;
      if (sym && !g.symbols.some((s) => s.symbol.includes(sym))) return false;
      if (stype !== 'ALL' && g.shareholder_type !== stype) return false;
      if (minPct && (g.latest_ownership_pct || 0) < minPct) return false;
      if (multi && g.n_companies < 2) return false;
      return true;
    });
    return { kind: 'json', data: { rows } };
  }

  if (method === 'GET' && rest[0] === 'shareholders' && rest[1] === 'observation-history') {
    const prices = buildPriceSeries(5000);
    return {
      kind: 'json',
      data: {
        history: prices.slice(-45).map((p, i) => ({
          time: p.time,
          value: Number((11.4 + Math.sin(i * 0.2) * 0.6).toFixed(2)),
        })),
      },
    };
  }

  if (method === 'GET' && rest[0] === 'portfolios' && rest[1] === 'investors') {
    const q = (qs.get('q') || '').trim();
    const investors: PortfolioInvestorListItem[] = [
      {
        id: 'share_id:10421',
        canonical_name: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
        verified_links_count: 14,
        inferred_links_count: 3,
        linked_records_count: 420,
      },
      {
        id: 'share_id:10944',
        canonical_name: 'شرکت سرمایه‌گذاری صبا تأمین',
        verified_links_count: 19,
        inferred_links_count: 5,
        linked_records_count: 380,
      },
      {
        id: 'share_id:10002',
        canonical_name: 'سازمان توسعه و نوسازی معادن (ایمیدرو)',
        verified_links_count: 11,
        inferred_links_count: 0,
        linked_records_count: 290,
      },
    ].filter((inv) => !q || inv.canonical_name.includes(q) || inv.id.includes(q));
    return { kind: 'json', data: { investors } };
  }

  if (method === 'GET' && rest[0] === 'portfolios' && rest.length === 3 && rest[2] === 'history') {
    const invId = decodeURIComponent(rest[1]);
    const insCode = qs.get('ins_code') || '46348559193224090';
    const payload: PortfolioHistoryResponse = {
      investor_id: invId,
      ins_code: insCode,
      total: 3,
      limit: 100,
      offset: 0,
      rows: [
        {
          symbol: 'فولاد',
          date: '2026-12-09',
          date_jalali: '1405/09/18',
          change_type: 'increase',
          change_classification: 'disclosed_increase',
          shares: 31_812_000_000,
          previous_date: '2026-12-07',
          previous_date_jalali: '1405/09/16',
          previous_shares: 31_769_500_000,
          shares_change: 42_500_000,
          shares_change_percent: 0.13,
          ownership_percent_calculated: 24.1,
          total_company_shares: 132_000_000_000,
          reference_price: 4820,
          reference_price_date_jalali: '1405/09/18',
          estimated_holding_value_rial: 153_333_840_000_000,
          estimated_change_value_rial: 204_850_000_000,
          corporate_action: null,
          entry_status: null,
          valuation_status: 'valued',
          identity_conflict: false,
          note: null,
        },
        {
          symbol: 'فولاد',
          date: '2026-11-16',
          date_jalali: '1405/08/25',
          change_type: 'unchanged',
          change_classification: 'observed_no_change',
          shares: 31_769_500_000,
          previous_date: '2026-11-01',
          previous_date_jalali: '1405/08/10',
          previous_shares: 31_769_500_000,
          shares_change: 0,
          shares_change_percent: 0,
          ownership_percent_calculated: 24.07,
          total_company_shares: 132_000_000_000,
          reference_price: 4650,
          reference_price_date_jalali: '1405/08/25',
          estimated_holding_value_rial: 147_728_175_000_000,
          estimated_change_value_rial: 0,
          corporate_action: null,
          entry_status: null,
          valuation_status: 'valued',
          identity_conflict: false,
          note: null,
        },
      ],
    };
    return { kind: 'json', data: payload };
  }

  if (method === 'GET' && rest[0] === 'portfolios' && rest.length === 2) {
    const invId = decodeURIComponent(rest[1]);
    const prices = buildPriceSeries(4820);
    const payload: PortfolioDetailResponse = {
      investor: {
        id: invId,
        canonical_name:
          invId === 'share_id:10944'
            ? 'شرکت سرمایه‌گذاری صبا تأمین'
            : 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
        verification_status: 'verified_same_source_row',
      },
      identity_evidence: {
        registry_identity_status: 'verified_same_source_row',
        shareholder_type: 'legal',
        first_seen_date_jalali: '1398/04/10',
        last_seen_date_jalali: '1405/09/18',
        linked_records_count: 420,
        verified_links_count: 14,
        inferred_links_count: 3,
        positions_by_tier: { confirmed: 2, probable: 1, uncertain: 0 },
        linked_identity_ids: [invId, 'ondate:99124'],
      },
      summary: {
        confirmed_combined_value_rial: 229_593_840_000_000,
        probable_combined_value_rial: 18_420_000_000_000,
        positions_missing_price_count: 0,
        confirmed_companies_count: 2,
        probable_companies_count: 1,
        uncertain_candidates_count: 0,
      },
      history_series: prices.slice(-60).map((p, i) => ({
        time: p.time,
        value: Math.round(215_000_000_000_000 + Math.sin(i * 0.16) * 14_000_000_000_000),
      })),
      sector_affinity: {
        status: 'ok',
        registry: { available: true, instrument_count: 742 },
        official_groups: [
          {
            code: '27',
            label: 'فلزات اساسی',
            current_weight_pct: 66.8,
            historical_affinity_pct: 64.2,
            rotation_direction: 'increasing',
            recent_net_change_value_rial: 204_850_000_000,
            interest_score: 84,
          },
          {
            code: '13',
            label: 'استخراج کانه‌های فلزی',
            current_weight_pct: 33.2,
            historical_affinity_pct: 35.8,
            rotation_direction: 'decreasing',
            recent_net_change_value_rial: -41_200_000_000,
            interest_score: 61,
          },
        ],
      },
      historical_summary: {
        symbols_count: 4,
        observations_count: 420,
        change_events_count: 48,
        identity_conflicts_count: 0,
      },
      historical_symbols: [
        {
          ins_code: '46348559193224090',
          symbol: 'فولاد',
          first_observation_date_jalali: '1398/04/10',
          last_observation_date_jalali: '1405/09/18',
          last_observation_shares: 31_812_000_000,
          latest_company_observation_date: '2026-12-09',
          exit_status: 'currently_disclosed',
          exit_status_label: 'currently_disclosed',
          observations_count: 210,
        },
        {
          ins_code: '35425587644337450',
          symbol: 'فملی',
          first_observation_date_jalali: '1399/02/15',
          last_observation_date_jalali: '1405/09/18',
          last_observation_shares: 12_400_000_000,
          latest_company_observation_date: '2026-12-09',
          exit_status: 'currently_disclosed',
          exit_status_label: 'currently_disclosed',
          observations_count: 165,
        },
        {
          ins_code: '22914055110922',
          symbol: 'فخوز',
          first_observation_date_jalali: '1400/03/01',
          last_observation_date_jalali: '1404/05/12',
          last_observation_shares: 450_000_000,
          latest_company_observation_date: '2026-12-09',
          exit_status: 'assumed_sold',
          exit_status_label: 'assumed_sold',
          observations_count: 45,
        },
      ],
      confirmed_positions: [
        {
          symbol: 'فولاد',
          observation_date_jalali: '1405/09/18',
          shares: 31_812_000_000,
          ownership_percent_calculated: 24.1,
          price: 4_820,
          price_date: '2026-12-09',
          price_date_jalali: '1405/09/18',
          valuation_status: 'valued',
          holding_value_rial: 153_333_840_000_000,
          id_scheme: 'share_id',
          shareholder_id: 10421,
          identity_status: 'verified_same_source_row',
        },
        {
          symbol: 'فملی',
          observation_date_jalali: '1405/09/18',
          shares: 12_400_000_000,
          ownership_percent_calculated: 11.81,
          price: 6_150,
          price_date: '2026-12-09',
          price_date_jalali: '1405/09/18',
          valuation_status: 'valued',
          holding_value_rial: 76_260_000_000_000,
          id_scheme: 'share_id',
          shareholder_id: 10421,
          identity_status: 'verified_same_source_row',
        },
      ],
      probable_positions: [
        {
          symbol: 'آریا',
          observation_date_jalali: '1405/09/18',
          shares: 1_475_961_538,
          ownership_percent_calculated: 8.2,
          price: 12_480,
          price_date: '2026-12-09',
          price_date_jalali: '1405/09/18',
          valuation_status: 'valued',
          holding_value_rial: 18_420_000_000_000,
          id_scheme: 'ondate',
          shareholder_id: 99124,
          identity_status: 'inferred_exact_match',
        },
      ],
      uncertain_candidates: [],
    };
    return { kind: 'json', data: payload };
  }

  if (method === 'GET' && rest[0] === 'investor-network') {
    const days = Number(qs.get('days') || '180');
    const payload: InvestorNetworkResponse = {
      source: 'sqlite_sidecar',
      window_days: days,
      cutoff_date: '2026-12-09',
      universe_limit: Number(qs.get('limit') || '350'),
      candidate_investors_scanned: 1420,
      events_scanned: 6840,
      events_used: 412,
      pair_comparisons: 9240,
      truncated: false,
      nodes: [
        {
          id: 'share_id:10421',
          name: 'توسعه معادن و فلزات',
          degree: 3,
          event_count: 14,
          increase_events: 10,
          decrease_events: 4,
          instrument_count: 5,
          linked_records_count: 420,
          sector_labels: ['فلزات اساسی', 'استخراج کانه‌های فلزی'],
        },
        {
          id: 'share_id:10944',
          name: 'سرمایه‌گذاری صبا تأمین',
          degree: 3,
          event_count: 19,
          increase_events: 11,
          decrease_events: 8,
          instrument_count: 7,
          linked_records_count: 380,
          sector_labels: ['فلزات اساسی', 'بانک‌ها و موسسات اعتباری'],
        },
        {
          id: 'share_id:10002',
          name: 'ایمیدرو',
          degree: 2,
          event_count: 8,
          increase_events: 6,
          decrease_events: 2,
          instrument_count: 4,
          linked_records_count: 290,
          sector_labels: ['فلزات اساسی'],
        },
        {
          id: 'share_id:20814',
          name: 'صندوق بازنشستگی صنعت نفت',
          degree: 2,
          event_count: 11,
          increase_events: 5,
          decrease_events: 6,
          instrument_count: 6,
          linked_records_count: 310,
          sector_labels: ['فرآورده‌های نفتی'],
        },
        {
          id: 'share_id:55102',
          name: 'صندوق بازارگردانی تدبیرگران فردا',
          degree: 2,
          event_count: 22,
          increase_events: 13,
          decrease_events: 9,
          instrument_count: 9,
          linked_records_count: 510,
          sector_labels: ['محصولات شیمیایی', 'فلزات اساسی'],
        },
      ],
      edges: [
        {
          from: 'share_id:10421',
          to: 'share_id:10002',
          score: 84.5,
          evidence_count: 9,
          increase_matches: 7,
          decrease_matches: 2,
          shared_instruments: 3,
          avg_gap_days: 6.4,
          last_evidence_date: '2026-12-07',
          instrument_examples: ['فولاد', 'فملی', 'فخوز'],
          sector_labels: ['فلزات اساسی'],
        },
        {
          from: 'share_id:10421',
          to: 'share_id:10944',
          score: 62.0,
          evidence_count: 6,
          increase_matches: 4,
          decrease_matches: 2,
          shared_instruments: 2,
          avg_gap_days: 11.2,
          last_evidence_date: '2026-11-28',
          instrument_examples: ['فولاد', 'فملی'],
          sector_labels: ['فلزات اساسی'],
        },
        {
          from: 'share_id:10944',
          to: 'share_id:20814',
          score: 51.2,
          evidence_count: 5,
          increase_matches: 3,
          decrease_matches: 2,
          shared_instruments: 2,
          avg_gap_days: 14.0,
          last_evidence_date: '2026-12-02',
          instrument_examples: ['شپنا', 'وبملت'],
          sector_labels: ['فرآورده‌های نفتی'],
        },
        {
          from: 'share_id:10421',
          to: 'share_id:55102',
          score: 45.8,
          evidence_count: 4,
          increase_matches: 3,
          decrease_matches: 1,
          shared_instruments: 2,
          avg_gap_days: 9.5,
          last_evidence_date: '2026-12-01',
          instrument_examples: ['فولاد', 'آریا'],
          sector_labels: ['فلزات اساسی', 'محصولات شیمیایی'],
        },
      ],
      groups: [
        { label: 'فلزات اساسی', investor_count: 4 },
        { label: 'استخراج کانه‌های فلزی', investor_count: 1 },
        { label: 'فرآورده‌های نفتی', investor_count: 1 },
        { label: 'محصولات شیمیایی', investor_count: 1 },
      ],
      counts: {
        investors: 5,
        edges: 4,
        events: 74,
        increase_events: 45,
        decrease_events: 29,
      },
      sector_registry: { available: true, instruments: 742 },
      methodology: [],
    };
    return { kind: 'json', data: payload };
  }

  if (method === 'POST' && rest[0] === 'screener' && rest[1] === 'query') {
    const rows: ScreenerRow[] = [
      {
        symbol: 'فولاد',
        market: 'TSE',
        shareholder_name: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
        ownership_percent_calculated: 24.1,
        shares_change: 42_500_000,
        disclosed_ownership_percent_sum: 68.12,
      },
      {
        symbol: 'فملی',
        market: 'TSE',
        shareholder_name: 'سازمان توسعه و نوسازی معادن (ایمیدرو)',
        ownership_percent_calculated: 17.5,
        shares_change: 25_000_000,
        disclosed_ownership_percent_sum: 72.18,
      },
      {
        symbol: 'آریا',
        market: 'IFB',
        shareholder_name: 'شرکت سرمایه‌گذاری توسعه معادن و فلزات',
        ownership_percent_calculated: 8.2,
        shares_change: 0,
        disclosed_ownership_percent_sum: 81.25,
      },
    ];
    return { kind: 'json', data: { rows } };
  }

  if (method === 'GET' && rest[0] === 'watchlists' && rest[1] === 'default') {
    const items = state.watchlist.map((sym) => {
      const w = SAMPLE_WATCH.find((r) => r.symbol === sym);
      return {
        symbol: sym,
        company_name: w?.company_name || sym,
        market: w?.market || 'TSE',
        disclosed_shareholder_count: w?.disclosed_shareholder_count ?? null,
        resolved_shareholder_count: w?.resolved_shareholder_count ?? null,
        disclosed_ownership_percent_sum: w?.disclosed_ownership_percent_sum ?? null,
        resolved_ownership_percent_sum: w?.resolved_ownership_percent_sum ?? null,
        resolved_status: w?.resolved_status ?? 'ok',
        resolved_status_note: w?.resolved_status_note ?? null,
        market_value: w?.market_value ?? null,
        latest_price: w?.latest_price ?? null,
      };
    });
    return { kind: 'json', data: { items } };
  }

  if (method === 'POST' && rest[0] === 'watchlists' && rest[1] === 'default' && rest[2] === 'symbols') {
    const b = (body || {}) as { symbol?: string };
    const sym = String(b.symbol || '').trim();
    if (sym && !state.watchlist.includes(sym)) state.watchlist.push(sym);
    return { kind: 'json', data: { ok: true } };
  }

  if (method === 'DELETE' && rest[0] === 'watchlists' && rest[1] === 'default' && rest[2] === 'symbols' && rest[3]) {
    const sym = decodeURIComponent(rest[3]);
    state.watchlist = state.watchlist.filter((s) => s !== sym);
    return { kind: 'json', data: { ok: true } };
  }

  // Pro Workspace fixtures
  if (method === 'GET' && rest[0] === 'workspace' && rest[1] === 'summary') {
    const summary: WorkspaceSummaryResponse = {
      watchlists: state.proWatchlists.length,
      watchlist_symbols: Object.values(state.proWatchlistItems).reduce((s, a) => s + a.length, 0),
      followed_entities: {
        investor: state.entities.filter((e) => e.entity_type === 'investor').length,
        company: state.entities.filter((e) => e.entity_type === 'company').length,
      },
    };
    return { kind: 'json', data: summary };
  }

  if (method === 'GET' && rest[0] === 'workspace' && rest[1] === 'watchlists' && rest.length === 2) {
    return { kind: 'json', data: { watchlists: state.proWatchlists } };
  }

  if (method === 'POST' && rest[0] === 'workspace' && rest[1] === 'watchlists' && rest.length === 2) {
    const b = (body || {}) as { name?: string; description?: string };
    const created: WorkspaceWatchlist = {
      id: `wl-${Date.now()}`,
      name: String(b.name || 'واچ‌لیست جدید'),
      description: b.description || null,
      sort_order: state.proWatchlists.length,
      is_default: false,
      created_at: new Date().toISOString(),
    };
    state.proWatchlists.push(created);
    state.proWatchlistItems[created.id] = [];
    return { kind: 'json', data: { watchlist: created } };
  }

  if (method === 'GET' && rest[0] === 'workspace' && rest[1] === 'watchlists' && rest.length === 3) {
    const wl = state.proWatchlists.find((w) => w.id === rest[2]) || state.proWatchlists[0];
    return { kind: 'json', data: { watchlist: wl, items: state.proWatchlistItems[wl.id] || [] } };
  }

  if (method === 'DELETE' && rest[0] === 'workspace' && rest[1] === 'watchlists' && rest.length === 3) {
    state.proWatchlists = state.proWatchlists.filter((w) => w.id !== rest[2]);
    return { kind: 'json', data: { deleted: true } };
  }

  if (method === 'POST' && rest[0] === 'workspace' && rest[1] === 'watchlists' && rest[3] === 'symbols') {
    const b = (body || {}) as { instrument_key?: string; symbol?: string; note?: string };
    const listId = rest[2];
    const items = state.proWatchlistItems[listId] || [];
    const item: WorkspaceWatchlistItem = {
      id: `item-${Date.now()}`,
      instrument_key: String(b.instrument_key || b.symbol || ''),
      symbol_snapshot: String(b.symbol || b.instrument_key || ''),
      note: b.note || null,
      tags: [],
      position: items.length,
      created_at: new Date().toISOString(),
    };
    state.proWatchlistItems[listId] = [...items.filter((i) => i.instrument_key !== item.instrument_key), item];
    return { kind: 'json', data: { item } };
  }

  if (method === 'DELETE' && rest[0] === 'workspace' && rest[1] === 'watchlists' && rest[3] === 'symbols' && rest[4]) {
    const listId = rest[2];
    const key = decodeURIComponent(rest[4]);
    state.proWatchlistItems[listId] = (state.proWatchlistItems[listId] || []).filter(
      (i) => i.instrument_key !== key,
    );
    return { kind: 'json', data: { deleted: true } };
  }

  if (method === 'GET' && rest[0] === 'workspace' && rest[1] === 'entities' && rest.length === 2) {
    const t = qs.get('entity_type');
    const entities = t ? state.entities.filter((e) => e.entity_type === t) : state.entities;
    return { kind: 'json', data: { entities } };
  }

  if (method === 'POST' && rest[0] === 'workspace' && rest[1] === 'entities' && rest.length === 2) {
    const b = (body || {}) as {
      entity_type: 'investor' | 'company';
      display_name: string;
      id_scheme?: string;
      shareholder_id?: string;
      instrument_key?: string;
      note?: string;
    };
    const stable =
      b.entity_type === 'investor'
        ? `investor:${b.id_scheme}:${b.shareholder_id}`
        : `company:${b.instrument_key}`;
    const existing = state.entities.find((e) => e.stable_entity_key === stable);
    if (existing) return { kind: 'json', data: { entity: existing } };
    const created: WorkspaceEntity = {
      id: `ent-${Date.now()}`,
      entity_type: b.entity_type,
      id_scheme: b.id_scheme || null,
      shareholder_id: b.shareholder_id || null,
      instrument_key: b.instrument_key || null,
      stable_entity_key: stable,
      display_snapshot: b.display_name,
      folder: null,
      note: b.note || null,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    state.entities.unshift(created);
    return { kind: 'json', data: { entity: created } };
  }

  if (method === 'DELETE' && rest[0] === 'workspace' && rest[1] === 'entities' && rest.length === 3) {
    state.entities = state.entities.filter((e) => e.id !== rest[2]);
    return { kind: 'json', data: { deleted: true } };
  }

  if (method === 'GET' && rest[0] === 'workspace' && rest[1] === 'entities' && rest[3] === 'dossier') {
    const ent = state.entities.find((e) => e.id === rest[2]);
    if (!ent || ent.entity_type === 'company') return null;
    const p = resolvePreviewFixture('GET', `/api/v1/portfolios/${ent.id_scheme}:${ent.shareholder_id}`);
    return p ? { kind: 'json', data: { entity: ent, ...(p.data as Record<string, unknown>) } } : null;
  }

  if (method === 'GET' && rest[0] === 'workspace' && rest[1] === 'alerts') {
    return { kind: 'json', data: { rules: state.alerts } };
  }

  if (method === 'POST' && rest[0] === 'workspace' && rest[1] === 'alerts') {
    const b = (body || {}) as Partial<WorkspaceAlertRule>;
    const created: WorkspaceAlertRule = {
      id: `rule-${Date.now()}`,
      scope: b.scope || 'global',
      scope_id: b.scope_id || null,
      event_type: b.event_type || 'position_change_pct',
      threshold: b.threshold || {},
      comparison_window: b.comparison_window || 'latest',
      cooldown_seconds: b.cooldown_seconds || 3600,
      channels: b.channels || ['in_app'],
      is_enabled: b.is_enabled ?? true,
      last_triggered_at: null,
      created_at: new Date().toISOString(),
    };
    state.alerts.unshift(created);
    return { kind: 'json', data: { rule: created } };
  }

  if (method === 'GET' && rest[0] === 'workspace' && rest[1] === 'alert-events') {
    return { kind: 'json', data: { events: state.alertEvents, limit: 50, offset: 0 } };
  }

  // Admin read fixtures (501 mutations are NEVER mocked)
  if (method === 'GET' && rest[0] === 'admin' && rest[1] === 'overview') {
    const ov: AdminOverviewResponse = {
      manifests_by_status: { completed: 738, failed: 4, pending: 0, processing: 0 },
      totals: { total_discovered_files: 742, last_successful_ingestion: '2026-12-09T14:30:00Z' },
      sqlite_health: { healthy: true, unique_symbols: 742, holdings_records: 4_820_190 },
      latest_run: null,
      ingestion_subprocess_running: false,
    };
    return { kind: 'json', data: ov };
  }

  if (method === 'GET' && rest[0] === 'admin' && rest[1] === 'manifests') {
    const rows: AdminManifestRow[] = [
      {
        file_name: 'فولاد_46348559193224090.xlsx',
        symbol: 'فولاد',
        holdings_rows: 18420,
        last_stage: 'export',
        status: 'completed',
        last_error: null,
      },
      {
        file_name: '.شپنا_7745894403636165.tmp-842-ab12.xlsx',
        symbol: 'شپنا',
        holdings_rows: 12910,
        last_stage: 'export',
        status: 'failed',
        last_error: 'فایل موقت ناتمام از یک خروجی نیمه‌کاره است.',
      },
    ];
    return { kind: 'json', data: { rows } };
  }

  if (method === 'GET' && rest[0] === 'admin' && rest[1] === 'errors') {
    const errors: AdminErrorRow[] = [
      {
        id: 412,
        file_name: 'شپنا_7745894403636165.xlsx',
        sheet_name: 'RECONCILIATION_WARN',
        row_number: 184,
        error_message: 'جمع درصد سهام‌داران عمده در تاریخ ۱۴۰۵/۰۸/۱۱ نیازمند بازبینی است.',
      },
    ];
    return { kind: 'json', data: { errors } };
  }

  if (method === 'GET' && rest[0] === 'admin' && rest[1] === 'identity' && rest[2] === 'queue') {
    const queue: AdminIdentityQueueRow[] = [
      {
        id: 19,
        ins_code: '7745894403636165',
        scheme_a: 'ondate',
        id_a: 74112,
        scheme_b: 'share_id',
        id_b: 20814,
        evidence: 'تطابق دقیق سهام در ۵ تاریخ؛ تفاوت جزئی در نگارش نام',
        status: 'review',
        observed_name: 'صندوق بازنشستگی صنعت نفت',
        symbol: 'شپنا',
        id_scheme: 'ondate',
        raw_source_id: '74112',
        link_status: 'review',
      },
    ];
    return { kind: 'json', data: { queue } };
  }

  return null;
}
