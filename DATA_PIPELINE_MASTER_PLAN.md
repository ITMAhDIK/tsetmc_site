# Tloomberg Central Data Platform — سند مادر معماری و نقشه راه

> وضعیت: Architecture Baseline / Implementation Plan  
> شاخه هدف: **Data_Pipeline**  
> آخرین بازبینی: 2026-12-06  
> زبان سند: فارسی  
> **الزامی:** هر توسعه‌دهنده، Agent، Reviewer و Automation که در دریافت، پردازش، ذخیره‌سازی، محاسبات، انتشار، API یا مصرف داده Tloomberg تغییری ایجاد می‌کند، باید پیش از تغییر این سند و فایل ریشه AGENTS.md را بخواند.

## کنترل سند و قواعد غیرقابل‌چشم‌پوشی

این سند مرجع اصلی معماری و اجرای Central Data Platform است. این سند مجوز بازنویسی فوری سرویس‌ها یا دیتابیس‌های موجود نیست.

1. تمام تغییرات این ابتکار فقط روی شاخه **Data_Pipeline** انجام شوند؛ تغییر شاخه فقط با دستور صریح مالک مخزن مجاز است.
2. بدون تأیید صریح، هیچ Merge به main، استقرار Production یا تغییر داده Production انجام نشود.
3. این پروژه با شاخه‌های own_index، database-optimizer، Investor Network و سایر Featureها مخلوط نشود. آن ماژول‌ها در آینده فقط از طریق قراردادهای تأییدشده از زیرساخت داده استفاده می‌کنند.
4. برای داده‌ای که مالک مشخص دارد، منبع حقیقت دوم نسازید.
5. فرض نکنید مخزن فقط یک دیتابیس دارد. پیکربندی‌های Production فعلی چندین سرویس و دیتابیس PostgreSQL با Roleهای جدا را نشان می‌دهند. مرز مالکیت و دسترسی باید حفظ شود، مگر اینکه ADR مصوب خلاف آن را تعیین کند.
6. هیچ دیتابیس، Migration یا فایل داده موجود صرفاً برای یکسان‌سازی معماری حذف یا بازنویسی نشود.
7. برای Regression شبکه سرمایه‌گذاران، Fixture تأییدشده ۴۷ فایل اکسل حفظ شود؛ کل مخزن ۳۵۵ آبجکتی بدون درخواست صریح پردازش نشود.
8. هیچ Excel/CSV parsing، ساخت گراف تاریخی یا محاسبه سنگین در مرورگر یا Page Request انجام نشود.
9. هیچ Release ناقص یا اعتبارسنجی‌نشده به‌عنوان نسخه جاری منتشر نشود.
10. کد نوشته‌شده به‌تنهایی به معنی تکمیل فاز نیست؛ تست، شواهد، مستندات و Acceptance Gate الزامی‌اند.

اگر تصمیم اجرایی با این سند یا قرارداد سرویس موجود تعارض دارد، پیش از پیاده‌سازی ADR ایجاد کنید و تعارض را شفاف کنید.

---

# ۱. اهداف نهایی پروژه

## ۱.۱ هدف کلان

تبدیل Tloomberg به پلتفرمی داده‌محور که دریافت، استخراج، استانداردسازی، اعتبارسنجی، محاسبه و انتشار داده در سمت سرور و به‌صورت مرکزی انجام شود؛ سپس همه صفحات از داده استاندارد و از پیش آماده استفاده کنند.

**اصل اصلی: Compute once, reuse everywhere.**

ورود کاربر یا باز کردن صفحه نباید باعث خواندن مجموعه فایل‌های خام، Parsing اکسل، ساخت مجدد گراف، محاسبه تاریخچه یا اجرای پردازش سنگین شود. این عملیات باید پیش از درخواست کاربر و در Workerهای پس‌زمینه انجام شده و نتیجه معتبر منتشر شده باشد.

## ۱.۲ اهداف عملکردی

- دریافت داده از منابع متعدد با Adapterهای مستقل و قابل توسعه.
- ثبت منشأ، نسخه، زمان دریافت و Hash محتوای هر منبع.
- نگهداری نسخه خام برای ممیزی و بازسازی.
- تبدیل ورودی‌ها به قراردادهای استاندارد و قابل استفاده مجدد.
- جلوگیری از Parsing و محاسبه تکراری.
- پردازش افزایشی بر اساس تغییر واقعی داده و وابستگی محاسبات.
- پشتیبانی از Checkpoint، Resume، Retry، Replay و Rebuild کنترل‌شده.
- تولید Featureهای مشترک فقط یک بار.
- ساخت Materialized Outputهای مخصوص صفحات و APIها.
- انتشار نسخه‌ای، اتمیک و قابل Rollback.
- ارائه داده از API و/یا Object Storage + CDN با Cache مناسب.
- حفظ سازگاری با سرویس‌ها، قراردادها، مجوزها و دیتابیس‌های موجود.
- مشاهده‌پذیری کامل برای مدیر سیستم و تیم فنی.

## ۱.۳ اهداف غیرعملکردی

- **Correctness:** بهینه‌سازی نباید صحت محاسبات مالی یا تاریخی را قربانی کند.
- **Idempotency:** اجرای دوباره Job نباید داده تکراری یا اثر جانبی ناخواسته بسازد.
- **Reproducibility:** خروجی با دانستن ورودی، نسخه Schema و Algorithm قابل بازسازی باشد.
- **Traceability:** هر خروجی به منبع و نسخه ورودی قابل ردیابی باشد.
- **Isolation:** خرابی یک Worker یا ماژول کل سایت را متوقف نکند.
- **Availability:** هنگام شکست پردازش جدید، آخرین Release معتبر قابل ارائه بماند.
- **Security:** داده عمومی، خصوصی و داخلی سطوح دسترسی مجزا داشته باشند.
- **Scalability:** رشد از ۴۷ فایل فعلی به حداقل ۱۲۰۰ فایل و حجم بیشتر با Benchmark واقعی سنجیده شود.
- **Maintainability:** قراردادها، مسئولیت‌ها، Migrationها و تصمیم‌ها مستند باشند.
- **Cost awareness:** Redis، Kafka یا Microservice جدید فقط با نیاز اثبات‌شده و ADR اضافه شود.

## ۱.۴ اهداف تجربه کاربر

- باز شدن صفحات اصلی بدون انتظار برای پردازش داده خام.
- دریافت سریع اطلاعات آماده و نسخه‌دار.
- نمایش زمان آخرین به‌روزرسانی و وضعیت تازگی/کیفیت داده.
- صفحه‌بندی و بارگذاری تدریجی مجموعه‌های بزرگ.
- حفظ مجوزها و اشتراک‌ها؛ خروجی عمومی نباید اطلاعات کاربران یا داده محدودشده را افشا کند.
- هنگام اختلال Pipeline، آخرین داده معتبر با وضعیت تازگی نمایش داده شود؛ محاسبه سنگین inline انجام نشود.

## ۱.۵ معیارهای موفقیت

