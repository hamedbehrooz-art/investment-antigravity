# استاندارد Git و GitHub (Repository Governance)

این پروژه در یک ریپازیتوری **Private** روی GitHub نگهداری می‌شود و رعایت استانداردهای زیر برای تمام تغییرات الزامی است.

## ۱. سیاست شاخه‌بندی (Branching Strategy)
- `main`: شاخه پایدار و تاییدشده توسط کنترل‌گر (Controller).
- `phase/<id>-<slug>`: شاخه توسعه هر فاز (مثلاً `phase/0-pm-hub` یا `phase/1-database-schema`).
- `feat/<task-id>-<slug>`: شاخه قابلیت‌های مستقل مرتبط با شناسه تسک در Tracker (مثلاً `feat/T-101-codal-schema`).
- `fix/<task-id>-<slug>`: شاخه رفع خطا.

## ۲. استاندارد پیام کامیت (Conventional Commits)
قالب پیام کامیت:
`<type>(<scope>): <summary>`

انواع مجاز:
- `feat`: افزودن قابلیت جدید
- `fix`: رفع باگ
- `docs`: مستندسازی
- `refactor`: بازآرایی کد بدون تغییر رفتار
- `test`: افزودن یا اصلاح تست‌ها
- `chore`: تنظیمات، ساختار و نگهداری پروژه

مثال:
- `feat(pm-hub): build interactive flowchart, workflow, and prioritized tracker`
- `docs(governance): add permanent project rules in AGENTS.md`

## ۳. امنیت و کنترل‌های الزامی پیش از Push
- هرگز فایل `.env`، رمز عبور، توکن، کوکی نشست (Session Cookie) یا اطلاعات کارگزاری در Git ثبت نشود.
- پیش از ادغام تغییرات هر فاز در `main`، اجرای تست‌های خودکار Python و تایید کنترل‌گر الزامی است.
- ریپازیتوری GitHub باید همواره در وضعیت **Private** باقی بماند.
