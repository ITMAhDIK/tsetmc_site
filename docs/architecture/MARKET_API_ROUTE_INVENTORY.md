# فهرست مسیرهای Market API و تطبیق با مالک (مرحله ۸.۱ و ۸.۲)

وضعیت: گزارش تحلیلی. **هیچ کد، Caddy یا compose تغییر نکرده است.** شاخه: `fix/backend-stabilization`.
روش: خواندن `site_api/dispatch.py`، `server.py`، چهار کلاینت `site_api/*_client.py`، `Caddyfile.market`، `docker-compose.market.production.yml`، Dockerfileها و `api-contract.json`؛ همه‌ی ارقام با اسکریپت AST/regex از روی کد به‌دست آمده‌اند.

## ۱. ادعاهای سند مرحله ۸ که راستی‌آزمایی شدند

| ادعا | نتیجه |
|---|---|
| `dispatch.py` درخواست‌ها را به کلاینت‌های میکروسرویس هدایت می‌کند | ✅ برای ۴ حوزه: Market Data، Ownership، Portfolio، Screener |
| اگر URL سرویس تنظیم نباشد → مسیر قدیمی؛ تنظیم‌شده ولی خراب → ۵۰۳ بدون fallback | ✅ هر چهار کلاینت `None` برمی‌گردانند (بدون URL) و در خطا `ApiError(503)` می‌دهند |
| Watchlist و Admin هنوز قدیمی‌اند | ✅ |
| `server.py` حدود ۲۹۵۷ خط است | ✅ |

## ۲. یافته‌هایی که سند مرحله ۸ را دقیق‌تر می‌کنند

1. **جهت وابستگی برعکس است.** `ownership_service/runtime.py`، `portfolio_service/runtime.py` و `screener_service/runtime.py` مستقیماً `SiteApi` را از `server.py` import می‌کنند (`class ReadOnlyOwnershipApi(SiteApi)` و `ReadOnlyPortfolioApi(SiteApi)`)، و `site_api/refresh_worker.py` هم همین‌طور. ایمیج‌های `Dockerfile.ownership`، `.portfolio` و `.screener` کل `server.py` و `site_api/` را کپی می‌کنند. **فقط Market Data واقعاً مستقل است** (`Dockerfile.market-data` آن‌ها را کپی نمی‌کند). پس `server.py` یک لایه‌ی سازگاری نیست؛ کتابخانه‌ی منطقی است که سه سرویس «مستقل» رویش سوار شده‌اند. حذف یا کوچک‌کردن آن بدون انتقال منطق، این سرویس‌ها را می‌شکند.
2. **منطق اصلی کجاست.** متدهای `SiteApi` عمدتاً دو‌خطی و delegate به ماژول‌های `site_api/` هستند. اما منطق inline بزرگ هنوز داخل `server.py` است:

   | بخش | حجم (LOC) | مالک منطقی |
   |---|---|---|
   | `refresh_summaries` (ساخت پروجکشن سایدکار) | 899 | Refresh Worker (طبق `DATA_OWNERSHIP.md`) |
   | `build_portfolio_history_summary` | 174 | Portfolio |
   | `_majority_twin_map` + `_majority_twins` | 138 + 49 | Portfolio |
   | `_duplicate_ondate_source_ids`، `_mirrored_source_snapshot_dates` | 87 + 70 | Refresh Worker |
   | `Handler` (HTTP) + `main` | 180 + 83 | لایه‌ی سازگاری |
   | ابزار تقویم جلالی، `open_live_db`، `open_sidecar_db` | حدود ۱۳۰ + ۵۰ | کرنل مشترک |
   | Watchlist، saved filters، admin، corporate-actions، data-quality | 69، 25، 83، 36، 28 | طبق جدول زیر |