| معیار | تعریف پذیرش |
|---|---|
| محاسبه سنگین در Browser | صفر |
| Parsing فایل خام در Page Request | صفر |
| پردازش مجدد فایل بدون تغییر | صفر، مگر با تغییر parser/schema/algorithm یا دستور Rebuild |
| Traceability | ۱۰۰٪ خروجی‌های منتشرشده دارای lineage و version |
| انتشار ناقص | صفر Release ناقص به‌عنوان current |
| Recovery | بازیابی Job از آخرین checkpoint معتبر |
| Incremental Processing | فقط Nodeهای وابسته invalid/recompute شوند |
| سازگاری | تمام مهاجرت‌ها دارای Regression و Rollback باشند |
| مقیاس اولیه | Benchmark مستند با ۱۲۰۰ فایل یا workload هم‌ارز |
| API | اندازه‌گیری p50/p95/p99 تحت بار |
| امنیت | صفر افشای داده خصوصی در خروجی عمومی/CDN |

زمان پاسخ و زمان پردازش تا پایان Phase 0 و Benchmark اولیه تعیین می‌شود؛ عدد بدون اندازه‌گیری تضمین محسوب نمی‌شود.

---

# ۲. معماری نهایی سیستم

## ۲.۱ معماری منطقی

~~~text
External Sources
  |-- TSETMC APIs / market feeds
  |-- Excel / CSV workbooks
  |-- Existing service databases (approved contracts only)
  |-- Corporate events / reference data
  v
[1] Source Adapters & Ingestion
  |-- discovery, hash, registry, immutable raw archive
  v
[2] Validation & Normalization
  |-- parsing, schema validation, canonical units/dates
  |-- identity resolution through domain-owned contracts
  v
[3] Canonical Domain Data / Existing Domain Services
  |-- Instrument / Market / Ownership / Price / Events
  |-- existing domain services remain authoritative
  v
[4] Feature & Analytics Computation
  |-- reusable features, dependency graph, incremental compute
  v
[5] Materialization / Serving Projections
  |-- page-ready snapshots and query-oriented read models
  v
[6] Quality Gates & Release Builder
  |-- completeness, consistency, lineage, checksums
  v
[7] Versioned Publishing
  |-- immutable release + atomic current pointer
  v
[8] API / Object Storage / CDN
  v
Tloomberg Frontend and authorized consumers
  |-- fetch, filter, paginate, render; no heavy computation
~~~

## ۲.۲ معماری فیزیکی پیشنهادی

در شروع از **Modular Monolith + independently managed background workers** استفاده شود، نه مجموعه Microserviceهای جدید بدون نیاز اثبات‌شده.

اجزای Deployable:
1. **Data Platform API:** عملیات مدیریتی، وضعیت Pipeline، manifest و read APIهای لازم.
2. **Ingestion Scheduler:** کشف و ثبت منابع جدید یا تغییرکرده.
3. **Worker Pool:** Parsing، Normalization، Validation و Computation بر اساس نوع Job.
4. **Orchestrator / Dependency Manager:** ساخت DAG، مدیریت وضعیت Nodeها و ترتیب اجرا.
5. **Release Publisher:** ساخت Release، اجرای Quality Gate و جابه‌جایی Atomic Pointer.
6. **PostgreSQL:** Control Plane و داده‌های رابطه‌ای/عملیاتی مطابق مرزبندی مالکیت.
7. **Object Storage:** Raw immutable objects، Parquet و خروجی‌های حجیم/نسخه‌دار.
8. **Monitoring:** Metrics، Logs، Traces و Alerting.

این اجزا می‌توانند ابتدا از یک کدبیس و چند Container استفاده کنند. جداسازی به Microservice فقط زمانی انجام شود که مقیاس، مالکیت تیمی، امنیت یا الگوی بار آن را توجیه کند.

## ۲.۳ جریان داده

### A. ورود داده
1. Adapter منبع را کشف می‌کند.
2. فایل/پاسخ با Hash محتوایی شناسایی می‌شود.
3. Source Registry رکورد منبع و نسخه را ثبت می‌کند.
4. نسخه خام بدون تغییر در Raw Storage ذخیره می‌شود.
5. Validation اولیه نوع، اندازه، ساختار و قابلیت خواندن را بررسی می‌کند.
6. Job پایدار با idempotency key ثبت می‌شود.

### B. پردازش
1. Worker Job را با Lease معتبر دریافت می‌کند.
2. Parser داده خام را به رکوردهای میانی تبدیل می‌کند.
3. Normalizer داده را به Canonical Schema تبدیل می‌کند.
4. Resolverهای دامنه‌ای شناسه‌ها را طبق قرارداد معتبر تطبیق می‌دهند.
5. Data Quality checks اجرا می‌شوند.
6. داده استاندارد در مالک/مخزن تعریف‌شده Persist می‌شود.
7. Lineage و checkpoint ثبت می‌شود.
8. تغییر ورودی به Dependency Manager اعلام می‌شود.

### C. محاسبه
1. Fingerprint ورودی و نسخه Algorithm بررسی می‌شود.
2. Nodeهای تغییرکرده و وابسته شناسایی می‌شوند.
3. Jobهای لازم با اولویت مناسب ایجاد می‌شوند.
4. Featureها و Materialized Viewها ساخته می‌شوند.
5. خروجی با نسخه ورودی، Schema و Algorithm ثبت می‌شود.

### D. انتشار
1. Release candidate ساخته می‌شود.
2. تست ساختار، Hash، Referential Integrity، Freshness و کیفیت اجرا می‌شود.
3. خروجی‌ها در مسیر immutable ذخیره می‌شوند.
4. Manifest نهایی ساخته می‌شود.
5. Release به وضعیت COMPLETE/APPROVED می‌رسد.
6. فقط پس از عبور از Gate، pointer نسخه جاری جابه‌جا می‌شود.
7. نسخه قبلی برای Rollback حفظ می‌شود.

### E. مصرف
Frontend/API نسخه جاری را می‌شناسد و فقط فایل/endpoint لازم را دریافت می‌کند. خروجی‌های بزرگ باید partition، pagination یا lazy-load شوند. مرورگر نباید همه داده‌های شبکه یا تاریخچه را بی‌دلیل بارگذاری کند.

## ۲.۴ معماری ذخیره‌سازی چندلایه

| لایه | محتوا | کاربرد |
|---|---|---|
| Raw | فایل و پاسخ اصلی، immutable | ممیزی و بازسازی |
| Staging | داده استخراج‌شده موقت | اعتبارسنجی و تبدیل |
| Canonical | داده استاندارد تحت مالکیت Domain Service | منبع حقیقت عملیاتی |
| Feature | ویژگی مشتق‌شده و نسخه‌دار | استفاده مجدد تحلیلی |
| Materialized | خروجی آماده صفحه/API | Serving |
| Published | Release immutable و manifest | تحویل به کاربران |

**قانون مالکیت:** Canonical Data لزوماً به معنی یک دیتابیس مرکزی مشترک نیست. هر Domain Service مالک داده خود باقی می‌ماند. Data Platform از طریق قراردادهای مجاز، داده را پردازش/تجمیع یا Projectionهای read-only تولید می‌کند. هیچ سرویس نباید بدون قرارداد و مجوز به جدول داخلی سرویس دیگر دسترسی داشته باشد.

