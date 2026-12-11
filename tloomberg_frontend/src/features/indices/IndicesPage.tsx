import { Activity, ArrowLeft } from 'lucide-react';
import { Link } from 'react-router-dom';
import { SectionHeader, Surface } from '../../components/ui/Primitives';

const PLANNED_INDICES = [
  {
    title: 'شاخص‌های وزن‌دار ارزش بازار صنایع',
    detail: 'ساخته‌شده بر اساس ارزش بازار واقعی نمادهای عضو هر گروه رسمی صنعت بورس و فرابورس بدون داده‌سازی نمایشی.',
  },
  {
    title: 'شاخص هم‌وزن صنایع و گروه‌های سهام‌داری',
    detail: 'سنجش عملکرد برابر شرکت‌های یک صنعت برای تفکیک اثر نمادهای بزرگ‌مقیاس از کلیت گروه.',
  },
  {
    title: 'شاخص خالص ورود سهام‌داران نهادی',
    detail: 'تلفیق تغییر مالکیت سهام‌داران عمده احرازشده با ارزش ریالی روزانه در سطح کل بازار و صنایع کلیدی.',
  },
];

export default function IndicesPage() {
  return (
    <div className="space-y-4">
      <Surface>
        <SectionHeader
          title="شاخص‌های بازار و صنایع"
          subtitle="چارچوب آماده اتصال به سرویس شاخص‌های اختصاصی تلومبرگ"
        />
        <div className="p-6 space-y-5">
          <div className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-elevated)] p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-start gap-3">
              <Activity className="w-5 h-5 text-[var(--accent)] shrink-0 mt-0.5" aria-hidden="true" />
              <div className="space-y-1.5">
                <h2 className="text-sm font-bold text-[var(--text-primary)]">
                  ماژول شاخص‌های زنده هنوز به منبع محاسباتی متصل نشده است
                </h2>
                <p className="text-xs text-[var(--text-secondary)] max-w-2xl leading-relaxed">
                  بر اساس اصل شفافیت داده در تلومبرگ، تا زمان اتصال رسمی سری زمانی شاخص‌ها در بک‌اند، هیچ عدد یا نمودار ساختگی نمایش داده نمی‌شود. برای تحلیل فعلی صنایع و تمرکز سهام‌داران می‌توانید از ابزارهای فعال بازار و پرتفوی استفاده کنید.
                </p>
              </div>
            </div>
            <Link
              to="/"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-bold rounded-md bg-[var(--accent)] text-white hover:opacity-90 whitespace-nowrap shrink-0"
            >
              <span>بازگشت به نمای کلی بازار</span>
              <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" />
            </Link>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {PLANNED_INDICES.map((item) => (
              <div
                key={item.title}
                className="p-4 rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] space-y-1.5"
              >
                <div className="text-xs font-bold text-[var(--text-primary)]">{item.title}</div>
                <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{item.detail}</p>
              </div>
            ))}
          </div>
        </div>
      </Surface>
    </div>
  );
}
