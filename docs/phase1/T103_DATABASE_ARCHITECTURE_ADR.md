# سند تصمیم معماری دیتابیس — قلب سیستم (`T-103` ADR)

- **شناسه تسک:** `T-103`
- **وضعیت:** پیشنهاد معماری مبتنی بر بنچمارک و محاسبات Python — در انتظار تایید کنترل‌گر
- **اسکریپت محاسبات و بنچمارک:** [db_sizing_analysis.py](file:///c:/projects/investment-antigravity/scripts/db_sizing_analysis.py)

---

## ۱. وضعیت واقعی محیط فعلی سیستم

بررسی مستقیم سیستم شما نشان داد:
- `PostgreSQL (psql)` و `Docker` روی سیستم نصب **نیستند**.
- ابزارهای زیر هم‌اکنون در محیط `Python 3.14.6` شما **نصب و آماده اجرا** هستند:
  - `sqlite3` (کتابخانه استاندارد Python)
  - `duckdb 2.0.0` (موتور تحلیلی ستونی OLAP)
  - `pyarrow 26.0.1` (ذخیره‌سازی فشرده ستونی Parquet)
  - `pandas 3.1.1`، `numpy 2.5.4`، `jdatetime 6.1.1`

---

## ۲. نتایج بنچمارک واقعی روی سیستم شما (اجرای Python)

آزمون واقعی روی `100,000` ردیف داده معاملاتی (`100` نماد × `1,000` روز معاملاتی) با اسکریپت [db_sizing_analysis.py](file:///c:/projects/investment-antigravity/scripts/db_sizing_analysis.py):

| موتور ذخیره‌سازی | حجم دیسک (`MB`) | بایت به ازای هر ردیف | زمان نوشتن (`ms`) | زمان کوئری تحلیلی (`ms`) |
| :--- | :---: | :---: | :---: | :---: |
| **SQLite (با ایندکس)** | `4.035` | `42.31` | `383.92` | `52.40` |
| **DuckDB 2.0** | `1.262` | `13.23` | `431.74` | `48.45` |
| **Parquet (ZSTD)** | `0.991` | `10.39` | — | (قابل خواندن مستقیم در DuckDB) |

- **نسبت فشرده‌سازی واقعی Parquet نسبت به SQLite:** **`4.07x`** کمتر روی دیسک.

---

## ۳. مدل‌سازی حجم داده و رشد سیستم (محاسبه Python بر اساس مفروضات شفاف)

*(تذکر: اعداد زیر خروجی محاسبه مستقیم Python بر اساس مفروضات سناریویی جدول زیر و نرخ بایت واقعی اندازه‌گیری‌شده در بخش ۲ هستند و نه آمار ثابت بازار.)*

| سناریو | مفروضات کلیدی (نماد / سال / اسنپ‌شات روزانه) | مجموع ردیف‌ها | حجم تخمینی Pure SQLite (`GB`) | حجم تخمینی Hybrid DuckDB+Parquet (`GB`) |
| :--- | :--- | :---: | :---: | :---: |
| **سناریو A (دیده‌بان متمرکز)** | `120` نماد / `5` سال / فقط روزانه (`0` درون‌روز) | `890,550` | `0.407 GB` | `0.121 GB` |
| **سناریو B (کل بورس و فرابورس ۵ ساله)** | `750` نماد / `5` سال / هر ۵ دقیقه (`42` بار در روز) + کدال + اخبار + Backtest | `44,712,500` | `3.001 GB` | `0.806 GB` |
| **سناریو C (رشد سنگین ۱۰ ساله)** | `1,000` نماد / `10` سال / هر ۱ دقیقه (`210` بار در روز) + اخبار + Backtest | `532,250,000` | `25.928 GB` | `6.645 GB` |

---

## ۴. تصمیم معماری پیشنهادی: Hybrid Local-First Lakehouse (معماری Medallion)

با توجه به وجود **دو نوع بار کاری کاملاً متفاوت** در پروژه (تراکنشی/ریسک/کنترل در برابر سری زمانی/شبیه‌سازی/Backtesting) و نصب نبودن PostgreSQL، بهترین، پایدارترین و مقیاس‌پذیرترین معماری برای این سیستم:

### لایه ۱: موتور تراکنشی OLTP — `SQLite (WAL + Strict FK)` با مسیر ارتقای بدون بازنویسی به `PostgreSQL`
- **مسئولیت:** تمام داده‌های عملیاتی، حیاتی و نیازمند ACID:
  - `symbols` (اطلاعات پایه نمادها، صنعت، شناسه تسا/کدال)
  - `data_sources` و `etl_runs` و `data_quality_issues` (ردیابی کامل خطاها و Missing Data)
  - `portfolio_snapshots` و `cash_balances` (وضعیت سرمایه از مفید)
  - `risk_rules` و `risk_evaluations` (لایه **کاملاً مستقل** مدیریت ریسک و سرمایه)
  - `trade_plans` و `order_execution_log` (برنامه و تاریخچه معاملات)
  - `notification_outbox` (صف پایدار اطلاع‌رسانی Realtime)
  - `audit_log` (تاریخچه حسابرسی تمام تصمیم‌ها)
- **مقیاس‌پذیری (Scalability):** تمام دسترسی‌ها از طریق لایه انتزاعی `Repository / Migration` با SQL استاندارد انجام می‌شود تا در آینده در صورت انتقال سیستم به سرور چندکاربره، تنها لایه OLTP بدون تغییر منطق کسب‌وکار به **`PostgreSQL`** منتقل شود.

### لایه ۲: موتور تحلیلی و سری زمانی OLAP — `DuckDB 2.0 + Parquet (ZSTD)`
- **مسئولیت:** تمام داده‌های حجیم تاریخی، کدال، اخبار و شبیه‌سازی مدل‌ها:
  - `bronze/` (داده‌های خام و دست‌نخورده دریافتی از کدال/TSETMC/ره‌آورد با برچسب زمانی برای بازتولیدپذیری کامل)
  - `silver/` (داده‌های پاک‌سازی‌شده، استانداردشده با تقویم شمسی/میلادی و تعدیل‌شده)
  - `gold/` (ماتریس‌های آماده ارزش‌گذاری ماهانه، امتیاز اخبار/کلان و خروجی‌های Backtesting)
- **طراحی دو-زمانی (Bitemporal / Point-in-Time) برای جلوگیری از Look-Ahead Bias:**
  - هر گزارش کدال هم **تاریخ پایان دوره مالی (`period_end_date`)** و هم **زمان دقیق انتشار روی کدال (`published_at`)** + **شماره پیگیری (`tracing_no`)** + **وضعیت حسابرسی (`is_audited`)** را ذخیره می‌کند تا در شبیه‌سازی‌های فاز ۳، مدل صرفاً از اطلاعاتی استفاده کند که در آن تاریخ واقعاً منتشر شده بوده‌اند.

---

## ۵. نقشه موجودیت‌های کلیدی دیتابیس (Logical ERD)

```mermaid
erDiagram
    SYMBOLS ||--o{ DAILY_OHLCV : has
    SYMBOLS ||--o{ CODAL_MONTHLY_REPORTS : publishes
    SYMBOLS ||--o{ FINANCIAL_STATEMENTS : publishes
    SYMBOLS ||--o{ VALUATION_RUNS : evaluated_by
    SYMBOLS ||--o{ NEWS_SYMBOL_LINKS : impacted_by
    NEWS_EVENTS ||--o{ NEWS_SYMBOL_LINKS : tags
    MACRO_INDICATORS ||--o{ VALUATION_RUNS : adjusts
    VALUATION_RUNS ||--o{ TRADE_PLANS : proposes
    PORTFOLIO_SNAPSHOTS ||--o{ RISK_EVALUATIONS : constrains
    RISK_RULES ||--o{ RISK_EVALUATIONS : enforces
    TRADE_PLANS ||--|| RISK_EVALUATIONS : vetted_by
    TRADE_PLANS ||--o{ ORDER_EXECUTION_LOG : executes
    ORDER_EXECUTION_LOG ||--o{ NOTIFICATION_OUTBOX : triggers
    ETL_RUNS ||--o{ DATA_QUALITY_ISSUES : reports
```
