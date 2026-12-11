import React, { useState } from 'react';
import {
  Activity,
  BarChart3,
  Bookmark,
  Briefcase,
  CreditCard,
  History,
  Menu,
  Moon,
  Network,
  PieChart,
  Search,
  Settings,
  Shield,
  Sun,
  TrendingUp,
  Users,
  X,
} from 'lucide-react';
import { NavLink, useLocation } from 'react-router-dom';
import { useApp } from '../../store/AppContext';
import { AccountDrawer } from './AccountDrawer';
import { CommandSearchModal } from './CommandSearchModal';

interface NavGroup {
  title: string;
  items: Array<{
    to: string;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
  }>;
}

const NAV_GROUPS: NavGroup[] = [
  {
    title: 'بازار و ابزارها',
    items: [
      { to: '/', label: 'نمای کلی بازار', icon: TrendingUp },
      { to: '/stocks', label: 'صفحه نماد', icon: BarChart3 },
      { to: '/indices', label: 'شاخص‌ها', icon: Activity },
    ],
  },
  {
    title: 'هوشمندی سهام‌داران',
    items: [
      { to: '/shareholders', label: 'تحلیل و فیلتر سهام‌داران', icon: Users },
      { to: '/portfolio', label: 'پرتفوی سرمایه‌گذاران', icon: PieChart },
      { to: '/investor-history', label: 'تاریخچه و گرایش سرمایه‌گذار', icon: History },
      { to: '/investor-network', label: 'شبکه سرمایه‌گذاران', icon: Network },
    ],
  },
  {
    title: 'فضای کاری شخصی',
    items: [
      { to: '/watchlist', label: 'دیده‌بان پایه', icon: Bookmark },
      { to: '/my-portfolio', label: 'پورتفوی من (Pro)', icon: Briefcase },
      { to: '/watchlist-pro', label: 'واچ‌لیست حرفه‌ای', icon: Bookmark },
    ],
  },
  {
    title: 'حساب و سامانه',
    items: [
      { to: '/account', label: 'حساب کاربری و اشتراک', icon: CreditCard },
      { to: '/admin', label: 'مدیریت سامانه', icon: Shield },
    ],
  },
];

