import React, { Component, Suspense, lazy } from 'react';
import { BrowserRouter, Link, Navigate, Route, Routes } from 'react-router-dom';
import { AppShell } from './components/layout/AppShell';
import { LoadingState, Surface } from './components/ui/Primitives';
import { AppProvider } from './store/AppContext';

const MarketOverviewPage = lazy(() =>
  import('./features/market/MarketOverviewPage').then((m) => ({ default: m.MarketOverviewPage })),
);
const StockDetailPage = lazy(() =>
  import('./features/stocks/StockDetailPage').then((m) => ({ default: m.StockDetailPage })),
);
const ShareholderIntelligencePage = lazy(() =>
  import('./features/shareholders/ShareholderIntelligencePage').then((m) => ({
    default: m.ShareholderIntelligencePage,
  })),
);
const PortfolioReconstructionPage = lazy(() =>
  import('./features/portfolio/PortfolioReconstructionPage').then((m) => ({
    default: m.PortfolioReconstructionPage,
  })),
);
const InvestorHistoryPage = lazy(() =>
  import('./features/portfolio/InvestorHistoryPage').then((m) => ({
    default: m.InvestorHistoryPage,
  })),
);
const InvestorNetworkPage = lazy(() =>
  import('./features/network/InvestorNetworkPage').then((m) => ({
    default: m.InvestorNetworkPage,
  })),
);
const ProWorkspacePage = lazy(() => import('./features/workspace/ProWorkspacePage'));
const ProWatchlistPage = lazy(() => import('./features/workspace/ProWatchlistPage'));
const IndicesPage = lazy(() => import('./features/indices/IndicesPage'));
const AccountPage = lazy(() => import('./features/account/AccountPage'));
const AdminPage = lazy(() => import('./features/admin/AdminPage'));

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

class AppErrorBoundary extends Component<{ children: React.ReactNode }, ErrorBoundaryState> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: '' };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, message: error.message || 'خطای غیرمنتظره در رابط کاربری' };
  }

  render() {
    if (this.state.hasError) {
      return (
        <Surface className="p-6 max-w-xl mx-auto my-8 space-y-3">
          <h2 className="text-sm font-bold text-[var(--down)]">خطا در نمایش صفحه</h2>
          <p className="text-xs text-[var(--text-secondary)]">{this.state.message}</p>
          <button
            type="button"
            onClick={() => this.setState({ hasError: false, message: '' })}
            className="px-3 py-1.5 text-xs font-bold rounded bg-[var(--accent)] text-white"
          >
            بارگذاری مجدد بخش
          </button>
        </Surface>
      );
    }
    return this.props.children;
  }
}

function NotFoundPage() {
  return (
    <Surface className="p-8 text-center space-y-3 max-w-lg mx-auto">
      <h2 className="text-base font-bold text-[var(--text-primary)]">صفحه موردنظر یافت نشد</h2>
      <p className="text-xs text-[var(--text-secondary)]">
        نشانی واردشده در سامانه تلومبرگ وجود ندارد.
      </p>
      <Link
        to="/"
        className="inline-block px-4 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90"
      >
        بازگشت به نمای کلی بازار
      </Link>
    </Surface>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppProvider>
        <AppShell>
          <AppErrorBoundary>
            <Suspense fallback={<LoadingState label="در حال آماده‌سازی ماژول…" />}>
              <Routes>
                <Route path="/" element={<MarketOverviewPage />} />
                <Route path="/stocks" element={<StockDetailPage />} />
                <Route path="/stocks/:symbol" element={<StockDetailPage />} />
                <Route path="/shareholders" element={<ShareholderIntelligencePage />} />
                <Route path="/portfolio" element={<PortfolioReconstructionPage />} />
                <Route path="/portfolio/:investorId" element={<PortfolioReconstructionPage />} />
                <Route path="/investor-history" element={<InvestorHistoryPage />} />
                <Route path="/investor-network" element={<InvestorNetworkPage />} />
                {/* The legacy Sidecar watchlist is blocked by the public read-only Market gateway. */}
                <Route path="/watchlist" element={<Navigate to="/watchlist-pro" replace />} />
                <Route path="/my-portfolio" element={<ProWorkspacePage />} />
                <Route path="/watchlist-pro" element={<ProWatchlistPage />} />
                <Route path="/indices" element={<IndicesPage />} />
                <Route path="/account" element={<AccountPage />} />
                <Route path="/admin" element={<AdminPage />} />
                <Route path="*" element={<NotFoundPage />} />
              </Routes>
            </Suspense>
          </AppErrorBoundary>
        </AppShell>
      </AppProvider>
    </BrowserRouter>
  );
}
