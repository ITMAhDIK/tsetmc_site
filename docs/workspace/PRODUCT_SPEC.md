# Pro Workspace — Product Specification

## Information architecture

### 1. واچ‌لیست
- Workspace dropdown to switch between personal named lists.
- Each row: symbol/name, last price, daily %, volume/value, industry, alert badges, last update and note.
- Fast actions: remove, move list, pin, add note, configure alert and open stock.
- Filters: positive/negative day, sector, active alerts, pinned, stale quote.
- Sort: manual, daily %, traded value, volume, market cap, name, latest change.
- Bulk actions: move, remove, add tag, export.
- Empty state offers symbol search and suggested starter lists, but never creates demo data.

### 2. پورتفوی من
Tabs:
- نمای کلی: followed companies/investors counts, aggregate observed value, value change since previous disclosed snapshot, portfolio coverage, latest updates.
- اشخاص و شرکت‌ها: searchable followed entities, filters, folders/tags, notes, type badges, last disclosure date and alert count.
- روابط: evidence-based graph; selecting an edge opens the underlying company and dates.
- تغییرات: chronological disclosure/activity feed grouped by entity and source date.
- آلارم‌ها: active rules, paused rules, recent triggers and delivery status.

Summary cards must not imply that aggregate tracked investor value is the user's personal wealth. Label it "ارزش مشاهده‌شدهٔ پرتفوی سرمایه‌گذاران دنبال‌شده" and show that entity portfolios may overlap; therefore summing them can double-count the same underlying company/security exposure.

### 3. Star affordance
- Small accessible star beside every resolved shareholder row; filled if followed, outline if not.
- Clicking immediately follows/unfollows using exact backend key and updates optimistically with rollback on failure.
- If row is unresolved or lacks a valid stable key, disable action and explain that source identity is not resolved.
- Company rows use canonical instrument key, not ticker text alone.
- Add a "پورتفوی من" action on investor/company detail headers.

### 4. Dossier drilldown
- Overview header: official name snapshot + stable source identifier + resolution basis + last refresh.
- KPI strip: observed value, positions, value coverage, largest stake; all values carry an as-of date.
- Holdings table: instrument, shares, ownership %, price date, value Rial, change vs prior disclosure, confidence/status.
- Chart: observed disclosed value over time with gaps visible.
- Sector allocation and top holdings.
- Disclosure timeline and event explanations.
- Network panel: co-held companies and followed related investors, with evidence links.

### 5. Alert builder
Plain-language presets first; advanced conditions second.
Examples:
- "وقتی درصد مالکیت این سرمایه‌گذار در هر نماد بیش از ۰٫۵ واحد درصد تغییر کرد"
- "وقتی ارزش پرتفوی افشاشده بیش از ۱۰٪ تغییر کرد"
- "وقتی این سرمایه‌گذار سهامدار جدید یک شرکت شد"
- "وقتی دو شناسهٔ دنبال‌شده در یک شرکت هم‌زمان دیده شدند"
- "وقتی قیمت نماد به بالای ۱٬۰۰۰ ریال رسید"
Controls: threshold, direction, observation window, cooldown, active period, in-app/email/SMS, quiet hours, minimum data freshness.

## Aggregate metrics and caveats
- Company followed: show market cap as a company fact, not investor holding value.
- Investor followed: show observed value using Portfolio API.
- Combined dashboard total is a convenience sum across followed investors only, explicitly warning that the same securities and ownership chains may overlap; provide a non-additive unique-underlying-exposure view only when a defensible methodology is available.
- Never infer cash balance, cost basis, realized/unrealized P&L or beneficial ownership from shareholder snapshots.
- Show "دادهٔ کافی نیست" rather than deriving false zeroes.
