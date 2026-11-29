# ADR-0003: Origin عمومی واحد، Market Admin مستقل و Watchlist Service مستقل

- **Status:** تأییدشده توسط مالک محصول/معماری (۲۰۲۶-۱۱-۲۹). **پیاده‌سازی شروع نشده است؛ هیچ کد، تنظیم Caddy یا compose تغییر نکرده.**
- **Date:** 2026-11-29
- **Amends:** ردیف «Saved filters and watchlists» در جدول Target ownership فایل `DATA_OWNERSHIP.md`.
- **Fulfils:** بند ۲ از «Required before integration» در ADR-0002 (cookie domain، CORS، CSRF و قرارداد gateway).
- **Principle:** معماری میکروسرویس‌ها برای ساده‌تر شدن اتصال UI یا رفع مشکلات فعلی تضعیف نمی‌شود.

## Context (واقعیت‌های راستی‌آزمایی‌شده در کد)

1. دو edge جدا وجود دارد: `{$MARKET_API_DOMAIN}` (`Caddyfile.market`، فقط API) و `{$SAAS_DOMAIN}` (`Caddyfile.saas`، که از قبل UI و API را روی یک origin سرو می‌کند).
2. کوکی `tloomberg_session` توسط Identity با `HttpOnly; Secure; SameSite=Lax` و **بدون `Domain`** (host-only) ست می‌شود؛ پس به سرویس‌های دامنه‌ی دیگر نمی‌رسد.
3. سرویس‌های Market (`market-data`، `ownership`، `portfolio`، `screener`، `market-api`) هیچ احراز هویتی ندارند. برعکس، Commerce/CRM/Analytics/Notification سشن را از طریق `/internal/introspect` اعتبارسنجی می‌کنند.
4. `watchlist` و `saved_filters` امروز **وضعیت سراسری سایت** هستند (بدون `user_id`) و در SQLite سایدکار کنار پروجکشن‌ها نوشته می‌شوند (`DATA_OWNERSHIP.md`). این با قاعده‌ی ۴ همان سند («وضعیت پایدار در پروجکشن قابل‌حذف نباشد») در تضاد است.
5. مسیرهای ادمین UI جدید (`overview`، `manifests`، `errors`، `identity/*`، `ingestion/*`) فقط در `server.py` هستند و در حالت پروداکشن ۴۰۴ یا ۵۰۱ می‌دهند. نام `/admin/*` هم‌زمان توسط ادمین کسب‌وکار SaaS و Analytics (`/admin/overview`) استفاده می‌شود.

## Decision

### D1 — Origin عمومی واحد
- Market Caddy تنها ورودی عمومی مرورگر است و UI بازار را هم سرو می‌کند. `Caddyfile.saas` برای معماری فعلی و ارتباط داخلی حفظ می‌شود؛ مالکیت یا سرویسی حذف نمی‌شود.
- مسیرهای `/api/v1/*` بر اساس **مالکیت** به سرویس‌های Market یا SaaS هدایت می‌شوند. مسیریابی SaaS از یک snippet مشترک Caddy می‌آید (فقط routing؛ هیچ منطقی به Market منتقل نمی‌شود).
- کوکی همچنان host-only، HttpOnly، Secure و SameSite=Lax می‌ماند. چون origin واحد است، CORS و کوکی cross-site لازم نیست.
- CSRF برای همه‌ی endpointهای تغییردهنده اجباری است.
- مسیرهای `internal/*`، `/openapi.json`، `/docs` و `/redoc` هرگز عمومی نمی‌شوند (همان بلوک `@private` فعلی SaaS).

### D2 — `market-admin-api` مستقل
- ادمین کسب‌وکار (کاربر/نقش، پلن، اشتراک، کیف پول، پرداخت، audit، بکاپ) در SaaS/Commerce می‌ماند.
- عملیات داده‌ی بازار (overview، manifests، errors، ingestion/refresh، تأیید هویت Ownership) به سرویس جدید **`market-admin-api`** می‌رود؛ **خصوصی و جدا** از API عمومی فقط‌خواندنی (نه با تغییر `MARKET_PUBLIC_READ_ONLY`).
- الزامات: احراز هویت با `/internal/introspect`، مجوز `market.admin`، MFA اجباری، CSRF، و بدون دسترسی مستقیم به دیتابیس SaaS.
- namespace مسیرها: **`/api/v1/market-admin/*`** (برای جلوگیری از برخورد با `/admin/*` در SaaS/Analytics). این یک تغییر قرارداد UI است.
- `POST .../ingestion/trigger`: ارسال Job به Refresh Worker. `POST .../identity/resolve`: انجام عملیات از طریق Ownership Service. هیچ‌یک مستقیماً روی سایدکار یا دیتابیس منبع نمی‌نویسند.

### D3 — `watchlist-service` مستقل
- مالک CRUD واحدهای واچ‌لیست، دسترسی فقط به داده‌ی خود کاربر، و اعمال سقف بر اساس اشتراک.
- دیتابیس PostgreSQL مستقل (`user_id` + `instrument_id` + متادیتا). هیچ دسترسی cross-database به Market یا SaaS.
- اعتبار نماد از Market Data API؛ سقف تعداد از Subscription/Commerce؛ نوشتن Idempotent و دارای CSRF.
- هیچ سرویس دیگری مالک داده‌ی واچ‌لیست نمی‌شود.
- این تصمیم ردیف «User Workspace / Account (SaaS Core)» در `DATA_OWNERSHIP.md` را برای واچ‌لیست جایگزین می‌کند.

