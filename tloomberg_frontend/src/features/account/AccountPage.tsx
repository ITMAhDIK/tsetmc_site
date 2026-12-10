import { useEffect, useState } from 'react';
import { Check, CreditCard, Gift, ShieldAlert, UserCheck } from 'lucide-react';
import { authApi } from '../../services/api/endpoints';
import { useApp } from '../../store/AppContext';
import { fmtNum, normalizeIranianPhone, toFa } from '../../utils/formatters';
import { SectionHeader, Surface } from '../../components/ui/Primitives';

interface Plan {
  id: 'monthly_pro' | 'quarterly_pro';
  title: string;
  durationDays: number;
  priceToman: number;
  features: string[];
}

const PLANS: Plan[] = [
  {
    id: 'monthly_pro',
    title: 'اشتراک حرفه‌ای ماهانه',
    durationDays: 30,
    priceToman: 899_000,
    features: [
      'دسترسی کامل به نمودارهای قیمت، تعدیل و مالکیت سهام‌داران',
      'پورتفوی من (Pro)، پرونده سرمایه‌گذاران و قواعد هشدار',
      'واچ‌لیست‌های حرفه‌ای نامحدود با یادداشت تحلیلی',
    ],
  },
  {
    id: 'quarterly_pro',
    title: 'اشتراک حرفه‌ای سه‌ماهه',
    durationDays: 90,
    priceToman: 2_499_000,
    features: [
      'تمامی امکانات نسخه حرفه‌ای به مدت ۹۰ روز',
      'تخفیف نسبت به تمدید ماهانه',
      'پایش مستمر تاریخچه مالکیت و شبکه سرمایه‌گذاران',
    ],
  },
];

