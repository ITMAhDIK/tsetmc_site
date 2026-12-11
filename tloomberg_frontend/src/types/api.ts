export type ThemeMode = 'dark' | 'light';
export type CurrencyMode = 'IRR' | 'IRT';
export type DateMode = 'jalali' | 'gregorian';

export interface MarketOverviewSummary {
  total_companies: number;
  tse_companies: number;
  ifb_companies: number;
  unknown_market_companies: number;
  earliest_date_jalali: string | null;
  latest_date_jalali: string | null;
  total_holdings_rows: number;
  last_updated_at: string | null;
}

export interface OwnershipChangeHighlight {
  symbol: string;
  shareholder_name: string;
  shares_change: number;
  value_rial?: number | null;
  id_scheme?: string;
  shareholder_id?: string | number;
}

export interface RecentlyObservedHolder {
  symbol: string;
  shareholder_name: string;
  ownership_percent_calculated: number | null;
  id_scheme?: string;
  shareholder_id?: string | number;
}

export interface MarketOverviewResponse {
  summary: MarketOverviewSummary;
  top_ownership_changes: OwnershipChangeHighlight[];
  top_changes_date_jalali: string | null;
  recently_observed_shareholders: RecentlyObservedHolder[];
}

export interface MarketWatchRow {
  symbol: string;
  company_name: string | null;
  market: 'TSE' | 'IFB' | 'UNKNOWN' | string;
  total_company_shares: number | null;
  disclosed_shareholder_count: number | null;
  disclosed_ownership_percent_sum: number | null;
  resolved_shareholder_count: number | null;
  resolved_ownership_percent_sum: number | null;
  resolved_unresolved_count: number | null;
  resolved_status: string | null;
  resolved_status_note: string | null;
  raw_ownership_percent_sum: number | null;
  latest_price: number | null;
  latest_price_date: string | null;
  market_value: number | null;
  total_shareholder_count: number | null;
  latest_date_jalali: string | null;
}

export interface MarketWatchResponse {
  total: number;
  rows: MarketWatchRow[];
}

export interface StockSearchResult {
  symbol: string;
  company_name: string | null;
  market: string;
}

export interface StockDetailResponse {
  instrument: {
    symbol: string;
    company_name: string | null;
    market: string;
    ins_code: string;
    cisin: string | null;
    current_issued_shares: number | null;
    first_holding_date_jalali: string | null;
    latest_holding_date_jalali: string | null;
  };
  latest_snapshot: {
    total_company_shares: number | null;
    disclosed_shareholder_count: number | null;
    raw_disclosed_shareholder_count: number | null;
    total_shareholder_count: number | null;
    total_shareholder_count_note: string | null;
    disclosed_ownership_percent_sum: number | null;
    raw_ownership_percent_sum: number | null;
    unresolved_count: number | null;
    status: string | null;
    status_note: string | null;
    data_completeness: string | null;
    latest_price: number | null;
    latest_price_date: string | null;
    market_value: number | null;
  };
  company_history: Array<{
    date_jalali: string;
    disclosed_shareholder_count: number | null;
    disclosed_ownership_percent_sum: number | null;
    raw_ownership_percent_sum: number | null;
    raw_shareholder_count: number | null;
    resolved_shares: number | null;
    resolved: boolean;
    unquantified_count: number | null;
    unresolved_count: number | null;
    unresolved_shares: number | null;
    total_shares: number | null;
    status: string | null;
    status_note: string | null;
  }>;
  available_dates: string[];
}

export interface StockPricePoint {
  time: string;
  date_jalali: string | null;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
}

export interface ShareholderGroupMember {
  id_scheme: string;
  shareholder_id: number | string;
}

export interface ShareholderGroup {
  group_key: string;
  id_scheme?: string;
  shareholder_id?: string | number;
  shareholder_name: string | null;
  shareholder_type: 'legal' | 'individual' | string | null;
  shares: number | null;
  ownership_percent?: number | null;
  ownership_percent_calculated?: number | null;
  shares_change: number | null;
  change_type: string | null;
  basis: string;
  unresolved: boolean;
  merged_count: number;
  _merged?: number;
  members?: ShareholderGroupMember[];
  identity_status?: string | null;
  price?: number | null;
  market_value?: number | null;
}

export interface StockShareholdersResponse {
  total: number;
  rows: ShareholderGroup[];
  date_jalali: string | null;
  groups: ShareholderGroup[];
  resolved_shareholder_count: number;
  unquantified_count: number;
  resolved_shares: number | null;
  resolved_ownership_percent_sum: number | null;
  unresolved_count: number;
  status: string | null;
  status_note: string | null;
}

export interface OwnershipSeriesEvent {
  date_jalali: string | null;
  date_gregorian: string | null;
  shareholder_name: string;
  change_type: string;
  shares_change: number | null;
  ownership_percent_calculated: number | null;
  value_rial: number | null;
}