3. **در پروداکشن، کلاینت‌های proxy غیرفعال‌اند.** متغیرهای `*_SERVICE_URL` در `docker-compose.market.production.yml` برای `market-api` تنظیم نشده‌اند و Caddy چهار حوزه را مستقیم به سرویس‌ها می‌فرستد. پس کلاینت‌ها فقط وقتی کار می‌کنند که کسی مستقیم به `market-api` برسد.
4. **fallback کامل نیست.** `/market/instruments` و `/market/instruments/{symbol}` فقط در میکروسرویس Market Data وجود دارند؛ اگر `MARKET_DATA_SERVICE_URL` تنظیم نباشد، `market-api` ۴۰۴ می‌دهد.
5. **فهرست «فقط قدیمی» کامل‌تر است** از سند شما: علاوه بر Watchlist و Admin، این‌ها هم فقط در بک‌اند قدیمی‌اند: `market/overview`، `market/watch`، `stocks/{symbol}` (ترکیبی)، `corporate-actions`، `data-quality` و **`saved-filters`**.
6. **پوشش تست.** تست قرارداد (`test_api_contract.py`) با `RecordingApi` بدون دیتابیس فقط **مسیریابی** را می‌سنجد، نه خروجی. چهار مسیر `corporate-actions`، `data-quality`، `admin/errors` و `admin/identity/queue` هیچ تستی روی محتوای پاسخ ندارند (نه HTTP و نه فراخوانی مستقیم متد). اینجا parity هنوز قابل اثبات نیست.
7. **Parity کنونی تا حدی توتولوژیک است.** چون سرویس‌ها همان کد `SiteApi` را اجرا می‌کنند، مقایسه‌ی «سرویس در برابر server.py» تقریباً همان کد را با خودش می‌سنجد. خطر واقعی خودِ انتقال کد است؛ پس تست‌های Characterization روی خروجی فعلی (مرحله ۸.۳) مهم‌ترین تور ایمنی هستند، نه مقایسه‌ی دو مسیر.

## ۳. فهرست کامل مسیرها (۲۹ مسیر در dispatcher؛ ۲۷ مسیر در `api-contract.json`)

