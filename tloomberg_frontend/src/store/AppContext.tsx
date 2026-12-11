import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  clearApiCache,
  isPreviewMode,
  setPreviewMode,
  subscribePreviewMode,
} from '../services/api/client';
import { authApi, workspaceApi } from '../services/api/endpoints';
import type { AuthSession, CurrencyMode, DateMode, ThemeMode } from '../types/api';

interface AppContextValue {
  theme: ThemeMode;
  setTheme: (t: ThemeMode) => void;
  toggleTheme: () => void;
  currency: CurrencyMode;
  setCurrency: (c: CurrencyMode) => void;
  dateMode: DateMode;
  setDateMode: (d: DateMode) => void;
  authUser: AuthSession | null;
  proEntitled: boolean;
  workspaceUnavailable: boolean;
  chartAllowed: boolean;
  previewMode: boolean;
  enablePreviewMode: () => void;
  disablePreviewMode: () => void;
  backendMissing: boolean;
  reportBackendMissing: (missing: boolean) => void;
  accountDrawerOpen: boolean;
  setAccountDrawerOpen: (open: boolean) => void;
  commandSearchOpen: boolean;
  setCommandSearchOpen: (open: boolean) => void;
  refreshSession: () => Promise<void>;
  logout: () => Promise<void>;
}

const AppContext = createContext<AppContextValue | null>(null);

function readInitialTheme(): ThemeMode {
  try {
    const saved = window.localStorage.getItem('tloomberg-theme');
    if (saved === 'light' || saved === 'dark') return saved;
  } catch {
    // ignore storage access issues
  }
  return 'dark';
}

function readInitialPref<T extends string>(key: string, allowed: T[], fallback: T): T {
  try {
    const saved = window.localStorage.getItem(key) as T | null;
    if (saved && allowed.includes(saved)) return saved;
  } catch {
    // ignore
  }
  return fallback;
}

function hasPreviewQueryParam(): boolean {
  if (typeof window === 'undefined') return false;
  const params = new URLSearchParams(window.location.search);
  return params.get('preview') === '1' || params.get('demo') === '1';
}

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme);
  const [currency, setCurrency] = useState<CurrencyMode>(() =>
    readInitialPref('tloomberg-currency', ['IRR', 'IRT'], 'IRR'),
  );
  const [dateMode, setDateMode] = useState<DateMode>(() =>
    readInitialPref('tloomberg-calendar', ['jalali', 'gregorian'], 'jalali'),
  );

  const [authUser, setAuthUser] = useState<AuthSession | null>(null);
  const [previewMode, setPreviewState] = useState<boolean>(() => {
    if (hasPreviewQueryParam()) {
      setPreviewMode(true);
    }
    return isPreviewMode();
  });
  const [proEntitled, setProEntitled] = useState<boolean>(() => isPreviewMode());
  const [workspaceUnavailable, setWorkspaceUnavailable] = useState(false);
  const [backendMissing, setBackendMissing] = useState(false);
  const [accountDrawerOpen, setAccountDrawerOpen] = useState(false);
  const [commandSearchOpen, setCommandSearchOpen] = useState(false);

  // Subscribe to preview mode changes and check URL query param on mount
  useEffect(() => {
    const unsub = subscribePreviewMode((active) => {
      setPreviewState(active);
    });
    if (hasPreviewQueryParam() && !isPreviewMode()) {
      setPreviewMode(true);
    } else {
      setPreviewState(isPreviewMode());
    }
    return unsub;
  }, []);

  // Theme DOM & localStorage sync
  useEffect(() => {
    try {
      window.localStorage.setItem('tloomberg-theme', theme);
      window.localStorage.setItem('tloomberg-currency', currency);
      window.localStorage.setItem('tloomberg-calendar', dateMode);
    } catch {
      // ignore
    }
    const root = document.documentElement;
    root.classList.toggle('dark', theme === 'dark');
    root.dataset.theme = theme;
    root.style.colorScheme = theme;
    const themeMeta = document.querySelector('meta[name="theme-color"]');
    if (themeMeta) {
      themeMeta.setAttribute('content', theme === 'light' ? '#F4F6F9' : '#090D16');
    }
  }, [theme, currency, dateMode]);

  const refreshSession = useCallback(async () => {
    if (isPreviewMode()) {
      setProEntitled(true);
      setWorkspaceUnavailable(false);
      return;
    }
    try {
      const me = await authApi.me();
      setAuthUser(me);
    } catch {
      setAuthUser(null);
    }

    try {
      await workspaceApi.summary();
      setProEntitled(true);
      setWorkspaceUnavailable(false);
    } catch (err) {
      setProEntitled(false);
      const status = typeof err === 'object' && err !== null && 'status' in err
        ? (err as { status: number }).status
        : 503;
      setWorkspaceUnavailable(status !== 403 && status !== 401);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession, previewMode]);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      // ignore if endpoint unavailable
    }
    setAuthUser(null);
    setProEntitled(false);
    setAccountDrawerOpen(false);
  }, []);

  const enablePreviewMode = useCallback(() => {
    setPreviewMode(true);
    setBackendMissing(false);
    setProEntitled(true);
    setWorkspaceUnavailable(false);
  }, []);

  const disablePreviewMode = useCallback(() => {
    setPreviewMode(false);
    clearApiCache();
    void refreshSession();
  }, [refreshSession]);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'));
  }, []);

  // Global Cmd/Ctrl+K shortcut for Quick Command Search
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCommandSearchOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const bootstrapEntitlements =
    typeof window !== 'undefined'
      ? (window as unknown as { TLOOMBERG_BOOTSTRAP?: { entitlements?: string[] } })
          .TLOOMBERG_BOOTSTRAP?.entitlements
      : undefined;

  const chartAllowed =
    previewMode ||
    (typeof window !== 'undefined' && window.location.port === '8000') ||
    Boolean(authUser?.entitlements?.includes('shareholders.graphs')) ||
    Boolean(bootstrapEntitlements?.includes('shareholders.graphs'));

  return (
    <AppContext.Provider
      value={{
        theme,
        setTheme,
        toggleTheme,
        currency,
        setCurrency,
        dateMode,
        setDateMode,
        authUser,
        proEntitled,
        workspaceUnavailable,
        chartAllowed,
        previewMode,
        enablePreviewMode,
        disablePreviewMode,
        backendMissing,
        reportBackendMissing: setBackendMissing,
        accountDrawerOpen,
        setAccountDrawerOpen,
        commandSearchOpen,
        setCommandSearchOpen,
        refreshSession,
        logout,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
}
