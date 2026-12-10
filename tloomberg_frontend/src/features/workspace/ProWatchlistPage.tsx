import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { FolderPlus, Plus, Trash2 } from 'lucide-react';
import { ApiRequestError } from '../../services/api/client';
import { marketApi, workspaceApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import type { StockSearchResult, WorkspaceWatchlist, WorkspaceWatchlistItem } from '../../types/api';
import { toFa } from '../../utils/formatters';
import {
  EmptyState,
  ErrorBanner,
  LoadingState,
  SectionHeader,
  Surface,
} from '../../components/ui/Primitives';
import { ProWorkspaceLocked } from './ProWorkspacePage';

export default function ProWatchlistPage() {
  const {
    proEntitled,
    workspaceUnavailable,
    previewMode,
    enablePreviewMode,
    backendMissing,
    reportBackendMissing,
  } = useApp();

  const [lists, setLists] = useState<WorkspaceWatchlist[]>([]);
  const [selectedId, setSelectedId] = useState<string>('');
  const [items, setItems] = useState<WorkspaceWatchlistItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ msg: string; missing: boolean } | null>(null);

  const [newListName, setNewListName] = useState('');
  const [newListDesc, setNewListDesc] = useState('');
  const [creating, setCreating] = useState(false);

  const [symbolQuery, setSymbolQuery] = useState('');
  const [symbolNote, setSymbolNote] = useState('');
  const [suggestions, setSuggestions] = useState<StockSearchResult[]>([]);

  const loadLists = useCallback(async () => {
    if (!proEntitled) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await workspaceApi.watchlists();
      const loaded = res.watchlists || [];
      setLists(loaded);
      const activeId =
        selectedId && loaded.some((l) => l.id === selectedId)
          ? selectedId
          : loaded[0]?.id || '';
      setSelectedId(activeId);
      if (activeId) {
        const detail = await workspaceApi.watchlistDetail(activeId);
        setItems(detail.items || []);
      } else {
        setItems([]);
      }
      reportBackendMissing(false);
    } catch (err) {
      if (err instanceof ApiRequestError) {
        if (err.isBackendMissing) reportBackendMissing(true);
        setError({ msg: err.message, missing: err.isBackendMissing });
      } else {
        setError({ msg: 'خطا در بارگذاری واچ‌لیست‌ها', missing: false });
      }
    } finally {
      setLoading(false);
    }
  }, [proEntitled, selectedId, reportBackendMissing]);

  useEffect(() => {
    void loadLists();
  }, [loadLists, previewMode]);

  useEffect(() => {
    if (!proEntitled || !selectedId) return;
    let active = true;
    workspaceApi
      .watchlistDetail(selectedId)
      .then((detail) => {
        if (active) setItems(detail.items || []);
      })
      .catch(() => {
        if (active) setItems([]);
      });
    return () => {
      active = false;
    };
  }, [proEntitled, selectedId]);

  useEffect(() => {
    const q = symbolQuery.trim();
    if (!q) {
      setSuggestions([]);
      return;
    }
    const ctrl = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const res = await marketApi.searchStocks(q, 8, ctrl.signal);
        setSuggestions(res.results || []);
      } catch {
        setSuggestions([]);
      }
    }, 200);
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [symbolQuery]);

  const handleCreateList = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newListName.trim()) return;
    setCreating(true);
    try {
      const res = await workspaceApi.createWatchlist(newListName.trim(), newListDesc.trim() || undefined);
      setNewListName('');
      setNewListDesc('');
      setSelectedId(res.watchlist.id);
      await loadLists();
    } catch (err) {
      setError({ msg: err instanceof Error ? err.message : 'ایجاد واچ‌لیست ناموفق بود.', missing: false });
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteList = async (id: string) => {
    try {
      await workspaceApi.deleteWatchlist(id);
      if (selectedId === id) setSelectedId('');
      await loadLists();
    } catch (err) {
      setError({ msg: err instanceof Error ? err.message : 'حذف واچ‌لیست ناموفق بود.', missing: false });
    }
  };

  const handleAddSymbol = async (sym: string) => {
    if (!selectedId || !sym.trim()) return;
    try {
      await workspaceApi.addWatchlistSymbol(selectedId, {
        instrument_key: sym.trim(),
        symbol: sym.trim(),
        note: symbolNote.trim() || undefined,
      });
      setSymbolQuery('');
      setSymbolNote('');
      setSuggestions([]);
      const detail = await workspaceApi.watchlistDetail(selectedId);
      setItems(detail.items || []);
    } catch (err) {
      setError({ msg: err instanceof Error ? err.message : 'افزودن نماد ناموفق بود.', missing: false });
    }
  };

  const handleRemoveSymbol = async (instrumentKey: string) => {
    if (!selectedId) return;
    try {
      await workspaceApi.removeWatchlistSymbol(selectedId, instrumentKey);
      const detail = await workspaceApi.watchlistDetail(selectedId);
      setItems(detail.items || []);
    } catch (err) {
      setError({ msg: err instanceof Error ? err.message : 'حذف نماد ناموفق بود.', missing: false });
    }
  };

  if (!proEntitled) {
    return (
      <ProWorkspaceLocked
        unavailable={workspaceUnavailable}
        onEnablePreview={enablePreviewMode}
        showPreviewCta={backendMissing || !previewMode}
      />
    );
  }

  const activeList = lists.find((l) => l.id === selectedId);

  return (
    <div className="space-y-4">
      {error && (
        <ErrorBanner
          error={error.msg}
          isBackendMissing={error.missing}
          onRetry={() => void loadLists()}
        />
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-4 space-y-4">
          <Surface>
            <SectionHeader title={`واچ‌لیست‌های من (${toFa(lists.length)})`} />
            {loading ? (
              <LoadingState />
            ) : lists.length === 0 ? (
              <EmptyState title="واچ‌لیستی وجود ندارد" />
            ) : (
              <div className="divide-y divide-[var(--border-hairline)]">
                {lists.map((wl) => {
                  const active = wl.id === selectedId;
                  return (
                    <div
                      key={wl.id}
                      className={`px-4 py-3 flex items-center justify-between gap-2 ${
                        active ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--bg-hover)]'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setSelectedId(wl.id)}
                        className="text-right flex-1 min-w-0"
                      >
                        <div className="text-xs font-bold text-[var(--text-primary)] truncate">
                          {wl.name}
                        </div>
                        {wl.description && (
                          <div className="text-[11px] text-[var(--text-secondary)] truncate mt-0.5">
                            {wl.description}
                          </div>
                        )}
                      </button>
                      {!wl.is_default && (
                        <button
                          type="button"
                          onClick={() => void handleDeleteList(wl.id)}
                          aria-label={`حذف واچ‌لیست ${wl.name}`}
                          className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--down)]"
                        >
                          <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </Surface>

          <Surface>
            <SectionHeader title="ساخت واچ‌لیست جدید" />
            <form onSubmit={handleCreateList} className="p-4 space-y-2.5">
              <input
                type="text"
                value={newListName}
                onChange={(e) => setNewListName(e.target.value)}
                placeholder="نام واچ‌لیست (مثلاً بانکی و لیزینگ)"
                className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
              />
              <input
                type="text"
                value={newListDesc}
                onChange={(e) => setNewListDesc(e.target.value)}
                placeholder="توضیح کوتاه (اختیاری)"
                className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
              />
              <button
                type="submit"
                disabled={creating || !newListName.trim()}
                className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-40"
              >
                <FolderPlus className="w-3.5 h-3.5" aria-hidden="true" />
                <span>ایجاد واچ‌لیست</span>
              </button>
            </form>
          </Surface>
        </div>

        <Surface className="lg:col-span-8">
          <SectionHeader
            title={activeList ? activeList.name : 'انتخاب واچ‌لیست'}
            subtitle={activeList?.description || 'افزودن نماد با یادداشت شخصی'}
          />
          {!activeList ? (
            <EmptyState title="یک واچ‌لیست را از فهرست انتخاب کنید" />
          ) : (
            <div className="p-4 space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-start">
                <div className="sm:col-span-5 relative">
                  <input
                    type="text"
                    value={symbolQuery}
                    onChange={(e) => setSymbolQuery(e.target.value)}
                    placeholder="نام یا نماد سهم (مثلاً زاگرس)…"
                    className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                  />
                  {suggestions.length > 0 && (
                    <ul className="absolute z-20 left-0 right-0 mt-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface)] shadow-lg max-h-48 overflow-y-auto divide-y divide-[var(--border-hairline)]">
                      {suggestions.map((s) => (
                        <li key={s.symbol}>
                          <button
                            type="button"
                            onClick={() => void handleAddSymbol(s.symbol)}
                            className="w-full px-3 py-2 text-right flex items-center justify-between gap-2 text-xs hover:bg-[var(--bg-hover)]"
                          >
                            <span className="font-bold text-[var(--text-primary)]">{s.symbol}</span>
                            <span className="text-[var(--text-secondary)] truncate">{s.company_name || ''}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="sm:col-span-5">
                  <input
                    type="text"
                    value={symbolNote}
                    onChange={(e) => setSymbolNote(e.target.value)}
                    placeholder="یادداشت تحلیلی (اختیاری)…"
                    className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                  />
                </div>
                <div className="sm:col-span-2">
                  <button
                    type="button"
                    disabled={!symbolQuery.trim()}
                    onClick={() => void handleAddSymbol(symbolQuery)}
                    className="w-full inline-flex items-center justify-center gap-1 px-3 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-40 whitespace-nowrap"
                  >
                    <Plus className="w-3.5 h-3.5" aria-hidden="true" />
                    <span>افزودن</span>
                  </button>
                </div>
              </div>

              {items.length === 0 ? (
                <EmptyState title="نمادی در این واچ‌لیست ثبت نشده است" />
              ) : (
                <div className="overflow-x-auto border border-[var(--border-hairline)] rounded-md">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border-hairline)] text-[var(--text-secondary)] text-right bg-[var(--bg-elevated)]">
                        <th className="px-3 py-2.5 font-semibold">نماد</th>
                        <th className="px-3 py-2.5 font-semibold">یادداشت</th>
                        <th className="px-3 py-2.5 font-semibold w-16">عملیات</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)]">
                      {items.map((item) => (
                        <tr key={item.id} className="hover:bg-[var(--bg-hover)]">
                          <td className="px-3 py-2.5 font-bold">
                            <Link
                              to={`/stocks/${encodeURIComponent(item.symbol_snapshot)}`}
                              className="text-[var(--accent)] hover:underline"
                            >
                              {item.symbol_snapshot}
                            </Link>
                          </td>
                          <td className="px-3 py-2.5 text-[var(--text-secondary)]">
                            {item.note || '—'}
                          </td>
                          <td className="px-3 py-2.5">
                            <button
                              type="button"
                              onClick={() => void handleRemoveSymbol(item.instrument_key)}
                              aria-label={`حذف ${item.symbol_snapshot}`}
                              className="p-1.5 rounded text-[var(--text-muted)] hover:text-[var(--down)]"
                            >
                              <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </Surface>
      </div>
    </div>
  );
}