export interface StockOwnershipSeriesResponse {
  company_series: Array<{ time: string; value: number }>;
  company_shares_series: Array<{ time: string; value: number }>;
  holder_series: Array<{ time: string; value: number }>;
  events: OwnershipSeriesEvent[];
}

export interface CorporateActionItem {
  event_date_gregorian: string | null;
  event_date_jalali: string | null;
  effective_date_jalali: string | null;
  action_type: string;
  old_total_shares: number | null;
  new_total_shares: number | null;
  capital_increase_ratio: number | null;
  share_ratio_new_over_old: number | null;
  verification_status: string | null;
}

export interface DataQualityResponse {
  data_gaps: Array<{
    field: string;
    date_from: string | null;
    date_to: string | null;
    reason: string | null;
  }>;
  reconciliation: Array<{
    category: string;
    description: string;
    date_jalali: string | null;
  }>;
}

export interface ShareholderSearchSymbol {
  ins_code: string;
  symbol: string;
  id_scheme: string;
  shareholder_id: number | string;
  latest_date: string | null;
  shares: number | null;
  market_value: number | null;
  latest_ownership_pct: number | null;
  latest_shares_change: number | null;
}

export interface ShareholderSearchGroup {
  group_id: string;
  id_scheme: string;
  shareholder_id: number | string;
  shareholder_name: string | null;
  shareholder_type: 'legal' | 'individual' | string | null;
  n_companies: number;
  symbols: ShareholderSearchSymbol[];
  latest_ownership_pct: number | null;
  latest_shares_change: number | null;
  first_observed_date_jalali: string | null;
  last_observed_date_jalali: string | null;
}

export interface ScreenerCondition {
  field: string;
  op: '>=' | '<=' | '=' | '>' | '<';
  value: string | number;
}

export interface ScreenerRow {
  symbol: string;
  market: string;
  shareholder_name: string;
  ownership_percent_calculated: number | null;
  shares_change: number | null;
  disclosed_ownership_percent_sum: number | null;
}

export interface PortfolioInvestorListItem {
  id: string;
  canonical_name: string;
  verified_links_count: number;
  inferred_links_count: number;
  linked_records_count: number;
}

export interface PortfolioPosition {
  symbol: string;
  observation_date_jalali: string | null;
  shares: number | null;
  ownership_percent_calculated: number | null;
  price: number | null;
  price_date: string | null;
  price_date_jalali: string | null;
  valuation_status: 'valued' | 'missing_price' | string;
  holding_value_rial: number | null;
  id_scheme: string;
  shareholder_id: number | string;
  identity_status: string | null;
}

export interface SectorAffinityGroup {
  code: string;
  label: string;
  current_weight_pct: number | null;
  historical_affinity_pct: number | null;
  rotation_direction: 'increasing' | 'decreasing' | 'neutral' | string;
  recent_net_change_value_rial: number | null;
  interest_score: number | null;
}

export interface HistoricalSymbolSummary {
  ins_code: string;
  symbol: string;
  first_observation_date_jalali: string | null;
  last_observation_date_jalali: string | null;
  last_observation_shares: number | null;
  latest_company_observation_date: string | null;
  exit_status: 'assumed_sold' | 'currently_disclosed' | 'unknown' | string;
  exit_status_label: string;
  observations_count: number;
}

export interface PortfolioDetailResponse {
  investor: {
    id: string;
    canonical_name: string;
    verification_status: string;
  };
  identity_evidence: {
    registry_identity_status: string | null;
    shareholder_type: string | null;
    first_seen_date_jalali: string | null;
    last_seen_date_jalali: string | null;
    linked_records_count: number;
    verified_links_count: number;
    inferred_links_count: number;
    positions_by_tier: {
      confirmed: number;
      probable: number;
      uncertain: number;
    };
    linked_identity_ids: string[];
  };
  summary: {
    confirmed_combined_value_rial: number;
    probable_combined_value_rial: number;
    positions_missing_price_count: number;
    confirmed_companies_count: number;
    probable_companies_count: number;
    uncertain_candidates_count: number;
  };
  history_series: Array<{
    time: string;
    value: number;
    date_jalali?: string;
    valued_positions_count?: number;
    missing_price_count?: number;
  }>;
  sector_affinity: {
    status: string;
    official_groups: SectorAffinityGroup[];
    dashboard_categories?: unknown[];
    registry?: {
      available?: boolean;
      instrument_count?: number;
    };
  };
  historical_summary: {
    symbols_count: number;
    observations_count: number;
    change_events_count: number;
    identity_conflicts_count: number;
  };
  historical_symbols: HistoricalSymbolSummary[];
  confirmed_positions: PortfolioPosition[];
  probable_positions: PortfolioPosition[];
  uncertain_candidates: PortfolioPosition[];
}