export default function AccountPage() {
  const { authUser, proEntitled, chartAllowed, logout, previewMode } = useApp();
  const [selectedPlan, setSelectedPlan] = useState<'monthly_pro' | 'quarterly_pro'>('monthly_pro');
  const [gateway, setGateway] = useState<'snapppay' | 'digipay'>('snapppay');
  const [phoneInput, setPhoneInput] = useState('');
  const [referralCode, setReferralCode] = useState<string | null>(null);

  useEffect(() => {
    if (!authUser || previewMode) return;
    let active = true;
    authApi
      .referrals()
      .then((res) => {
        if (active && res.referral_code) setReferralCode(res.referral_code);
      })
      .catch(() => {
        // referral endpoint may be unavailable when auth service isn't mounted
      });
    return () => {
      active = false;
    };
  }, [authUser, previewMode]);

  const normalizedPhone = normalizeIranianPhone(phoneInput);
  const phoneInvalid = phoneInput.trim().length > 0 && !normalizedPhone;
  const activePlan = PLANS.find((p) => p.id === selectedPlan) || PLANS[0];

  return (
    <div className="space-y-4">
      <Surface>
        <SectionHeader
          title="وضعیت نشست و دسترسی کاربر"
          subtitle="بررسی شده بر اساس نشست سمت سرور (تغییر کلاینتی نقش‌ها پذیرفته نمی‌شود)"
        />
        <div className="p-4 grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <div className="p-3.5 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] space-y-1">
            <div className="text-[var(--text-secondary)]">وضعیت احراز هویت</div>
            <div className="font-bold text-[var(--text-primary)] flex items-center gap-1.5">
              <UserCheck className="w-4 h-4 text-[var(--accent)]" aria-hidden="true" />
              <span>
                {authUser?.user?.username || authUser?.user?.phone_e164
                  ? toFa(authUser.user.username || authUser.user.phone_e164)
                  : previewMode
                    ? 'حالت پیش‌نمایش آزمایشی'
                    : 'مهمان (بدون نشست فعال)'}
              </span>
            </div>
          </div>

          <div className="p-3.5 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] space-y-1">
            <div className="text-[var(--text-secondary)]">دسترسی پورتفوی من (Pro)</div>
            <div className={`font-bold ${proEntitled ? 'text-[var(--up)]' : 'text-[var(--text-primary)]'}`}>
              {proEntitled ? 'فعال' : 'غیرفعال (نیازمند اشتراک)'}
            </div>
          </div>

          <div className="p-3.5 rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] space-y-1">
            <div className="text-[var(--text-secondary)]">نمودارهای پیشرفته سهام‌داری</div>
            <div className={`font-bold ${chartAllowed ? 'text-[var(--up)]' : 'text-[var(--text-primary)]'}`}>
              {chartAllowed ? 'مجاز' : 'محدودشده'}
            </div>
          </div>
        </div>

        <div className="px-4 pb-4 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="text-[var(--text-secondary)]">
            احراز هویت اصلی از طریق سامانه نشست `/saas/` و کد یک‌بارمصرف موبایل انجام می‌شود.
          </span>
          <div className="flex items-center gap-2">
            <a
              href="/saas/"
              className="px-3 py-1.5 rounded-md border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)] whitespace-nowrap"
            >
              ورود / ثبت‌نام در پرتال حساب
            </a>
            {authUser && (
              <button
                type="button"
                onClick={() => void logout()}
                className="px-3 py-1.5 rounded-md border border-[var(--down)]/40 text-[var(--down)] hover:bg-[var(--down-soft)] whitespace-nowrap"
              >
                خروج از نشست
              </button>
            )}
          </div>
        </div>
      </Surface>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 grid grid-cols-1 sm:grid-cols-2 gap-4">
          {PLANS.map((plan) => {
            const active = selectedPlan === plan.id;
            return (
              <Surface
                key={plan.id}
                className={`p-5 flex flex-col justify-between transition-colors ${
                  active ? 'border-[var(--accent)]' : ''
                }`}
              >
                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-[var(--text-primary)]">{plan.title}</h3>
                    <span className="text-xs text-[var(--text-muted)] num">
                      {toFa(plan.durationDays)} روزه
                    </span>
                  </div>
                  <div className="text-xl font-bold text-[var(--text-primary)] num">
                    {fmtNum(plan.priceToman)} <span className="text-xs font-normal">تومان</span>
                  </div>
                  <ul className="space-y-2 pt-2 border-t border-[var(--border-hairline)]">
                    {plan.features.map((f) => (
                      <li key={f} className="flex items-start gap-2 text-xs text-[var(--text-secondary)]">
                        <Check className="w-3.5 h-3.5 text-[var(--up)] shrink-0 mt-0.5" aria-hidden="true" />
                        <span>{f}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedPlan(plan.id)}
                  className={`mt-5 w-full py-2 text-xs font-bold rounded-md transition-colors ${
                    active
                      ? 'bg-[var(--accent)] text-white'
                      : 'border border-[var(--border-strong)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'
                  }`}
                >
                  {active ? 'طرح انتخاب‌شده' : 'انتخاب این طرح'}
                </button>
              </Surface>
            );
          })}
        </div>

        <Surface className="lg:col-span-5">
          <SectionHeader
            title="درگاه پرداخت و فعال‌سازی"
            subtitle={activePlan.title}
          />
          <div className="p-4 space-y-4 text-xs">
            <div>
              <label className="block font-medium text-[var(--text-secondary)] mb-1">
                شماره موبایل ایران (جهت ثبت مالکیت اشتراک)
              </label>
              <input
                type="tel"
                dir="ltr"
                value={phoneInput}
                onChange={(e) => setPhoneInput(e.target.value)}
                placeholder="09123456789"
                className="w-full px-3 py-2 text-xs rounded-md border border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-primary)] num text-left"
              />
              {phoneInvalid && (
                <p className="text-[11px] text-[var(--down)] mt-1">
                  شماره موبایل معتبر ایران وارد کنید (مانند 09123456789 یا +989123456789).
                </p>
              )}
              {normalizedPhone && (
                <p className="text-[11px] text-[var(--up)] mt-1 num" dir="ltr">
                  {normalizedPhone}
                </p>
              )}
            </div>

            <div>
              <span className="block font-medium text-[var(--text-secondary)] mb-1.5">
                درگاه پرداخت قسطی / آنلاین
              </span>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setGateway('snapppay')}
                  className={`py-2 px-3 rounded-md border text-xs font-medium ${
                    gateway === 'snapppay'
                      ? 'border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)] font-bold'
                      : 'border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]'
                  }`}
                >
                  اسنپ‌پی (SnappPay)
                </button>
                <button
                  type="button"
                  onClick={() => setGateway('digipay')}
                  className={`py-2 px-3 rounded-md border text-xs font-medium ${
                    gateway === 'digipay'
                      ? 'border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)] font-bold'
                      : 'border-[var(--border-hairline)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]'
                  }`}
                >
                  دیجی‌پی (DigiPay)
                </button>
              </div>
            </div>

            <div className="rounded-md border border-[var(--warn)]/40 bg-[var(--warn-soft)] p-3 flex items-start gap-2.5 leading-relaxed">
              <ShieldAlert className="w-4 h-4 text-[var(--warn)] shrink-0 mt-0.5" aria-hidden="true" />
              <span>
                اتصال درگاه تجاری {gateway === 'snapppay' ? 'اسنپ‌پی' : 'دیجی‌پی'} نیازمند کلیدهای پذیرنده در سرور تسویه است و پرداخت صوری در فرانت‌اند شبیه‌سازی نمی‌شود.
              </span>
            </div>

            <button
              type="button"
              disabled
              aria-disabled="true"
              title="تراکنش تنها پس از پیکربندی کلید درگاه سمت سرور فعال می‌شود"
              className="w-full inline-flex items-center justify-center gap-1.5 py-2.5 text-xs font-bold rounded-md bg-[var(--bg-elevated)] border border-[var(--border-hairline)] text-[var(--text-muted)] cursor-not-allowed"
            >
              <CreditCard className="w-4 h-4" aria-hidden="true" />
              <span>پرداخت {fmtNum(activePlan.priceToman)} تومان (در انتظار اتصال درگاه)</span>
            </button>

            {referralCode && (
              <div className="pt-2 border-t border-[var(--border-hairline)] flex items-center justify-between text-xs">
                <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                  <Gift className="w-3.5 h-3.5 text-[var(--accent)]" aria-hidden="true" />
                  <span>کد دعوت شما:</span>
                </span>
                <span className="font-bold num text-[var(--text-primary)]">{referralCode}</span>
              </div>
            )}
          </div>
        </Surface>
      </div>
    </div>
  );
}