| # | متد | مسیر | پیاده‌سازی | مالک هدف | upstream در Caddy | کلاینت proxy | fallback قدیمی | در قرارداد | پوشش تست |
|---|---|---|---|---|---|---|---|---|---|
| 1 | GET | `/api/v1/market/overview` | site_api/market_service.py | Market Data (proposed) | market-api | - | only | yes | 17 ارجاع / 17 فایل |
| 2 | GET | `/api/v1/market/watch` | site_api/market_service.py | Market Data (proposed) | market-api | - | only | yes | 5 ارجاع / 5 فایل |
| 3 | GET | `/api/v1/market/instruments` | market_data_service | Market Data | market-data-api | market_data_client | NO (404 if URL unset) | NO | 8 ارجاع / 5 فایل |
| 4 | GET | `/api/v1/market/instruments/{symbol}` | market_data_service | Market Data | market-data-api | market_data_client | NO (404 if URL unset) | NO | 8 ارجاع / 3 فایل |
| 5 | GET | `/api/v1/stocks/search` | site_api/market_service.py | Market Data | market-data-api | market_data_client | yes | yes | 11 ارجاع / 11 فایل |
| 6 | GET | `/api/v1/stocks/{symbol}` | site_api/market_service.py | Market Data / composition (undecided) | market-api | - | only | yes | 44 ارجاع / 16 فایل |
| 7 | GET | `/api/v1/stocks/{symbol}/prices` | site_api/market_service.py | Market Data | market-data-api | market_data_client | yes | yes | فقط مسیریابی (قرارداد) |
| 8 | GET | `/api/v1/stocks/{symbol}/shareholders` | site_api/ownership_service.py | Ownership | ownership-api | ownership_client | yes | yes | فقط مسیریابی (قرارداد) |
| 9 | GET | `/api/v1/stocks/{symbol}/ownership-series` | site_api/ownership_service.py | Ownership | ownership-api | ownership_client | yes | yes | فقط مسیریابی (قرارداد) |
| 10 | GET | `/api/v1/stocks/{symbol}/corporate-actions` | server.py (36 LOC inline) | Market Data (proposed) | market-api | - | only | yes | فقط مسیریابی (قرارداد) |
| 11 | GET | `/api/v1/stocks/{symbol}/data-quality` | server.py (28 LOC inline) | Market Data (proposed) | market-api | - | only | yes | فقط مسیریابی (قرارداد) |
| 12 | GET | `/api/v1/shareholders/search` | site_api/ownership_service.py | Ownership | ownership-api | ownership_client | yes | yes | 8 ارجاع / 8 فایل |
| 13 | GET | `/api/v1/shareholders/observation-history` | site_api/ownership_service.py | Ownership | ownership-api | ownership_client | yes | yes | 5 ارجاع / 5 فایل |
| 14 | GET | `/api/v1/portfolios/investors` | site_api/portfolio_service.py | Portfolio | portfolio-api | portfolio_client | yes | yes | 9 ارجاع / 9 فایل |
| 15 | GET | `/api/v1/portfolios/{id}` | site_api/portfolio_service.py + server.py helpers | Portfolio | portfolio-api | portfolio_client | yes | yes | 27 ارجاع / 27 فایل |
| 16 | GET | `/api/v1/portfolios/{id}/history` | site_api/portfolio_service.py + server.py build_portfolio_history_summary (174 LOC) | Portfolio | portfolio-api | portfolio_client | yes | yes | فقط مسیریابی (قرارداد) |
| 17 | POST | `/api/v1/screener/query` | site_api/analytics_service.py + screener_service | Screener | screener-api | screener_client | yes | yes | 18 ارجاع / 18 فایل |
| 18 | POST | `/api/v1/screener/export` | site_api/analytics_service.py + screener_service | Screener | screener-api | screener_client | yes | yes | 10 ارجاع / 10 فایل |
| 19 | GET | `/api/v1/screener/saved-filters` | server.py (9 LOC, sidecar SQLite, global) | UNDECIDED (ADR-0003) | market-api | - | only | yes | 4 ارجاع / 4 فایل |
| 20 | POST | `/api/v1/screener/saved-filters` | server.py (16 LOC, sidecar SQLite, global) | UNDECIDED (ADR-0003) | market-api | - | only | yes | 4 ارجاع / 4 فایل |
| 21 | GET | `/api/v1/watchlists/default` | server.py (21 LOC, sidecar SQLite, global) | watchlist-service (ADR-0003) | market-api | - | only | yes | 7 ارجاع / 3 فایل |
| 22 | POST | `/api/v1/watchlists/default/symbols` | server.py (40 LOC) | watchlist-service (ADR-0003) | market-api | - | only | yes | 4 ارجاع / 3 فایل |
| 23 | DELETE | `/api/v1/watchlists/default/symbols/{symbol}` | server.py (8 LOC) | watchlist-service (ADR-0003) | market-api | - | only | yes | 4 ارجاع / 1 فایل |
| 24 | GET | `/api/v1/admin/overview` | server.py (24 LOC) | market-admin-api (ADR-0003) | market-api | - | only | yes | 4 ارجاع / 4 فایل |
| 25 | GET | `/api/v1/admin/manifests` | server.py (30 LOC) | market-admin-api (ADR-0003) | market-api | - | only | yes | 1 ارجاع / 1 فایل |
| 26 | GET | `/api/v1/admin/errors` | server.py (17 LOC) | market-admin-api (ADR-0003) | market-api | - | only | yes | فقط مسیریابی (قرارداد) |
| 27 | GET | `/api/v1/admin/identity/queue` | server.py (12 LOC) | market-admin-api (ADR-0003) | market-api | - | only | yes | فقط مسیریابی (قرارداد) |
| 28 | POST | `/api/v1/admin/ingestion/trigger` | dispatch.py | market-admin-api (ADR-0003) | market-api | - | 501 not wired | yes | 3 ارجاع / 3 فایل |
| 29 | POST | `/api/v1/admin/identity/resolve` | dispatch.py | market-admin-api + Ownership (ADR-0003) | market-api | - | 501 not wired | yes | 1 ارجاع / 1 فایل |