export interface PortfolioHistoryRow {
  symbol: string;
  date: string;
  date_jalali: string | null;
  change_type: string | null;
  change_classification: string | null;
  shares: number | null;
  previous_date: string | null;
  previous_date_jalali: string | null;
  previous_shares: number | null;
  shares_change: number | null;
  shares_change_percent: number | null;
  ownership_percent_calculated: number | null;
  total_company_shares: number | null;
  reference_price: number | null;
  reference_price_date_jalali: string | null;
  estimated_holding_value_rial: number | null;
  estimated_change_value_rial: number | null;
  corporate_action: string | null;
  entry_status: string | null;
  valuation_status: string | null;
  identity_conflict: boolean;
  note: string | null;
}

export interface PortfolioHistoryResponse {
  investor_id: string;
  ins_code: string;
  total: number;
  limit: number;
  offset: number;
  rows: PortfolioHistoryRow[];
}

export interface InvestorNetworkNode {
  id: string;
  name: string;
  degree: number;
  event_count: number;
  increase_events: number;
  decrease_events: number;
  instrument_count: number;
  linked_records_count: number;
  sector_labels: string[];
}

export interface InvestorNetworkEdge {
  from: string;
  to: string;
  score: number;
  evidence_count: number;
  increase_matches: number;
  decrease_matches: number;
  shared_instruments: number;
  avg_gap_days: number;
  last_evidence_date: string | null;
  instrument_examples: string[];
  sector_labels: string[];
}

export interface InvestorNetworkResponse {
  source: string;
  window_days: number;
  cutoff_date: string | null;
  universe_limit: number;
  candidate_investors_scanned: number;
  events_scanned: number;
  events_used: number;
  pair_comparisons: number;
  truncated: boolean;
  nodes: InvestorNetworkNode[];
  edges: InvestorNetworkEdge[];
  groups: Array<{ label: string; investor_count: number }>;
  counts: {
    investors: number;
    edges: number;
    events: number;
    increase_events: number;
    decrease_events: number;
  };
  sector_registry: {
    available: boolean;
    instruments: number;
  };
  methodology: string[];
}

export interface WorkspaceSummaryResponse {
  watchlists: number;
  watchlist_symbols: number;
  followed_entities: {
    investor?: number;
    company?: number;
  };
}

export interface WorkspaceWatchlist {
  id: string;
  name: string;
  description: string | null;
  sort_order: number;
  is_default: boolean;
  created_at: string;
  updated_at?: string;
}

export interface WorkspaceWatchlistItem {
  id: string;
  instrument_key: string;
  symbol_snapshot: string;
  note: string | null;
  tags?: string[] | null;
  position: number;
  created_at: string;
}

export interface WorkspaceEntity {
  id: string;
  entity_type: 'investor' | 'company';
  id_scheme: string | null;
  shareholder_id: string | null;
  instrument_key: string | null;
  stable_entity_key: string;
  display_snapshot: string;
  folder: string | null;
  note: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkspaceAlertRule {
  id: string;
  scope: 'watchlist' | 'entity' | 'global';
  scope_id: string | null;
  event_type: string;
  threshold: Record<string, unknown>;
  comparison_window: string;
  cooldown_seconds: number;
  channels: string[];
  is_enabled: boolean;
  last_triggered_at: string | null;
  created_at: string;
}

export interface WorkspaceAlertEvent {
  id: string;
  rule_id: string;
  event_key: string;
  source_event_ref: string | null;
  observed_at: string;
  payload: Record<string, unknown> & { title?: string };
  notification_ids?: unknown;
  created_at: string;
}

export interface AuthSession {
  demo?: boolean;
  role?: string;
  entitlements?: string[];
  public_id?: string;
  user?: {
    id: string;
    public_id?: string;
    username?: string;
    phone_e164?: string;
    phone_verified_at?: string | null;
    email?: string | null;
    role?: string;
  };
}

export interface AdminOverviewResponse {
  manifests_by_status: {
    completed: number;
    failed: number;
    pending: number;
    processing: number;
  };
  totals: {
    total_discovered_files: number;
    last_successful_ingestion: string | null;
  };
  sqlite_health: {
    healthy: boolean;
    unique_symbols: number;
    holdings_records: number;
  };
  latest_run: {
    status: string;
    total_files: number;
    processed_files: number;
    failed_files: number;
    skipped_files: number;
  } | null;
  ingestion_subprocess_running: boolean;
}

export interface AdminManifestRow {
  file_path?: string;
  file_name: string;
  symbol: string | null;
  holdings_rows: number | null;
  last_stage: string;
  status: string;
  last_error: string | null;
}

export interface AdminErrorRow {
  id: number | string;
  file_name: string | null;
  sheet_name: string | null;
  row_number: number | null;
  error_message: string;
}

export interface AdminIdentityQueueRow {
  id?: number | string;
  ins_code: string;
  scheme_a: string;
  id_a: string | number;
  scheme_b: string;
  id_b: string | number;
  evidence: string | null;
  status: string;
  observed_name?: string;
  symbol?: string;
  id_scheme?: string;
  raw_source_id?: string;
  link_status?: string;
}