## ۲.۵ Data Lineage و Versioning

هر خروجی مشتق‌شده حداقل باید این Metadata را داشته باشد:
- dataset_id و output_key
- source_file_ids یا شناسه snapshotهای ورودی
- fingerprint ورودی‌ها
- schema_version
- parser_version
- algorithm_version
- code_revision یا build identifier
- computed_at و data_as_of
- quality_status
- release_id

خروجی بدون lineage کامل نباید به‌عنوان خروجی معتبر منتشر شود.

## ۲.۶ Incremental Computation و Dependency Graph

تمام محاسبات به‌صورت Nodeهای مشخص در یک Directed Acyclic Graph (DAG) ثبت شوند. هر Node شامل ورودی‌ها، خروجی‌ها، نسخه الگوریتم، سیاست invalidation و کلید partition است.

~~~text
Price Source -> Normalized Prices -> Price Features
                                  -> Sector Indices
                                  -> Market Analytics

Ownership Source -> Normalized Holdings -> Investor Features
                                         -> Investor Network
                                         -> Portfolio Read Models
                                         -> Ownership Analytics

Instrument/Sector Registry -> Sector Membership -> Sector Indices
                                               -> Sector Screener
~~~

قواعد:
- تغییر یک قیمت فقط خروجی‌های وابسته به همان partition/date را invalid کند.
- تغییر شناسه سرمایه‌گذار ممکن است اثر چندنمادی داشته باشد؛ Resolver باید دامنه اثر را اعلام کند.
- تغییر Schema یا Algorithm، خروجی‌های وابسته به نسخه قبلی را stale کند.
- داده دیررس تاریخی با Point-in-Time semantics و Replay کنترل‌شده اعمال شود.
- Full Rebuild باید دامنه انتخابی، dry-run، گزارش تخمینی و تأیید مدیر داشته باشد.

## ۲.۷ Atomic Publishing و Rollback

ساختار مفهومی:

~~~text
published/
  releases/
    <release_id>/
      manifest.json
      market/
      instruments/
      ownership/
      investor-network/
      sector-indices/
      screener/
      analytics/
  current.json
~~~

- Releaseها immutable هستند.
- current.json فقط پس از Quality Gate تغییر می‌کند.
- خروجی‌های release باید checksum داشته باشند.
- Rollback با تغییر pointer به Release معتبر قبلی انجام می‌شود، نه بازنویسی داده تاریخی.
- انتشار جزئی فقط با consistency groupهای صریح و نمایش وضعیت stale مجاز است؛ پیش‌فرض انتشار کامل و سازگار است.

## ۲.۸ تفکیک Public و Private Data

- Public market datasets می‌توانند از CDN ارائه شوند.
- پرتفوی، حساب، اشتراک، رویداد کاربر و داده شخصی فقط از API احراز هویت‌شده با Authorization کنترل‌شده ارائه می‌شوند.
- خروجی عمومی نباید شامل شناسه داخلی کاربران، اطلاعات محرمانه یا داده محدودشده باشد.
- Cache داده خصوصی باید user/permission scoped باشد؛ هرگز shared public cache نشود.

## ۲.۹ رفتار زمان خرابی

- در شکست پردازش جدید، آخرین Release معتبر فعال می‌ماند.
- اگر داده از Freshness threshold عبور کرد، وضعیت آن قابل مشاهده باشد.
- API برای جبران داده stale، محاسبه سنگین inline اجرا نکند.
- Job شکست‌خورده با Retry محدود و Backoff اجرا شود؛ پس از سقف تلاش به Dead-letter/Quarantine برود.
- Recovery و Rollback بدون حذف Raw Data ممکن باشد.

---

# ۳. اجزای اصلی و مسئولیت هرکدام

| جزء | مسئولیت اصلی | خارج از مسئولیت |
|---|---|---|
| Source Adapter | اتصال به منبع و خواندن ورودی | منطق تجاری ماژول |
| Source Registry | شناسه منبع، نسخه و metadata | ذخیره حقیقت دامنه |
| Raw Archive | نگهداری immutable ورودی | تغییر فایل اصلی |
| Ingestion Service | discovery، hash، registration و scheduling | محاسبات تحلیلی |
| Parser | استخراج ساختار خام | تصمیم هویت یا ارزش مالی |
| Normalizer | تبدیل واحد، تاریخ، نام و schema | جعل داده گمشده |
| Identity Resolver | تطبیق شناسه طبق قواعد مالک دامنه | ادغام حدسی شناسه‌های نامرتبط |
| Data Quality Engine | بررسی completeness، validity و consistency | اصلاح بی‌ردپای داده |
| Processing Orchestrator | اجرای Job و DAG | مالکیت داده دامنه |
| Worker Pool | اجرای وظایف محدود و قابل retry | دسترسی نامحدود به همه دیتابیس‌ها |
| Checkpoint/Recovery | ثبت پیشرفت و بازیابی | ادعای exactly-once سراسری |
| Dependency Manager | invalidation و تعیین محاسبات وابسته | محاسبه خود Feature |
| Canonical Data Adapter | دسترسی قراردادی به داده Domain Service | دور زدن API/مالکیت سرویس |
| Feature Store | نگهداری Featureهای reusable و نسخه‌دار | منبع حقیقت خام |
| Materialization Builder | ساخت read model مخصوص مصرف | منطق احراز هویت |
| Release Builder | بسته‌بندی و نسخه‌بندی خروجی | انتشار بدون Gate |
| Publisher | انتشار atomic و rollback | اجرای محاسبات |
| Read API | auth، validation، pagination و تحویل | Parsing فایل خام |
| CDN/Cache | تحویل سریع داده عمومی و immutable | ذخیره ناامن داده خصوصی |
| Scheduler | trigger دوره‌ای و رویدادی | منطق تجاری محاسبه |
| Monitoring/Alerting | metrics، logs، traces و هشدار | پنهان کردن شکست Job |
| Admin Operations | مشاهده، retry، rebuild، release و audit | تغییر بی‌ردپای داده |

## ۳.۱ قرارداد Job

هر Job حداقل شامل این فیلدها باشد:

~~~text
job_id
job_type
idempotency_key
source_id / input_partition
target_node
priority
status
attempt_count
lease_owner
lease_expires_at
checkpoint
created_at
started_at
updated_at
completed_at
error_code
error_summary
trace_id
~~~

وضعیت‌ها: PENDING, CLAIMED, RUNNING, RETRY_WAIT, SUCCEEDED, FAILED, CANCELLED, DEAD_LETTER.

Lease با Heartbeat تمدید شود. Job با Lease منقضی‌شده پس از بررسی به صف بازگردد. الگوی تحویل، at-least-once + idempotent writes باشد؛ از ادعای exactly-once در کل سیستم خودداری شود.

## ۳.۲ قرارداد Feature و Materialized Output