«فقط‌قدیمی» (`only`) یعنی هیچ میکروسرویسی معادل ندارد و Caddy آن را به `market-api` می‌فرستد: **۱۶ مسیر** = ۱۴ مسیر فعال (overview، watch، stock detail، corporate-actions، data-quality، saved-filters×2، watchlist×3، admin×4) + ۲ مسیر که ۵۰۱ می‌دهند.
«پوشش تست» = ارجاع مستقیم به مسیر در `tests/`؛ «فقط مسیریابی» یعنی فقط تست قرارداد بدون دیتابیس.

## ۴. تصمیم پیشنهادی برای سؤال دوم (اصلاح‌شده)

سند مرحله ۸ می‌گوید «میکروسرویس‌ها مرجع قطعی و `server.py` فقط لایه‌ی سازگاری». این برای **قرارداد API، مسیریابی و مالکیت** درست است و تأیید می‌شود. برای **کد** باید دقیق‌تر گفت:

> میکروسرویس‌ها مرجع قطعی قرارداد، مسیریابی و مالکیت داده‌اند. منطق کسب‌وکار باید از `server.py` به بسته‌های متعلق به همان سرویس منتقل شود تا وابستگی معکوس شود (سرویس‌ها به `server.py` وابسته نباشند؛ `server.py` در صورت ماندن، فقط Adapter باشد). تا وقتی حتی یک سرویس `SiteApi` را import می‌کند یا یک مسیر فقط در `server.py` پیاده شده است، حذف یا کوچک‌سازی `server.py` ممنوع است.

این با ADR-0003 و اصل «استقلال واقعی سرویس‌ها» سازگار است: امروز استقلال Ownership/Portfolio/Screener فقط در سطح فرایند و HTTP است، نه در سطح کد و ایمیج.

## ۵. زیرمراحل مرحله ۸ (اصلاح‌شده)

| بخش | اقدام | وضعیت |
|---|---|---|
| 8.1 | فهرست Endpointها | ✅ این سند |
| 8.2 | تطبیق با سرویس مالک | ✅ این سند (چند مالک «پیشنهادی/تصمیم‌نگرفته» است) |
| 8.3 | تست‌های Characterization (اول: ۴ مسیر بدون تست خروجی، سپس saved-filters، watchlist، admin، market overview/watch، stock detail) روی دیتابیس fixture | بعدی |
| 8.4 | کرنل مشترک: تقویم جلالی، بازکننده‌های SQLite، خطاها (توابع خالص، ریسک کم) | |
| 8.5 | انتقال `refresh_summaries` و کمک‌هایش به بسته‌ی Refresh Worker، با تست golden روی تعداد ردیف/checksum پروجکشن (طبق «Migration safeguards») | ریسک بالا |
| 8.6 | سرویس‌های Ownership/Portfolio/Screener بسته‌ی منطق خودشان را بگیرند؛ حذف `SiteApi` از `runtime.py`ها و `COPY server.py` از Dockerfileها | |
| 8.7 | انتقال مسیرهای «فقط‌قدیمی» به مالک نهایی (watchlist/admin طبق ADR-0003؛ بقیه طبق تصمیم زیر) | |
| 8.8 | حذف کلاینت‌های proxy و fallback قدیمی پس از اثبات مسیریابی Edge (مرحله ۱۱) و عدم استفاده | |

## ۶. تصمیم‌های لازم از شما
1. تأیید جمله‌ی تصمیم در بخش ۴ (وارونه‌سازی وابستگی).
2. مالک `market/overview`، `market/watch`، `stocks/{symbol}` (ترکیبی)، `corporate-actions` و `data-quality`: پیشنهاد من Market Data است. برای `stocks/{symbol}` باید مشخص شود ترکیب چندسرویسی در لایه‌ی gateway انجام شود یا Market Data فقط بخش خودش را بدهد.
3. کلاینت‌های proxy: تا اثبات مسیریابی Edge نگه داشته شوند و بعد حذف شوند.
