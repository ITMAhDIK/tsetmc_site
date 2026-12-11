import { useEffect, useState } from 'react';
import { CreditCard, LogOut, Settings, ShieldCheck, User, X } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { authApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';

export function AccountDrawer() {
  const {
    accountDrawerOpen,
    setAccountDrawerOpen,
    authUser,
    theme,
    setTheme,
    currency,
    setCurrency,
    dateMode,
    setDateMode,
    logout,
    previewMode,
    disablePreviewMode,
  } = useApp();
  const navigate = useNavigate();
  const [referralCode, setReferralCode] = useState<string | null>(null);

  const user = authUser?.user || (authUser?.public_id ? authUser : null);
  const signedIn = Boolean(user);

  useEffect(() => {
    if (!accountDrawerOpen || !signedIn) return;
    const controller = new AbortController();
    authApi
      .referrals(controller.signal)
      .then((res) => setReferralCode(res.referral_code || null))
      .catch(() => setReferralCode(null));
    return () => controller.abort();
  }, [accountDrawerOpen, signedIn]);

  if (!accountDrawerOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 bg-black/50 flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-label="تنظیمات و حساب کاربری"
      onClick={() => setAccountDrawerOpen(false)}
    >
      <aside
        className="w-full max-w-sm h-full bg-[var(--bg-surface)] border-r border-[var(--border-hairline)] flex flex-col justify-between overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-5 space-y-6">
          <div className="flex items-center justify-between pb-4 border-b border-[var(--border-hairline)]">
            <div className="flex items-center gap-2.5">
              <Settings className="w-4 h-4 text-[var(--accent)]" aria-hidden="true" />
              <h2 className="text-sm font-bold">تنظیمات نمایش و حساب کاربری</h2>
            </div>
            <button
              type="button"
              onClick={() => setAccountDrawerOpen(false)}
              aria-label="بستن پنل تنظیمات"
              className="p-1.5 rounded hover:bg-[var(--bg-hover)] text-[var(--text-secondary)]"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* Display Preferences */}
          <div className="space-y-4">
            <h3 className="text-xs font-bold text-[var(--text-secondary)]">تنظیمات نمایش مالی</h3>

            <div className="space-y-1.5">
              <span className="block text-xs text-[var(--text-secondary)]">پوسته ظاهری</span>
              <div className="grid grid-cols-2 gap-1 p-1 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                <button
                  type="button"
                  onClick={() => setTheme('dark')}
                  className={`py-1.5 text-xs font-medium rounded transition-colors ${
                    theme === 'dark'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  تیره (ترمینال)
                </button>
                <button
                  type="button"
                  onClick={() => setTheme('light')}
                  className={`py-1.5 text-xs font-medium rounded transition-colors ${
                    theme === 'light'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  روشن (کاغذی)
                </button>
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="block text-xs text-[var(--text-secondary)]">واحد نمایش پول</span>
              <div className="grid grid-cols-2 gap-1 p-1 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                <button
                  type="button"
                  onClick={() => setCurrency('IRR')}
                  className={`py-1.5 text-xs font-medium rounded transition-colors ${
                    currency === 'IRR'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  ریال (پایه سیستم)
                </button>
                <button
                  type="button"
                  onClick={() => setCurrency('IRT')}
                  className={`py-1.5 text-xs font-medium rounded transition-colors ${
                    currency === 'IRT'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  تومان (نمایشی)
                </button>
              </div>
            </div>

            <div className="space-y-1.5">
              <span className="block text-xs text-[var(--text-secondary)]">تقویم تاریخ‌ها</span>
              <div className="grid grid-cols-2 gap-1 p-1 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)]">
                <button
                  type="button"
                  onClick={() => setDateMode('jalali')}
                  className={`py-1.5 text-xs font-medium rounded transition-colors ${
                    dateMode === 'jalali'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  هجری شمسی
                </button>
                <button
                  type="button"
                  onClick={() => setDateMode('gregorian')}
                  className={`py-1.5 text-xs font-medium rounded transition-colors ${
                    dateMode === 'gregorian'
                      ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-xs'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  میلادی
                </button>
              </div>
            </div>
          </div>

          {/* Account Info */}
          <div className="pt-4 border-t border-[var(--border-hairline)] space-y-3">
            <h3 className="text-xs font-bold text-[var(--text-secondary)]">وضعیت نشست کاربری</h3>
            {signedIn ? (
              <div className="p-3 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] space-y-1.5 text-xs">
                <div className="flex items-center gap-2 font-bold text-[var(--text-primary)]">
                  <User className="w-4 h-4 text-[var(--accent)]" aria-hidden="true" />
                  <span>{authUser?.user?.username || authUser?.public_id || 'کاربر احرازشده'}</span>
                </div>
                {authUser?.user?.phone_e164 && (
                  <div className="text-[var(--text-secondary)] num">{authUser.user.phone_e164}</div>
                )}
                {referralCode && (
                  <div className="text-[var(--text-secondary)]">
                    کد معرف: <span className="num font-bold text-[var(--text-primary)]">{referralCode}</span>
                  </div>
                )}
              </div>
            ) : (
              <p className="text-xs text-[var(--text-secondary)] leading-relaxed">
                در حال حاضر بدون نشست احرازشده در بخش عمومی سامانه هستید.
              </p>
            )}

            <div className="space-y-2">
              <button
                type="button"
                onClick={() => {
                  setAccountDrawerOpen(false);
                  navigate('/account');
                }}
                className="w-full flex items-center justify-center gap-2 px-3 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90"
              >
                <CreditCard className="w-4 h-4" aria-hidden="true" />
                <span>مدیریت حساب و اشتراک ویژه</span>
              </button>
              {authUser?.role === 'superadmin' && (
                <button
                  type="button"
                  onClick={() => {
                    setAccountDrawerOpen(false);
                    navigate('/admin');
                  }}
                  className="w-full flex items-center justify-center gap-2 px-3 py-2 text-xs font-medium rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]"
                >
                  <ShieldCheck className="w-4 h-4" aria-hidden="true" />
                  <span>پنل مدیریت سامانه</span>
                </button>
              )}
            </div>
          </div>

          {previewMode && (
            <div className="pt-4 border-t border-[var(--border-hairline)] space-y-2">
              <p className="text-xs text-[var(--warn)] leading-relaxed">
                حالت پیش‌نمایش آزمایشی فعال است. داده‌های نمایش‌داده‌شده نمونه هستند.
              </p>
              <button
                type="button"
                onClick={disablePreviewMode}
                className="w-full px-3 py-1.5 text-xs font-medium rounded border border-[var(--border-strong)] bg-[var(--bg-elevated)] hover:bg-[var(--bg-hover)]"
              >
                خروج از پیش‌نمایش و اتصال به API واقعی
              </button>
            </div>
          )}
        </div>

        {signedIn && (
          <div className="p-4 border-t border-[var(--border-hairline)]">
            <button
              type="button"
              onClick={() => void logout()}
              className="w-full flex items-center justify-center gap-2 px-3 py-2 text-xs font-medium rounded-md text-[var(--down)] border border-[var(--down)]/30 hover:bg-[var(--down-soft)]"
            >
              <LogOut className="w-4 h-4" aria-hidden="true" />
              <span>خروج از حساب کاربری</span>
            </button>
          </div>
        )}
      </aside>
    </div>
  );
}