const ROUTE_TITLES: Array<[string, string]> = [
  ['/stocks', 'تحلیل جامع نماد'],
  ['/shareholders', 'تحلیل و فیلتر پیشرفته سهام‌داران'],
  ['/portfolio', 'بازسازی پرتفوی سرمایه‌گذار'],
  ['/investor-history', 'تاریخچه و گرایش بخشی سرمایه‌گذار'],
  ['/investor-network', 'شبکه ارتباطی سرمایه‌گذاران'],
  ['/watchlist-pro', 'واچ‌لیست‌های حرفه‌ای'],
  ['/my-portfolio', 'پورتفوی من و پرونده سرمایه‌گذاران'],
  ['/watchlist', 'دیده‌بان پایه'],
  ['/indices', 'شاخص‌های صنعتی'],
  ['/account', 'حساب کاربری و اشتراک'],
  ['/admin', 'مدیریت عملیاتی و کیفیت داده'],
  ['/', 'نمای کلی بازار سرمایه'],
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const {
    theme,
    toggleTheme,
    currency,
    dateMode,
    previewMode,
    disablePreviewMode,
    setAccountDrawerOpen,
    setCommandSearchOpen,
  } = useApp();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const location = useLocation();

  const currentTitle =
    ROUTE_TITLES.find(([prefix]) =>
      prefix === '/' ? location.pathname === '/' : location.pathname.startsWith(prefix),
    )?.[1] || 'تلومبرگ';

  const SidebarContent = (
    <div className="flex flex-col h-full">
      <div className="h-14 px-4 flex items-center justify-between border-b border-[var(--border-hairline)] shrink-0">
        <NavLink
          to="/"
          onClick={() => setMobileNavOpen(false)}
          className="flex items-center gap-2.5 whitespace-nowrap"
        >
          <span className="w-7 h-7 rounded-md bg-[var(--accent)] text-white flex items-center justify-center font-bold text-sm">
            ت
          </span>
          <span className="text-base font-bold tracking-tight text-[var(--text-primary)]">
            تلومبرگ
          </span>
        </NavLink>
        <button
          type="button"
          onClick={() => setMobileNavOpen(false)}
          aria-label="بستن منو"
          className="lg:hidden p-1.5 rounded text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
        >
          <X className="w-4 h-4" />
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-5" aria-label="منوی اصلی تلومبرگ">
        {NAV_GROUPS.map((group) => (
          <div key={group.title} className="space-y-1">
            <div className="px-2.5 pb-1 text-[11px] font-bold text-[var(--text-muted)]">
              {group.title}
            </div>
            {group.items.map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === '/'}
                  onClick={() => setMobileNavOpen(false)}
                  className={({ isActive }) =>
                    `flex items-center gap-2.5 px-2.5 py-2 rounded-md text-xs font-medium transition-colors whitespace-nowrap ${
                      isActive
                        ? 'bg-[var(--accent-soft)] text-[var(--accent)] font-bold'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'
                    }`
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" aria-hidden="true" />
                  <span className="truncate">{item.label}</span>
                </NavLink>
              );
            })}
          </div>
        ))}
      </nav>

      <div className="p-3 border-t border-[var(--border-hairline)] text-[11px] text-[var(--text-secondary)] flex items-center justify-between">
        <span>واحد: {currency === 'IRT' ? 'تومان' : 'ریال'}</span>
        <span>تقویم: {dateMode === 'gregorian' ? 'میلادی' : 'شمسی'}</span>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      {/* Desktop Sidebar Rail */}
      <aside className="hidden lg:block w-60 shrink-0 bg-[var(--bg-surface)] border-l border-[var(--border-hairline)] sticky top-0 h-screen">
        {SidebarContent}
      </aside>

      {/* Mobile Drawer Navigation */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/50 lg:hidden flex"
          role="dialog"
          aria-modal="true"
          aria-label="منوی موبایل"
          onClick={() => setMobileNavOpen(false)}
        >
          <aside
            className="w-64 h-full bg-[var(--bg-surface)] border-l border-[var(--border-hairline)]"
            onClick={(e) => e.stopPropagation()}
          >
            {SidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Top 3-Zone Command Bar */}
        <header className="h-14 sticky top-0 z-30 bg-[var(--bg-surface)]/95 backdrop-blur-xs border-b border-[var(--border-hairline)] px-4 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="باز کردن منوی ناوبری"
              className="lg:hidden p-2 rounded-md border border-[var(--border-hairline)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <Menu className="w-4 h-4" />
            </button>
            <h1 className="text-sm font-bold text-[var(--text-primary)] truncate">
              {currentTitle}
            </h1>
          </div>

          <button
            type="button"
            onClick={() => setCommandSearchOpen(true)}
            className="hidden sm:flex items-center justify-between gap-4 w-72 px-3 py-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-xs text-[var(--text-secondary)] hover:border-[var(--border-strong)] transition-colors whitespace-nowrap"
          >
            <span className="inline-flex items-center gap-2 truncate">
              <Search className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
              <span>جستجوی سریع نماد یا سرمایه‌گذار…</span>
            </span>
            <kbd className="text-[10px] font-mono text-[var(--text-muted)] num">Ctrl+K</kbd>
          </button>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setCommandSearchOpen(true)}
              aria-label="جستجوی سریع"
              className="sm:hidden p-2 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]"
            >
              <Search className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'تغییر به پوسته روشن' : 'تغییر به پوسته تیره'}
              className="p-2 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
            >
              {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
            </button>
            <button
              type="button"
              onClick={() => setAccountDrawerOpen(true)}
              className="inline-flex items-center gap-2 px-3 py-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-hover)] whitespace-nowrap"
            >
              <Settings className="w-3.5 h-3.5 text-[var(--accent)]" aria-hidden="true" />
              <span>حساب و تنظیمات</span>
            </button>
          </div>
        </header>

        {previewMode && (
          <div className="bg-[var(--warn-soft)] border-b border-[var(--warn)]/30 px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-medium text-[var(--text-primary)]">
              حالت پیش‌نمایش آزمایشی فعال است — داده‌های نمایش‌داده‌شده نمونهٔ ساختاریافته جهت بررسی رابط کاربری هستند و داده‌های واقعی بازار نیستند.
            </span>
            <button
              type="button"
              onClick={disablePreviewMode}
              className="px-2.5 py-1 rounded border border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)] whitespace-nowrap"
            >
              بازگشت به API واقعی
            </button>
          </div>
        )}

        <main id="main-content" className="flex-1 p-4 lg:p-6 max-w-[1440px] w-full mx-auto">
          {children}
        </main>
      </div>

      <AccountDrawer />
      <CommandSearchModal />
    </div>
  );
}