| موضوع | تصمیم |
|---|---|
| UI | Market Caddy |
| Authentication | Identity Service |
| Authorization | مجوزهای متمرکز + Introspection |
| Business Admin | SaaS / Commerce |
| Market Admin | `market-admin-api` مستقل، `/api/v1/market-admin/*` |
| Watchlist | `watchlist-service` مستقل |
| Market Public API | همچنان فقط‌خواندنی |

## Conformance: تطبیق با معماری موجود

| نیاز | وضعیت | شاهد |
|---|---|---|
| Introspection شامل نقش، مجوز و MFA | ✅ موجود | `_principal` در `identity_service/api.py` شامل `roles`، `permissions`، `mfa_enabled`، `mfa_verified_at` (پنجره‌ی ۱۲ ساعته) |
| مجوز `market.admin` | ✅ در سیستم تعریف شده است | کد/مهاجرت Identity |
| الگوی CSRF | ⚠️ دوبار پیاده‌سازی شده | `_csrf` (Identity)، `_check_cookie_csrf` (Commerce) — پایه‌ی Origin/Referer |
| Origin واحد با UI | ⚠️ فقط SaaS دارد | `Caddyfile.saas` دارای `root * /srv/saas`؛ `Caddyfile.market` فقط reverse proxy |
| دسترسی edge به upstreamهای هر دو stack | ❌ تأیید نشده | دو compose با شبکه‌ی جدا |
| Catch-all مسیر | ❌ تعارض | Market: `/api/v1/*` → `market-api`؛ SaaS: `handle_path /api/v1/*` → `saas-api` با حذف پیشوند |
| Job برای Refresh Worker | ❌ ندارد | worker یک حلقه‌ی polling با قفل singleton است؛ رابط درخواست on-demand پیدا نشد |
| ذخیره‌ی تصمیم تأیید هویت | ❌ ندارد | فقط `admin_identity_queue` فقط‌خواندنی؛ Ownership فقط GET دارد و وضعیت پایدار تصمیم‌ها جایی ثبت نمی‌شود |
| اعتبارنامه‌ی سرویس‌به‌سرویس | ⚠️ تنها یک توکن مشترک | `IDENTITY_SERVICE_TOKEN` در چندین سرویس compose یکسان است (فقط Notification توکن scoped دارد) |
| قرارداد سقف واچ‌لیست با Commerce | ❌ تعریف نشده | وابسته به سؤال Freemium |

## Gaps (پیش‌نیازهای پیاده‌سازی، به ترتیب)
1. **Edge:** snippet مشترک برای headers و `@private`؛ لیست صریح prefixهای باقی‌مانده‌ی `saas-api` (`/account`، `/admin`، `/support`، ...) به‌جای catch-all؛ شبکه‌ی خصوصی مشترک برای edge؛ افزودن static root برای UI. تست routing برای هر مسیر قرارداد.
2. **اعتبارنامه‌ی scoped برای Introspection** پیش از افزودن مصرف‌کننده‌ی جدید (`market-admin-api`، `watchlist-service`).
3. **CSRF مشترک** (یک ماژول واحد) به‌جای کپی سوم.
4. **Ownership stateful:** تصمیم‌های هویت وضعیت پایدار است. باید در دیتابیس مستقل Ownership نگه داشته شود (طبق قاعده‌ی ۴ و ۶ `DATA_OWNERSHIP.md`) و refresh worker آن را از طریق قرارداد صریح مصرف کند.
5. **قرارداد Job** برای refresh on-demand با حفظ قاعده‌ی «refresh worker تنها نویسنده‌ی پروجکشن».
6. **`watchlist-service`:** مهاجرت‌ها، قرارداد API، تست مستقل و Integration.

## Open decisions (هنوز تصمیم گرفته نشده)
- **داده‌ی فعلی واچ‌لیست سراسری:** بدون `user_id` است و نباید به‌عنوان داده‌ی خصوصی هیچ کاربری کپی شود. پیشنهاد: مهاجرت نشود؛ حداکثر به‌عنوان «لیست پیشنهادی» ارائه شود. نیازمند تأیید.
- **`saved_filters`:** همین مسئله‌ی مالکیت را دارد و در این ADR تعیین تکلیف نشده است.
- **قرارداد سقف اشتراک** بین Watchlist و Commerce (در طراحی Freemium).
- **UI:** تغییر مسیرهای ادمین به `/api/v1/market-admin/*` و واچ‌لیست به مسیر سرویس جدید.

## Consequences
- مسیر روشن برای ادمین و واچ‌لیست بدون وابستگی Market به SaaS.
- هزینه‌ی عملیاتی: دو سرویس جدید و تغییر مدل Ownership.
- تا اجرای Gaps، UI جدید باید بدون بخش ادمین و واچ‌لیست منتشر شود یا آن بخش‌ها غیرفعال باشند.

## Acceptance (برای هر سرویس جدید)
دیتابیس و مهاجرت مستقل؛ ثبت مالک/نگهداری/بازسازی‌پذیری هر جدول؛ قرارداد API نسخه‌دار؛ تست مستقل؛ تست Integration با Identity و Market Data؛ تست ایزوله‌سازی کاربران؛ تست CSRF و Idempotency؛ اثبات اینکه هیچ اتصال cross-database ایجاد نشده است.