هر Feature/Output باید:
- نام و تعریف تجاری مستند داشته باشد.
- واحد و دقت عددی مشخص داشته باشد.
- ورودی‌های صریح و versioned داشته باشد.
- algorithm version داشته باشد.
- partition key و invalidation scope مشخص داشته باشد.
- freshness expectation داشته باشد.
- quality checks داشته باشد.
- امکان full/partition rebuild داشته باشد.

## ۳.۳ مسئولیت Domain Serviceها

- **Market Data:** مالک داده قیمت، معاملات و اطلاعات بازار طبق قرارداد موجود.
- **Ownership:** مالک منطق مالکیت، تاریخچه سهام‌داران و semantics افشای مالکیت.
- **Identity:** مالک هویت حساب‌های کاربری و شناسه احراز هویت؛ این مفهوم با Investor Identity بازار یکی نیست.
- **Commerce:** مالک اشتراک، پرداخت و entitlement.
- **Portfolio:** مالک محاسبات و داده پرتفوی کاربر، با مصرف داده بازار/مالکیت از قراردادهای مجاز.
- **Screener:** مالک تعریف فیلترها و قواعد اسکرینر، با مصرف Featureهای مشترک.
- **Investor Network:** مالک منطق affinity و graph؛ مصرف‌کننده read-only داده مالکیت و قیمت.
- **Sector Index:** مالک فرمول‌ها، membership و خروجی شاخص‌ها؛ مصرف‌کننده داده قیمت، نماد و رویداد شرکتی.

Data Platform زیرساخت مشترک است و نباید مرزهای فوق را محو کند.

---

# ۴. انتخاب فناوری و زیرساخت

## ۴.۱ اصول انتخاب

1. ابتدا از فناوری‌ها و الگوهای موجود در Repository استفاده شود.
2. افزودن dependency یا سرویس جدید باید با Benchmark یا نیاز عملیاتی توجیه شود.
3. فناوری انتخابی باید در Ubuntu Server، Docker و CI قابل اجرا باشد.
4. نسخه‌ها pin شوند و imageهای Production immutable باشند.
5. انتخاب نهایی بعد از Phase 0 و با ADR ثبت شود.

## ۴.۲ Stack پیشنهادی

| لایه | انتخاب پایه | توضیح و محدودیت |
|---|---|---|
| OS | Ubuntu Server 24.04 LTS | محیط هدف Production |
| Runtime | Python | سازگار با اکوسیستم پردازش فعلی |
| API | FastAPI در صورت سازگاری با APIهای موجود | قرارداد و Auth با Gateway فعلی هماهنگ شود |
| Relational DB | PostgreSQL | در Compose فعلی چند دیتابیس سرویس‌محور وجود دارد؛ DB مشترک بدون ADR ممنوع |
| Tabular processing | Polars + PyArrow | برای فایل حجیم، streaming/batched؛ pandas فقط در صورت نیاز |
| Analytical format | Parquet | برای partitioned analytical datasets و انتقال batch |
| Raw/Object storage | S3-compatible یا private filesystem در مرحله اول | انتخاب backend پس از بررسی هزینه، backup و deployment |
| Job persistence | صف durable مبتنی بر PostgreSQL در مرحله اول، مشروط به Benchmark | claim اتمیک، lease؛ broker مستقل فقط در صورت نیاز اثبات‌شده |
| Cache | CDN + HTTP caching برای public immutable assets | Redis فعلاً اجباری نیست |
| Reverse proxy | Caddy/Nginx مطابق استقرار موجود | از دو proxy موازی بدون دلیل اجتناب شود |
| Containers | Docker Compose | همسو با Composeهای موجود؛ Kubernetes فعلاً هدف نیست |
| Metrics | Prometheus-compatible | داشبورد Grafana یا جایگزین سبک |
| Logs | structured JSON logs | trace_id و job_id در تمام اجزا |
| Tracing | OpenTelemetry در صورت نیاز | مرحله‌ای و پس از baseline |
| CI | GitHub Actions موجود | lint، unit، contract، integration و artifact checks |
| Frontend delivery | API + versioned JSON/Parquet artifacts | فرمت مصرف با اندازه و نیاز هر dataset تعیین شود |

## ۴.۳ PostgreSQL و مرزبندی دیتابیس

Repository دارای چند سرویس و تنظیمات PostgreSQL با database roleهای مجزا است. بنابراین:
- پیش از طراحی Schema، تمام database ownership و connection strings موجود در deployment بررسی شوند.
- Data Platform می‌تواند دیتابیس اختصاصی برای registry/jobs/releases داشته باشد، اما فقط پس از ADR و طراحی Roleها.
- Domain Serviceها مالک جدول‌های خود هستند.
- مصرف داده بین سرویس‌ها از API، export contract، read replica یا projection مجاز انجام شود؛ نه query مستقیم و پنهانی به جداول خصوصی.
- هر runtime role حداقل دسترسی لازم را داشته باشد.
- Migration role از runtime role جدا باشد.
- connection poolها محدود و با سقف کل اتصال‌ها محاسبه شوند.

## ۴.۴ انتخاب Queue

مرحله اول: صف پایدار PostgreSQL با claim اتمیک، lease، heartbeat، retry و dead-letter؛ تا وقتی نرخ Job و رقابت Workerها در Benchmark قابل قبول باشد.

RabbitMQ، Redis Streams یا Kafka فقط وقتی بررسی شوند که:
- throughput صف از ظرفیت PostgreSQL عبور کند؛
- نیاز به fan-out و event streaming مستقل وجود داشته باشد؛
- latency یا contention صف مانع SLO شود؛
- چند مصرف‌کننده مستقل به event log پایدار نیاز داشته باشند.

Kafka برای ۱۲۰۰ فایل اکسل به‌تنهایی توجیه ندارد.

## ۴.۵ Worker و پردازش فایل

- Workerها بر اساس نوع کار و محدودیت منابع pool جدا یا queue جدا داشته باشند.
- همه فایل‌ها هم‌زمان در RAM بارگذاری نشوند.
- Parsing به‌صورت batch/streaming و با سقف حافظه انجام شود.
- تعداد Worker قابل تنظیم و بر اساس Benchmark تعیین شود.
- عملیات نوشتن batch، transaction و retry-safe باشد.
- برای SQLiteهای فعلی، الگوی single-writer/controlled writer حفظ شود؛ برای PostgreSQL نیز pool و transaction boundary مشخص باشد.
- CPU-bound و I/O-bound jobها در صورت نیاز جدا شوند.

## ۴.۶ Storage و Partitioning

- Raw object با content hash و metadata ذخیره شود.
- فایل خام overwrite نشود؛ نسخه جدید object جدید است.
- Parquet برای داده‌های حجیم تحلیلی استفاده شود.
- Partition بر اساس دامنه/تاریخ/نماد و الگوی query واقعی طراحی شود؛ از small-file explosion اجتناب شود.
- JSON خروجی Serving برای مرورگر متناسب با صفحه، محدود و chunked باشد.
- Lifecycle و retention برای raw، intermediate، release و backup مستند شود.

## ۴.۷ API و Cache

