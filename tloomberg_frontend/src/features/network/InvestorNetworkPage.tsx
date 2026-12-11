import { useEffect, useMemo, useRef, useState } from 'react';
import { ExternalLink, Maximize2, RefreshCw, RotateCcw, Search } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  SectionHeader,
  Surface,
} from '../../components/ui/Primitives';
import { ApiRequestError } from '../../services/api/client';
import { portfolioApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type { InvestorNetworkNode, InvestorNetworkResponse } from '../../types/api';
import { fmtGregorianDate, toFa } from '../../utils/formatters';

export function InvestorNetworkPage() {
  const { theme, dateMode, previewMode } = useApp();
  const navigate = useNavigate();

  const [days, setDays] = useState(180);
  const [limit, setLimit] = useState(350);
  const [minScore, setMinScore] = useState(0);
  const [sector, setSector] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [reloadNonce, setReloadNonce] = useState(0);

  const [data, setData] = useState<InvestorNetworkResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isBackendMissing: boolean } | null>(null);

  const graphContainerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<{ destroy: () => void; fit: () => void } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setSelectedId('');

    portfolioApi
      .investorNetwork({ days, limit, min_score: minScore }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        if (
          res.source !== 'sqlite_sidecar' ||
          !Array.isArray(res.nodes) ||
          !Array.isArray(res.edges)
        ) {
          throw new Error('ساختار پاسخ شبکه معتبر نیست یا منبع عملیاتی تأیید نشد.');
        }
        setData(res);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        const missing = err instanceof ApiRequestError ? err.isBackendMissing : false;
        setError({
          message: err instanceof Error ? err.message : 'دریافت گراف شبکه سرمایه‌گذاران ناموفق بود.',
          isBackendMissing: missing,
        });
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [days, limit, minScore, previewMode, reloadNonce]);

  const searchMatches = useMemo(() => {
    if (!data || !searchQuery.trim() || selectedId) return [];
    const q = searchQuery.trim().toLocaleLowerCase('fa');
    return data.nodes
      .filter(
        (n) =>
          n.name.toLocaleLowerCase('fa').includes(q) ||
          n.id.toLocaleLowerCase('fa').includes(q),
      )
      .slice(0, 8);
  }, [data, searchQuery, selectedId]);

  const visibleNodes = useMemo(() => {
    if (!data) return [];
    let list = sector
      ? data.nodes.filter((n) => (n.sector_labels || []).includes(sector))
      : data.nodes;
    if (selectedId) {
      const linked = new Set<string>([selectedId]);
      for (const e of data.edges) {
        if (e.from === selectedId) linked.add(e.to);
        if (e.to === selectedId) linked.add(e.from);
      }
      list = list.filter((n) => linked.has(n.id));
    }
    return list;
  }, [data, sector, selectedId]);

  const visibleEdges = useMemo(() => {
    if (!data) return [];
    const ids = new Set(visibleNodes.map((n) => n.id));
    return data.edges.filter(
      (e) =>
        ids.has(e.from) &&
        ids.has(e.to) &&
        (!selectedId || e.from === selectedId || e.to === selectedId),
    );
  }, [data, visibleNodes, selectedId]);

  // Mount / update Cytoscape.js lazily
  useEffect(() => {
    if (!data || !graphContainerRef.current || visibleNodes.length === 0) return;
    let disposed = false;

    async function initGraph() {
      const cytoscapeModule = await import('cytoscape');
      const cytoscape = cytoscapeModule.default;
      if (disposed || !graphContainerRef.current) return;

      if (cyRef.current) {
        cyRef.current.destroy();
        cyRef.current = null;
      }

      const isDark = theme === 'dark';
      const elements = [
        ...visibleNodes.map((n) => ({
          data: {
            id: n.id,
            label: n.name.slice(0, 22),
            degree: n.degree || 1,
            selected: n.id === selectedId ? 'yes' : 'no',
          },
        })),
        ...visibleEdges.map((e, idx) => ({
          data: {
            id: `edge-${idx}`,
            source: e.from,
            target: e.to,
            score: e.score,
          },
        })),
      ];

      const cy = cytoscape({
        container: graphContainerRef.current,
        elements,
        style: [
          {
            selector: 'node',
            style: {
              'background-color': isDark ? '#3b82f6' : '#1d4ed8',
              'border-color': isDark ? '#93c5fd' : '#ffffff',
              'border-width': 1.5,
              width: 'mapData(degree, 1, 20, 18, 34)',
              height: 'mapData(degree, 1, 20, 18, 34)',
              label: 'data(label)',
              color: isDark ? '#ecf1f8' : '#0f172a',
              'font-size': 11,
              'font-family': 'Vazirmatn, Tahoma, sans-serif',
              'text-valign': 'bottom',
              'text-margin-y': 6,
              'text-wrap': 'wrap',
              'text-max-width': '120px',
              'text-background-color': isDark ? '#101724' : '#ffffff',
              'text-background-opacity': 0.85,
              'text-background-padding': '2px',
              'text-background-shape': 'roundrectangle',
            },
          },
          {
            selector: 'node[selected="yes"]',
            style: {
              'background-color': '#f59e0b',
              'border-color': '#fef3c7',
              'border-width': 3,
            },
          },
          {
            selector: 'edge',
            style: {
              width: 'mapData(score, 10, 100, 1.5, 4.5)',
              'line-color': isDark ? '#475569' : '#94a3b8',
              opacity: 0.72,
              'curve-style': 'bezier',
            },
          },
        ],
        layout:
          visibleNodes.length <= 12
            ? {
                name: 'circle',
                animate: false,
                padding: 56,
                avoidOverlap: true,
                spacingFactor: 1.35,
                nodeDimensionsIncludeLabels: true,
              }
            : {
                name: 'cose',
                animate: false,
                padding: 48,
                nodeDimensionsIncludeLabels: true,
                nodeRepulsion: () => 28000,
                idealEdgeLength: () => (selectedId ? 180 : 165),
                nodeOverlap: 32,
                gravity: 0.2,
              },
      });

      cy.on('tap', 'node', (evt) => {
        const nodeId = evt.target.id();
        setSelectedId(nodeId);
      });

      cyRef.current = cy;
    }

    void initGraph();

    return () => {
      disposed = true;
      cyRef.current?.destroy();
      cyRef.current = null;
    };
  }, [data, visibleNodes, visibleEdges, selectedId, theme]);

  const selectedNode: InvestorNetworkNode | null = useMemo(() => {
    if (!data || !selectedId) return null;
    return data.nodes.find((n) => n.id === selectedId) || null;
  }, [data, selectedId]);

  const directConnections = useMemo(() => {
    if (!data || !selectedNode) return [];
    const nodeMap = new Map(data.nodes.map((n) => [n.id, n]));
    return data.edges
      .filter((e) => e.from === selectedNode.id || e.to === selectedNode.id)
      .map((edge) => {
        const otherId = edge.from === selectedNode.id ? edge.to : edge.from;
        return { edge, other: nodeMap.get(otherId) };
      })
      .filter((x): x is { edge: typeof x.edge; other: InvestorNetworkNode } => Boolean(x.other))
      .sort((a, b) => b.edge.score - a.edge.score);
  }, [data, selectedNode]);

  return (
    <div className="space-y-5">
      <ErrorBanner
        error={error?.message}
        isBackendMissing={error?.isBackendMissing}
        onRetry={() => setReloadNonce((n) => n + 1)}
      />

      {/* Filter Toolbar */}
      <Surface className="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 items-end text-xs">
        <div className="lg:col-span-2 relative space-y-1">
          <label htmlFor="network-search" className="block font-bold text-[var(--text-secondary)]">
            جستجوی سرمایه‌گذار در گراف
          </label>
          <div className="relative">
            <Search
              className="w-3.5 h-3.5 text-[var(--text-muted)] absolute right-3 top-1/2 -translate-y-1/2"
              aria-hidden="true"
            />
            <input
              id="network-search"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                if (selectedId) setSelectedId('');
              }}
              placeholder="نام یا شناسه سرمایه‌گذار…"
              className="w-full pr-8 pl-3 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
            />
          </div>
          {searchMatches.length > 0 && (
            <div className="absolute right-0 left-0 top-full mt-1 z-30 rounded-md bg-[var(--bg-surface)] border border-[var(--border-strong)] shadow-lg max-h-56 overflow-y-auto divide-y divide-[var(--border-hairline)]">
              {searchMatches.map((node) => (
                <button
                  key={node.id}
                  type="button"
                  onClick={() => {
                    setSelectedId(node.id);
                    setSearchQuery(node.name);
                  }}
                  className="w-full text-right px-3 py-2 hover:bg-[var(--bg-hover)] flex items-center justify-between gap-2"
                >
                  <span className="font-medium truncate">{node.name}</span>
                  <span className="num text-[11px] text-[var(--text-muted)]">{node.id}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="space-y-1">
          <label htmlFor="network-days" className="block font-bold text-[var(--text-secondary)]">
            بازه مشاهده
          </label>
          <select
            id="network-days"
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="w-full px-2.5 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
          >
            <option value={90}>۹۰ روز گذشته</option>
            <option value={180}>۱۸۰ روز گذشته</option>
            <option value={365}>۳۶۵ روز گذشته</option>
          </select>
        </div>

        <div className="space-y-1">
          <label htmlFor="network-limit" className="block font-bold text-[var(--text-secondary)]">
            سقف گره‌ها
          </label>
          <select
            id="network-limit"
            value={limit}
            onChange={(e) => setLimit(Number(e.target.value))}
            className="w-full px-2.5 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
          >
            <option value={150}>۱۵۰ گره</option>
            <option value={350}>۳۵۰ گره</option>
            <option value={600}>۶۰۰ گره</option>
          </select>
        </div>

        <div className="space-y-1">
          <label htmlFor="network-sector" className="block font-bold text-[var(--text-secondary)]">
            گروه بورسی
          </label>
          <select
            id="network-sector"
            value={sector}
            onChange={(e) => {
              setSector(e.target.value);
              setSelectedId('');
            }}
            className="w-full px-2.5 py-2 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]"
          >
            <option value="">همهٔ گروه‌ها</option>
            {(data?.groups || []).map((g) => (
              <option key={g.label} value={g.label}>
                {g.label} ({toFa(g.investor_count)})
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setReloadNonce((n) => n + 1)}
            disabled={loading}
            className="flex-1 inline-flex items-center justify-center gap-1 px-2.5 py-2 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            <span>بروزرسانی</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setSelectedId('');
              setSearchQuery('');
              setSector('');
              setMinScore(0);
            }}
            className="inline-flex items-center justify-center gap-1 px-2.5 py-2 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]"
            title="نمای کلی"
          >
            <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        </div>
      </Surface>

      {/* Metrics Strip */}
      <Surface>
        <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x lg:divide-x-reverse divide-[var(--border-hairline)]">
          <div className="p-3.5">
            <div className="text-xs text-[var(--text-secondary)]">سرمایه‌گذاران در گراف</div>
            <div className="text-base font-bold mt-0.5 num">
              {toFa(data?.counts?.investors || 0)}
            </div>
          </div>
          <div className="p-3.5">
            <div className="text-xs text-[var(--text-secondary)]">ارتباطات شناسایی‌شده</div>
            <div className="text-base font-bold mt-0.5 num">{toFa(data?.counts?.edges || 0)}</div>
          </div>
          <div className="p-3.5">
            <div className="text-xs text-[var(--text-secondary)]">رویدادهای افشاشده</div>
            <div className="text-base font-bold mt-0.5 num">{toFa(data?.counts?.events || 0)}</div>
          </div>
          <div className="p-3.5">
            <div className="text-xs text-[var(--text-secondary)]">آخرین تاریخ مبنا</div>
            <div className="text-sm font-bold mt-1 num">
              {fmtGregorianDate(data?.cutoff_date, dateMode)}
            </div>
          </div>
        </div>
      </Surface>

      {/* Graph Canvas + Evidence Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <Surface className="lg:col-span-8 overflow-hidden">
          <SectionHeader
            title={selectedNode ? `ارتباطات مستقیم ${selectedNode.name}` : 'نقشهٔ ارتباط هم‌حرکتی سرمایه‌گذاران'}
            subtitle={
              selectedNode
                ? 'نمایش همسایگی مستقیم گره انتخاب‌شده'
                : 'روی هر گره کلیک کنید تا ارتباطات مستقیم و شواهد آن نمایش داده شود.'
            }
            actions={
              <button
                type="button"
                onClick={() => cyRef.current?.fit()}
                className="inline-flex items-center gap-1 px-2.5 py-1 text-xs rounded border border-[var(--border-hairline)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]"
              >
                <Maximize2 className="w-3.5 h-3.5" aria-hidden="true" />
                <span>تنظیم نما</span>
              </button>
            }
          />

          <div className="p-4">
            {loading && !data ? (
              <LoadingState label="در حال خواندن شبکه سرمایه‌گذاران از Sidecar…" />
            ) : visibleNodes.length === 0 ? (
              <EmptyState title="برای این فیلتر دادهٔ تغییر مالکیت قابل‌مقایسه‌ای پیدا نشد" />
            ) : (
              <div
                ref={graphContainerRef}
                data-testid="investor-network-canvas"
                className="w-full h-[440px] rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)]"
                aria-label="گراف تعاملی شبکه سرمایه‌گذاران"
              />
            )}
            {data?.truncated && (
              <p className="text-xs text-[var(--warn)] mt-2">
                برای کنترل زمان پاسخ، بخشی از رویدادهای کاندید محدود شده‌اند؛ بازه یا سقف گره‌ها را کاهش دهید.
              </p>
            )}
          </div>
        </Surface>

        <Surface className="lg:col-span-4 p-4 space-y-4">
          {selectedNode ? (
            <>
              <div className="space-y-1 pb-3 border-b border-[var(--border-hairline)]">
                <span className="text-[11px] text-[var(--text-muted)]">سرمایه‌گذار انتخاب‌شده</span>
                <h3 className="text-sm font-bold text-[var(--text-primary)]">{selectedNode.name}</h3>
                <code className="text-xs num text-[var(--text-secondary)]">{selectedNode.id}</code>
              </div>

              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="p-2.5 rounded bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                  <div className="text-[var(--text-secondary)]">ارتباط مستقیم</div>
                  <div className="font-bold num mt-0.5">{toFa(directConnections.length)}</div>
                </div>
                <div className="p-2.5 rounded bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                  <div className="text-[var(--text-secondary)]">نمادهای دارای سابقه</div>
                  <div className="font-bold num mt-0.5">{toFa(selectedNode.instrument_count)}</div>
                </div>
                <div className="p-2.5 rounded bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                  <div className="text-[var(--text-secondary)]">افزایش‌های افشاشده</div>
                  <div className="font-bold num text-[var(--up)] mt-0.5">
                    {toFa(selectedNode.increase_events)}
                  </div>
                </div>
                <div className="p-2.5 rounded bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                  <div className="text-[var(--text-secondary)]">کاهش‌های افشاشده</div>
                  <div className="font-bold num text-[var(--down)] mt-0.5">
                    {toFa(selectedNode.decrease_events)}
                  </div>
                </div>
              </div>

              <button
                type="button"
                onClick={() => navigate(`/portfolio/${encodeURIComponent(selectedNode.id)}`)}
                className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90"
              >
                <span>مشاهدهٔ پرتفوی سرمایه‌گذار</span>
                <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
              </button>

              <div className="space-y-2">
                <h4 className="text-xs font-bold text-[var(--text-secondary)]">
                  همسایگان و شواهد ارتباط
                </h4>
                <div className="max-h-72 overflow-y-auto divide-y divide-[var(--border-hairline)] border border-[var(--border-hairline)] rounded-md">
                  {directConnections.length === 0 ? (
                    <div className="p-3 text-xs text-[var(--text-secondary)]">
                      ارتباطی در این بازه ثبت نشده است.
                    </div>
                  ) : (
                    directConnections.slice(0, 30).map(({ edge, other }) => (
                      <button
                        key={other.id}
                        type="button"
                        onClick={() => setSelectedId(other.id)}
                        className="w-full text-right p-2.5 hover:bg-[var(--bg-hover)] space-y-1 transition-colors"
                      >
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-semibold truncate">{other.name}</span>
                          <span className="num font-bold text-[var(--accent)] shrink-0">
                            امتیاز {toFa(edge.score)}
                          </span>
                        </div>
                        <div className="text-[11px] text-[var(--text-secondary)]">
                          {toFa(edge.shared_instruments)} نماد مشترک · {toFa(edge.evidence_count)}{' '}
                          شاهد هم‌جهت · میانگین فاصله {toFa(edge.avg_gap_days)} روز
                        </div>
                        {edge.instrument_examples.length > 0 && (
                          <div className="text-[11px] text-[var(--text-muted)]">
                            نمونه‌ها: {edge.instrument_examples.join('، ')}
                          </div>
                        )}
                      </button>
                    ))
                  )}
                </div>
              </div>
            </>
          ) : (
            <div className="space-y-3 text-xs">
              <h3 className="text-sm font-bold text-[var(--text-primary)]">نمای کلی و انتخاب گره</h3>
              <p className="text-[var(--text-secondary)] leading-relaxed">
                هر گره بیانگر یک شناسهٔ یکتای سهام‌دار در SQLite Sidecar است. با کلیک روی یک گره، یال‌های هم‌جهتی زمانی در بازهٔ حداکثر ۳۰ روز نمایش داده می‌شوند.
              </p>
              <div className="p-3 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] space-y-1">
                <div className="font-bold">دامنهٔ اسکن‌شده</div>
                <div className="text-[var(--text-secondary)]">
                  تا <span className="num">{toFa(data?.candidate_investors_scanned || 0)}</span> شناسهٔ کاندید بررسی شده است.
                </div>
              </div>
            </div>
          )}
        </Surface>
      </div>

      {/* Methodology & Integrity Disclosure */}
      <Surface className="p-4 text-xs space-y-1.5">
        <h3 className="font-bold text-[var(--text-primary)]">روش‌شناسی و محدودیت استنتاج</h3>
        <p className="text-[var(--text-secondary)] leading-relaxed">
          ارتباط زمانی به معنای تغییر هم‌جهت افشای مالکیت دو شناسه در یک نماد با فاصلهٔ حداکثر ۳۰ روز است. این داده‌ها دفتر معاملات لحظه‌ای نیستند؛ بنابراین تغییر افشا اثبات معامله نیست و پیوند گراف به‌معنای هماهنگی یا کنترل مشترک بین سهام‌داران نیست.
        </p>
      </Surface>
    </div>
  );
}