- API باید سبک، read-oriented و بدون محاسبه تاریخی باشد.
- public immutable assets: URL نسخه‌دار و Cache بلندمدت + immutable.
- current manifest: revalidation یا no-cache.
- private/user-scoped data: Auth و Authorization در هر درخواست؛ Cache خصوصی با کلید امن یا no-store.
- ETag/If-None-Match و compression برای فایل‌های بزرگ.
- pagination، filtering و response-size limits.
- rate limit و timeout.
- آخرین Release معتبر در زمان اختلال پردازش قابل سرو باشد.

## ۴.۸ استقرار و امنیت

- Ubuntu Server 24.04 LTS و Docker Compose مطابق الگوی فعلی.
- imageها با digest یا tag تغییرناپذیر pin شوند.
- containerها تا حد امکان read-only، non-root، no-new-privileges و دارای resource limits اجرا شوند.
- secrets داخل Git یا image قرار نگیرند.
- health و readiness از liveness جدا باشند.
- backup رمزگذاری‌شده و off-host باشد.
- شبکه backend از public ingress جدا باشد.
- فقط reverse proxy پورت‌های عمومی را expose کند.
- Migration دیتابیس با role مستقل و backup/rollback plan اجرا شود.

---

# ۵. نقشه راه اجرایی فازبه‌فاز

## قواعد اجرای فازها

- فازها به ترتیب اجرا می‌شوند؛ فاز بعدی بدون عبور از Gate فاز قبلی شروع نمی‌شود.
- طراحی و تست فازهای بعدی می‌تواند موازی باشد، اما Production migration تا تأیید Gate ممنوع است.
- هر فاز باید PR/commitهای کوچک، تست مستقل و گزارش نتیجه داشته باشد.
- هر ادعای تست باید همراه فرمان، محیط، fixture، تعداد تست و نتیجه واقعی باشد.
- هر فاز دارای Scope، Out of Scope، Deliverables، Tests و Acceptance Gate است.

## Phase 0 — Repository & Production Architecture Audit

**هدف:** کشف معماری واقعی و جلوگیری از طراحی بر اساس فرضیات.

### Scope
1. فهرست سرویس‌ها، ماژول‌ها، APIها، Workerها، schedulerها و deploymentها.
2. فهرست دیتابیس‌ها، SQLite، PostgreSQL databaseها، schemaها، migrationها، roleها و مسیرهای اتصال.
3. شناسایی منابع داده: Excel/CSV، TSETMC، JSON، APIهای بیرونی و دیتابیس سرویس‌ها.
4. فهرست محاسبات سنگین و تکراری در Backend و Frontend.
5. ترسیم Data Flow برای Market، Ownership، Investor Network، Indices، Screener، Portfolio و Analytics.
6. ثبت حجم فایل‌ها، row count، حجم دیتابیس، زمان اجرا، RAM/CPU، API latency و اندازه خروجی.
7. بررسی deployment و GitHub Actions.
8. بررسی مرزهای Identity/Commerce و داده خصوصی.

### Deliverables
- docs/data-platform/00_CURRENT_STATE_AUDIT.md
- 01_SOURCE_INVENTORY.md
- 02_DATABASE_AND_OWNERSHIP_INVENTORY.md
- 03_COMPUTATION_INVENTORY.md
- 04_DATA_FLOW_CURRENT.md
- 05_PERFORMANCE_BASELINE.md
- 06_TARGET_GAPS_AND_RISKS.md
- فهرست ADRهای موردنیاز و مرزهای مهاجرت.

### Tests / Evidence
- Inventory scripts فقط read-only باشند.
- هیچ Production write یا migration انجام نشود.
- Baseline با command و timestamp قابل تکرار ثبت شود.
- تست‌های موجود ثبت شوند، نه اینکه بی‌صدا تغییر کنند.

### Acceptance Gate
تمام منابع، دیتابیس‌ها، محاسبات و مرزهای مالکیت شناخته شده باشند؛ ناشناخته‌ها با owner و روش بررسی ثبت شوند. پیش از تأیید Audit هیچ Schema جدیدی ساخته نشود.

---

## Phase 1 — Data Contracts, Ownership & Canonical Semantics

**هدف:** تعریف زبان مشترک داده و مرز مالکیت.

### Scope
1. Data Dictionary برای Instrument، Investor، Investor Identifier، Shareholding، Price، Volume، Sector، Corporate Event، Market Session و Source Snapshot.
2. تعریف Schemaهای versioned (JSON Schema یا مدل معادل).
3. تعیین نوع، precision، unit، currency، timezone، calendar و null semantics هر فیلد.
4. تعیین شناسه پایدار و کلید طبیعی/مصنوعی هر entity.
5. تعیین data owner و allowed consumer برای هر dataset.
6. تعریف قرارداد بین Data Platform و Domain Serviceها.
7. تعیین backward/forward compatibility و schema migration.
8. تعریف Point-in-Time semantics و effective/observed timestamps.

### قواعد حیاتی
- IRR/ریال و تومان بدون تبدیل صریح مخلوط نشوند.
- تاریخ ذخیره‌سازی، timezone و نمایش شمسی/میلادی جدا تعریف شوند.
- شناسه Investor با شناسه حساب کاربری Identity یکی نیست.
- schemeهای شناسه سهام‌دار مانند holder_id، share_id و ondate_share_id بدون قاعده معتبر merge نشوند.
- نبود disclosure به معنی فروش نیست.
- null، zero، unknown و not-reported معانی جدا داشته باشند.

### Deliverables
- docs/data-platform/10_DATA_DICTIONARY.md
- 11_DATA_OWNERSHIP_MATRIX.md
- contracts/* schemaها و نمونه‌های معتبر/نامعتبر
- 12_VERSIONING_AND_COMPATIBILITY.md

### Tests
- Schema contract tests.
- Unit/round-trip tests برای واحد، تاریخ و precision.
- Negative tests برای شناسه/واحد نامعتبر.
- Compatibility tests برای نسخه‌های پشتیبانی‌شده.

### Acceptance Gate
هیچ قرارداد حیاتی مبهم نباشد؛ هر dataset owner و consumer مشخص داشته باشد؛ نمونه‌های واقعی موجود با قراردادها validate شوند.

---

## Phase 2 — Source Registry, Ingestion & Immutable Raw Archive

**هدف:** ورود قابل ردیابی و بدون تکرار داده.

### Scope
1. Adapter interface مشترک برای فایل و API.
2. Source Registry و File Registry.
3. Content hash (مثلاً SHA-256)، size، filename، source timestamp، discovery/ingestion timestamp.
4. تشخیص duplicate بر اساس content hash نه filename.
5. تشخیص نسخه جدید فایل با نام ثابت.
6. ذخیره Raw immutable و metadata.
7. validation اولیه و quarantine.
8. Job creation با idempotency key.
9. dry-run و manual re-ingest.
10. کنترل مسیر، MIME، extension، حجم و archive safety.

### Deliverables
- ingestion adapter contract
- registry migrations
- raw storage adapter
- file discovery CLI/admin operation
- quarantine report
- ingestion runbook

### Tests
- فایل یکسان با نام متفاوت.
- نام یکسان با محتوای تغییرکرده.
- upload قطع‌شده.
- workbook خراب.
- schema پشتیبانی‌نشده.
- discovery هم‌زمان duplicate.
- path traversal و فایل بیش از حد بزرگ.

### Acceptance Gate
هر ورودی شناسه و lineage داشته باشد؛ duplicate content دوباره parse نشود؛ Raw immutable بماند؛ فایل نامعتبر به canonical storage راه نیابد.

---

## Phase 3 — Processing Runtime, Workers & Recovery

**هدف:** اجرای امن، موازی و قابل بازیابی پردازش.

### Scope
1. Job state machine و durable queue.
2. Worker claim با lease و heartbeat.
3. worker pool قابل تنظیم و resource limits.
4. parser registry و versioning.
5. batch/stream processing.
6. checkpoint per file/partition/stage.
7. retry با exponential backoff و jitter.
8. dead-letter/quarantine و manual replay.
9. idempotent persistence و transaction boundaries.
10. graceful shutdown و recovery پس از crash.
11. central/controlled DB writer جایی که backend دیتابیس نیاز دارد.
12. structured logs و trace/job correlation.

### Deliverables
- worker runtime
- orchestrator
- job repository and migrations
- checkpoint/recovery subsystem
- CLI برای pause/resume/retry/cancel
- operational runbook

### Tests
- kill worker وسط فایل.
- kill worker پس از write و پیش از acknowledgement.
- expired lease recovery.
- دو Worker برای یک Job.
- database disconnect/reconnect.
- retry exhaustion.
- محدودیت حافظه و workbook بزرگ.
- اجرای تکراری و idempotency.

### Acceptance Gate
Job از دست نرود؛ duplicate side effect رخ ندهد؛ Workerها محدودیت منابع داشته باشند؛ retry و recovery قابل مشاهده و تست‌شده باشد.

---

## Phase 4 — Normalization, Canonical Data Adapters & Quality Engine

**هدف:** تبدیل داده خام به داده استاندارد قابل اعتماد.

### Scope
1. Parser خروجی را به staging schema تبدیل کند.
2. Normalizer برای units، dates، symbols، decimals و encoding.
3. domain resolverها از قرارداد owner استفاده کنند.
4. deduplication با قواعد مستند و قابل ممیزی.
5. data quality rules و severity.
6. quarantine رکوردهای نامعتبر بدون حذف خام.
7. canonical persistence از طریق adapter/API مجاز.
8. lineage رکورد تا فایل و sheet/row یا API source.
9. late-arriving/corrected data semantics.
10. data quality report برای هر source/run/dataset.

### Deliverables
- canonical models and adapters
- normalization library
- quality rule registry
- lineage model
- rejected-record report
- data quality API/report

### Tests
- schema variants و malformed rows.
- unit conversion و precision.
- Jalali/Gregorian و timezone boundaries.
- duplicate rows و repeated observations معتبر.
- identity scheme ambiguity.
- missing vs zero vs not-reported.
- corrected historical record.
- referential integrity.

### Acceptance Gate
داده canonical بدون lineage یا quality status ذخیره/منتشر نشود؛ identity merge حدسی انجام نشود؛ نرخ رد/اصلاح مستند باشد.

---

## Phase 5 — Dependency Graph & Incremental Computation

**هدف:** محاسبه مجدد فقط در محدوده اثر تغییر.

### Scope
1. ثبت Node/Edge و قرارداد ورودی/خروجی محاسبات.
2. deterministic input fingerprint.
3. algorithm/schema/code version dependency.
4. partition-aware invalidation.
5. dependency traversal و topological scheduling.
6. deduplication of pending recompute jobs.
7. global vs local invalidation policy.
8. late-arrival replay و point-in-time rebuild.
9. dry-run impact analysis.
10. full rebuild با approval و گزارش هزینه تخمینی.

### Deliverables
- dependency registry
- graph resolver
- invalidation engine
- recompute planner
- replay/rebuild CLI
- dependency visualization/report

### Tests
- تغییر یک partition.
- اصلاح منبع با اثر بر چند partition.
- identity remap با اثر گسترده.
- تغییر algorithm version.
- تغییر schema version.
- رد dependency cycle.
- invalidation تکراری.
- replay از تاریخ تاریخی.
- ثابت ماندن خروجی نامرتبط.

### Acceptance Gate
برای هر محاسبه dependency و invalidation scope صریح باشد؛ full rebuild پنهانی رخ ندهد؛ تغییر بی‌ارتباط خروجی را دوباره محاسبه نکند.

---

## Phase 6 — Feature Store & Materialized Read Models

**هدف:** تولید و نگهداری Featureهای مشترک و خروجی‌های آماده.

### Scope
1. Feature registry با definition، owner، units، version، freshness و partition key.
2. reusable feature computation.
3. materialized view builder بر اساس consumer/query pattern.
4. snapshot consistency و as-of semantics.
5. partitioning و compaction.
6. selective recomputation.
7. feature lineage و quality.
8. read-only consumer contracts.
9. schema evolution و backfill.
10. حذف منطق مشترک تکراری از Frontend.

### نمونه Featureها
- price returns، volatility، volume averages.
- instrument reference features.
- ownership/holder concentration features.
- investor activity features.
- sector membership features.

این موارد نمونه‌اند؛ فرمول نهایی هر Feature در ماژول دامنه مالک تعریف و تست می‌شود.

### Deliverables
- feature registry
- feature storage layout
- materialized view registry
- consumer schemas
- build/rebuild commands
- freshness and quality metadata

### Tests
- deterministic feature output.
- partition rebuild.
- استفاده دو consumer از یک Feature.
- version change.
- stale output detection.
- عدم محاسبه تکراری برای fingerprint یکسان.
- storage compaction و read performance.

### Acceptance Gate
Feature مشترک فقط یک تعریف و یک owner داشته باشد؛ read modelها از نسخه معتبر Featureها ساخته شوند؛ هر خروجی قابل بازسازی و ردیابی باشد.

---

## Phase 7 — Release Builder, Manifest & Atomic Publishing

**هدف:** انتشار مجموعه داده آماده بدون وضعیت نیمه‌کاره.

### Scope
1. immutable release layout.
2. manifest schema and version.
3. file checksum and size.
4. release completeness/consistency groups.
5. quality gate و freshness gate.
6. atomic current pointer update.
7. rollback to previous release.
8. retention و garbage collection policy.
9. public/private dataset separation.
10. CDN-compatible paths and compression.

### Deliverables
- release builder
- manifest schema
- publisher
- rollback command
- release audit log
- publication runbook

### Tests
- partial build failure.
- checksum mismatch.
- manifest mismatch.
- failed quality gate.
- atomic pointer switch.
- rollback.
- stale release.
- concurrent publisher lock.
- public/private leakage test.

### Acceptance Gate
Release ناقص current نشود؛ انتشار قابل rollback باشد؛ تمام فایل‌ها hash و lineage داشته باشند؛ داده خصوصی از public release جدا باشد.

---

## Phase 8 — Read API, CDN & Frontend Data Access Contract

**هدف:** تحویل سریع و امن داده آماده به سایت.

### Scope
1. API read endpoints versioned.
2. authentication/authorization طبق سرویس‌های موجود.
3. public static dataset delivery.
4. private user-scoped API.
5. ETag/If-None-Match، compression و cache headers.
6. pagination، filtering و response limits.
7. lazy loading و chunking.
8. API freshness and release metadata.
9. error/stale fallback behavior.
10. shared frontend data client؛ بدون raw source parsing.

### Deliverables
- OpenAPI specification
- API contract tests
- shared frontend data client
- cache policy matrix
- migration guide for consumers

### Tests
- دسترسی private بدون احراز هویت.
- جداسازی داده کاربران.
- cache key isolation.
- ETag/304.
- pagination correctness.
- large response limits.
- API load test.
- frontend network contract.
- بررسی bundle برای حذف workbook parser از مسیرهای Production page.

### Acceptance Gate
درخواست کاربر محاسبه سنگین راه‌اندازی نکند؛ تمام APIها contract و Auth مشخص داشته باشند؛ public/private cache policy درست باشد.

---

## Phase 9 — Incremental Migration of Existing Tloomberg Modules

**هدف:** انتقال تدریجی ماژول‌ها بدون شکستن رفتار فعلی.

### ترتیب مهاجرت پیشنهادی (با تأیید Phase 0)
1. Reference/Instrument datasets.
2. Market overview و price/volume features.
3. Ownership و shareholder read models.
4. Investor Network.
5. Sector Indices.
6. Screener.
7. Portfolio read models.
8. Analytics dashboards.

### روش هر ماژول
1. ثبت baseline خروجی فعلی.
2. تعیین owner و contract.
3. انتقال محاسبه به backend/domain pipeline.
4. تولید خروجی جدید.
5. Shadow mode و diff report.
6. بررسی اختلاف‌های معنایی و عددی.
7. پذیرش توسط owner.
8. فعال‌سازی consumer جدید با feature flag.
9. تست rollback.
10. حذف منطق تکراری قدیمی فقط پس از تأیید.

### قواعد خاص
- Investor Network مستقل از Sector Index بماند و فقط data contract مشترک مصرف کند.
- Investor Network از قواعد هویت تأییدشده استفاده کند؛ هم‌مالکیتی به‌تنهایی اثبات هماهنگی/خرید مشترک نیست.
- نبود disclosure فروش قطعی نیست.
- فرمول و methodology شاخص فقط در Sector Index domain بماند.
- Portfolio data خصوصی است و نباید در public materialization قرار گیرد.
- Identity کاربران با Investor Identity بازار مخلوط نشود.

### Tests
- golden dataset regression.
- old/new shadow comparison.
- API compatibility.
- feature flag and rollback.
- permission/entitlement regression.
- عدم محاسبه سنگین ناخواسته در Frontend.
- module-specific E2E.

### Acceptance Gate
هر ماژول جداگانه sign-off شود؛ خروجی و مجوزها تأیید شوند؛ هیچ ماژول قدیمی پیش از rollback-ready شدن خاموش نشود.

---

## Phase 10 — Scheduling, Priorities & Operational Automation

**هدف:** اجرای خودکار و اولویت‌دار Pipeline.

### Scope
1. scheduled، event-based و manual triggers.
2. market-session aware schedule.
3. job priorities and quotas.
4. queue جدا برای کارهای latency-sensitive و historical.
5. backpressure و concurrency control.
6. pause/resume per source/dataset.
7. retry policy بر اساس نوع خطا.
8. maintenance windows.
9. operator controls and audit log.
10. scheduler HA/leader lock در صورت اجرای چند instance.

### Priority classes
- P0: سلامت سرویس، امنیت و recovery حیاتی.
- P1: داده جاری بازار و داده روزانه ضروری.
- P2: مالکیت و به‌روزرسانی سهام‌داران.
- P3: analytics و materialization.
- P4: historical backfill و full rebuild.

اولویت باید قابل تنظیم باشد و نباید باعث starvation دائمی Jobهای کم‌اولویت شود.

### Tests
- scheduler restart.
- duplicate trigger.
- market holiday/session.
- high-priority job under backfill load.
- pause/resume.
- concurrent scheduler instances.
- backpressure.
- manual override audit.

### Acceptance Gate
مسیر عادی از ورود داده تا انتشار خودکار باشد؛ عملیات دستی امن و قابل ردیابی باشد؛ backfill پردازش حیاتی روز را مختل نکند.

---

## Phase 11 — Observability, Data Quality Operations & Admin Console

**هدف:** تشخیص وضعیت سامانه بدون SSH و بررسی دستی Logها.

### Metrics
- ingestion files discovered/accepted/rejected.
- bytes and rows processed.
- jobs pending/running/succeeded/failed/dead-letter.
- queue wait and processing duration.
- retry count and lease loss.
- worker CPU/RAM.
- database connections, query latency and lock waits.
- feature freshness and materialization age.
- release build duration/status.
- API p50/p95/p99، error rate و cache hit ratio.
- data quality scores and rejected records.

### Admin capabilities
- مشاهده منابع و نسخه فایل‌ها.
- مشاهده وضعیت Job و خطا.
- retry/cancel/replay با permission.
- مشاهده dependency impact پیش از Rebuild.
- trigger rebuild محدود.
- مشاهده Releaseها و rollback.
- مشاهده freshness و quality.
- audit log عملیات حساس.

### Tests
- metrics correctness.
- alert routing.
- redaction of secrets/PII in logs.
- dashboard permissions.
- alert for stale critical data.
- alert for disk/database/worker pressure.
- trace correlation from ingestion to publish.

### Acceptance Gate
مدیر بتواند سلامت و تازگی داده را بفهمد؛ عملیات مخرب audit و authorization داشته باشند؛ secrets و داده خصوصی در log/metrics افشا نشوند.

---

## Phase 12 — Security, Backup, Disaster Recovery & Production Hardening

**هدف:** آماده‌سازی Production با بازیابی آزموده‌شده.

### Scope
1. least-privilege database roles.
2. private network and secret management.
3. container hardening.
4. TLS and trusted hosts/origins.
5. raw upload validation and content policy.
6. data retention and deletion obligations.
7. encrypted off-host backups.
8. PostgreSQL backup and restore.
9. object storage versioning/replication.
10. تعریف RPO/RTO.
11. disaster recovery runbook.
12. rollback and release recovery drills.

### Tests
- restore در محیط ایزوله.
- از دست رفتن Worker node.
- از دست رفتن current pointer.
- database recovery scenario.
- object missing/corrupt.
- secret rotation.
- authorization and tenant isolation.
- backup integrity.
- اندازه‌گیری RPO/RTO.

### Acceptance Gate
Backup فقط به‌دلیل ساخته‌شدن معتبر نیست؛ restore واقعی باید موفق باشد. RPO/RTO و runbook باید تأیید شوند.

---

## Phase 13 — Capacity, Performance & Scale Validation

**هدف:** اثبات ظرفیت و عملکرد با workload واقع‌بینانه.

### Test matrix
- curated correctness fixture.
- ۴۷ فایل اکسل تأییدشده Investor Network.
- workload معادل ۱۲۰۰ فایل (فایل واقعی مجاز یا داده تولیدشده با توزیع اندازه/ردیف واقع‌بینانه).
- unchanged re-ingestion.
- ورود افزایشی ۱۰ فایل.
- تغییر فایل تاریخی.
- اصلاح یک identity mapping.
- algorithm/schema version bump.
- worker crash and recovery.
- concurrent API users.
- cache cold/warm.
- large investor graph pagination/chunking.
- concurrent ingestion and market-critical jobs.

### Performance dimensions
- wall-clock ingestion time.
- parsing throughput (rows/sec and MB/sec).
- peak RSS per worker and total.
- database write throughput and lock contention.
- queue wait time.
- recomputation ratio (recomputed nodes / affected nodes).
- release generation and publish duration.
- artifact sizes and compression ratio.
- API p50/p95/p99 and error rate.
- CDN/cache hit ratio.
- recovery time and data loss.

### Acceptance Gate
- baseline و target مستند باشد.
- برای source بدون تغییر، full reprocessing رخ ندهد.
- incremental recomputation با dependency tests اثبات شود.
- API request محاسبه سنگین شروع نکند.
- رکورد canonical گم یا duplicate نشود.
- release integrity و rollback اثبات شود.
- resource limits و concurrency بر اساس اندازه‌گیری تنظیم شوند.
- bottleneckها و capacity plan بعدی ثبت شوند.

---

# ۶. استانداردهای مشترک مهندسی

## ۶.۱ راهبرد تست

هر تغییر بر اساس دامنه اثر باید تست مناسب داشته باشد:
- Unit
- Contract/schema
- Integration
- Database migration
- Idempotency
- Concurrency
- Crash recovery
- Dependency/invalidation
- Replay/Point-in-Time
- Data quality
- Security/authorization
- End-to-end
- Performance/load

برای هر تست، fixture، command، تعداد تست، نتیجه و محیط اجرا در PR ذکر شود. از تست کل دیتاست حجیم بدون ضرورت و تأیید خودداری شود.

## ۶.۲ Definition of Done

یک فاز یا PR فقط وقتی Done است که:
- Scope و Out of Scope رعایت شده باشد.
- تست‌های مرتبط اجرا و نتیجه واقعی گزارش شده باشد.
- Regression ماژول‌های مرتبط پاس شده باشد.
- Migrationها forward و rollback plan داشته باشند.
- مستندات و ADRها به‌روز باشند.
- Metrics/logging لازم وجود داشته باشد.
- امنیت و مجوزها بررسی شده باشند.
- مصرف RAM/CPU و زمان اجرا بررسی شده باشد.
- Acceptance Gate تأیید شده باشد.
- هیچ تغییر خارج از branch مجاز وارد نشده باشد.

## ۶.۳ Architecture Decision Records

برای هر تصمیم مهم ADR مستقل ثبت شود:
- انتخاب Queue و زمان مهاجرت به Broker.
- انتخاب Object Storage.
- ownership و مرز دیتابیس‌ها.
- schema/versioning policy.
- dependency partitioning.
- release consistency model.
- cache policy.
- data retention.
- استخراج یک جزء به Microservice.

هر ADR شامل Context، Decision، Alternatives، Consequences، Migration و Status باشد.

## ۶.۴ ممنوعیت‌های صریح

- محاسبه کامل dataset در Browser.
- خواندن Excel در page load.
- استفاده از Cache به‌عنوان جایگزین correctness و versioning.
- query مستقیم به دیتابیس خصوصی سرویس دیگر بدون قرارداد.
- ایجاد جدول duplicate برای داده دارای owner مشخص.
- ادعای exactly-once در کل سیستم.
- overwrite کردن Raw Data.
- انتشار output بدون manifest و checksum.
- invalidation کل سیستم به‌خاطر تغییر کوچک، مگر dependency analysis آن را اثبات کند.
- افزودن Kafka/Kubernetes/Redis صرفاً به‌خاطر مد روز.
- تغییر هم‌زمان چند دامنه بدون تست مستقل و rollback.
- حذف تست یا کاهش fixture coverage برای سبز نشان دادن CI.

---

# ۷. ترتیب تحویل اولیه

1. Phase 0: Audit — بدون تغییر Production.
2. Phase 1: Contracts — توافق روی داده و مالکیت.
3. Phase 2: Ingestion — ثبت و آرشیو ورودی.
4. Phase 3: Workers/Recovery — اجرای پایدار.
5. Phase 4: Normalization/Quality — داده استاندارد.
6. Phase 5: Dependencies — محاسبه افزایشی.
7. Phase 6: Feature/Materialized — خروجی‌های آماده.
8. Phase 7: Publishing — Release اتمیک.
9. Phase 8: API/Frontend contract.
10. Phase 9: مهاجرت ماژول‌ها یکی‌یکی.
11. Phase 10: Scheduling.
12. Phase 11: Admin/Monitoring.
13. Phase 12: Security/DR.
14. Phase 13: Scale acceptance.

این ترتیب فقط با ADR و ثبت علت قابل تغییر است. فازهای بعدی نباید برای دور زدن dependency فازهای قبلی شروع شوند.

# ۸. وضعیت اجرای فازها

فایل docs/data-platform/IMPLEMENTATION_STATUS.md باید در طول پروژه نگهداری شود. برای هر فاز:
- status: NOT_STARTED | IN_PROGRESS | BLOCKED | IN_REVIEW | ACCEPTED
- owner
- start/update date
- scope completed
- open risks
- tests executed and results
- artifacts/PR links
- acceptance approver

Status فقط بر اساس وجود کد به ACCEPTED تغییر نکند.

# ۹. نتیجه معماری نهایی

پس از تکمیل پروژه:
- منابع داده از طریق Adapterهای ثبت‌شده وارد می‌شوند.
- فایل خام immutable و قابل ردیابی نگهداری می‌شود.
- داده به شکل استاندارد و تحت مالکیت Domain Serviceها ذخیره می‌شود.
- پردازش‌ها در Workerهای پس‌زمینه و با Jobهای idempotent اجرا می‌شوند.
- Dependency Graph مشخص می‌کند چه چیزی باید دوباره محاسبه شود.
- Featureها و Materialized Viewها فقط در صورت نیاز محاسبه می‌شوند.
- Release کامل و نسخه‌دار تولید و اتمیک منتشر می‌شود.
- API/CDN داده آماده را تحویل می‌دهد.
- Frontend فقط دریافت، فیلتر، صفحه‌بندی و نمایش انجام می‌دهد.
- آخرین Release معتبر در زمان اختلال قابل استفاده می‌ماند.
- مدیر سیستم وضعیت، کیفیت، تازگی، خطاها و ظرفیت را مشاهده و کنترل می‌کند.

**این سند مرجع اصلی معماری و اجرای Central Data Platform در شاخه Data_Pipeline است. هر تغییر آینده باید با آن سازگار باشد یا از طریق ADR مصوب، این سند را به‌روزرسانی کند.**
