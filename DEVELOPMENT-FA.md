# معماری و نگهداری

## اجزا

| مسیر | مسئولیت |
|---|---|
| setup.sh | نصب محیط اختصاصی با uv، فایل شمارش توکن، الگوی تنظیمات و میان‌بر |
| install.py و downloads.json | دریافت قطعه‌ای، بررسی SHA-256، استخراج llama.cpp و نصب مدل‌ها |
| models.ini | نگاشت نام مدل به فایل محلی در سرویس و راه‌انداز ai |
| up.sh و down.sh | سرویس موقت systemd کاربر با CPU یا Vulkan و یک مدل همزمان |
| status.sh و check.sh | گزارش حجم و آزمایش پاسخ دو مدل اصلی |
| ask و agents/ | ارسال سؤال مستقل همراه با پروفایل و متن فایل‌ها |
| ai و local_aider.py | اجرای Aider با API محلی، تاریخچهٔ جدا برای هر مسیر و کنترل تنظیمات |
| project_review.py و test_project_review.py | تأیید تفاوت‌ها، ثبت گزارش و آزمون‌های حالت پروژه |
| finish-install.sh و queue-extras.sh | هماهنگی نصب‌های پس‌زمینهٔ قدیمی، مستقل از setup.sh |
| project_memory.py و test_project_memory.py | خلاصهٔ محلی هر پوشه و شاخه، کنترل تغییر فایل‌ها و آزمون‌های حافظه |
| project_work.py و project_tools.py | پیگیری کارها، تشخیص شاخه، بازگردانی با بررسی محتوای فایل و دستورهای تعاملی |
| project_search.py و embedding.json | رتبه‌بندی معنایی و واژه‌ای کد و کش بردارهای E5 |
| project_agents.py | برنامه‌ریز، بازبین، طراح تست و جمع‌بندی از طریق سرور محلی |
| project_sandbox.py | اجرای تست روی کپی موقت با Bubblewrap |
| project_runtime.py و vulkan.json | انتخاب مدل و پروفایل، عیب‌یابی و مشخصات موتور اختیاری |
| project_cycle.py | کنترل اصلاح، تکرار محدود تست، وضعیت خروج و بازگردانی همان درخواست |
| project_context.py | فشرده‌سازی سابقه در حافظه و آمار توکن هر درخواست |
| test_release.py | شبیه‌سازی خطای نوشتن، تغییر همزمان، شکست تست و بررسی مسیرهای نسخهٔ ۱ |
| test_project_tools.py | آزمون بدون مدل برای ابزارها و کنترل خطاها |
| bundle.sh | ساخت بستهٔ انتقال از نسخهٔ کامیت‌شده و وابستگی‌های محلی |

درخواست‌های مرورگر، ask و ai به llama-server می‌رسند. فقط ai با Aider فایل‌ها را ویرایش می‌کند. تنظیمات پیش‌فرض سرویس ۱۶۳۸۴ توکن، ده رشتهٔ CPU و یک درخواست همزمان است. آدرس API در up.sh، ask، ai، local_aider.py و check.sh مشترک است. تغییر پورت باید در همهٔ این فایل‌ها هماهنگ شود.

نسخهٔ فعلی از llama.cpp b13548 و Aider 0.86.2 استفاده می‌کند. راه‌انداز برای جلوگیری از بارگیری خودکار تنظیمات پروژه از توابع داخلی Aider استفاده می‌کند. هنگام ارتقا اتصال محلی، حالت پرسش و ویرایش را دوباره آزمایش کنید. اتصال cmd_run به run_cmd در aider.commands را با یک تست تغییر در کپی موقت کنترل کنید. دستورهای جدید در [راهنمای کار با پروژه](WORKFLOW-FA.md) آمده‌اند. محدودیت سوکت پایتون جایگزین جداسازی فرایندهای سیستم‌عامل نیست.

## حافظهٔ پروژه

فقط در حالت `--project` و در نبود `--no-memory`، ماژول project_memory خلاصه را به اطلاعات مرجع فقط‌خواندنی Aider اضافه می‌کند. خروجی مدل در ثبت نتیجهٔ ویرایش و تست دخالتی ندارد. ویرایش از project_review و وضعیت تست از cmd_test نسخهٔ ثابت Aider یا کد خروج run_cmd در چرخهٔ اصلاح می‌آید. خلاصه با برش متن، حذف قطعه‌کدهای حصاردار و نگهداری تعداد محدودی رویداد ساخته می‌شود. مدل اضافه‌ای اجرا نمی‌شود.

مسیر ذخیره `.cache/ai-history/<path-hash>/memory-<branch-hash>.json` است. در حالت detached HEAD شناسهٔ کامیت بخشی از کلید است. هر نوشتن با قفل کوتاه و جایگزینی فایل موقت انجام می‌شود. هنگام ارتقای Aider، مسیرهای run_one، get_read_only_files_content و cmd_test را با دو اجرای جدا و یک تست ناموفق بررسی کنید.

## آزمون

```bash
./verify.sh
./check.sh
```

فرمان اول بدون دانلود و بدون نیاز به مدل اجرا می‌شود. فرمان دوم سرور را روشن می‌کند. برای ارزیابی، پاسخ «تهران» و پیچیدگی O(log n) را بررسی کنید. برای آزمایش ویرایش در مسیر موقت، پس از نصب ai این مثال را اجرا کنید.

```bash
demo=$(mktemp -d)
cd "$demo" || exit 1
echo 'int add(int a, int b) { return a - b; }' > add.cpp
echo 'int add(int,int); int main(){return add(4,3)==7 ? 0 : 1;}' > test.cpp
ai . --sandbox --auto-fix 1 --test 'g++ add.cpp test.cpp -o check && ./check' -p 'Fix add using addition.' add.cpp
g++ add.cpp test.cpp -o check && ./check && echo OK
```

## پیش از انتشار

```bash
git status --short
git diff --cached --stat
git ls-files
./verify.sh
```

فقط کد و مستندات، پروفایل‌های عمومی، الگوها، فهرست وابستگی‌ها و دادهٔ دانلود را منتشر کنید. تغییرات محلی و تنظیمات کاربر را بازبینی کنید. هیچ فایل مدل، آرشیو نصب یا تاریخچهٔ گفتگو نباید در تاریخچهٔ Git باشد. بعد از ایجاد مخزن خالی در GitHub، نشانی واقعی آن را جایگزین کنید و فقط در زمان انتشار اجرا کنید.

```bash
git remote add origin https://github.com/OWNER/REPOSITORY.git
git push -u origin main
```

## ساخت و تست رابط گرافیکی

برنامهٔ Qt با زبان C++17 در desktop قرار دارد. `desktop_io.py` کانال رویدادهای JSON را از خروجی عادی موتور جدا می‌کند. هر پنجرهٔ تأیید یک شناسهٔ یک‌بارمصرف دارد. تأیید ناقص یا پاسخ متعلق به پنجرهٔ دیگر رد می‌شود.

برای ساخت بستهٔ لینوکس amd64 به نصب کامل سورس با `./setup.sh`، کش uv همان پروژه، `./install.py --vulkan` و [AppImageTool](https://github.com/AppImage/appimagetool/releases) در PATH نیاز دارید. در اوبونتو با ابزارهای زیر ساخت را انجام دهید.

```bash
sudo apt install cmake g++ qtbase5-dev qtwayland5 dpkg-dev desktop-file-utils squashfs-tools zstd
UV_CACHE_DIR="$PWD/.cache/uv" uv python install --no-bin --install-dir "$PWD/.cache/python" 3.12
./verify.sh
./packaging/build.sh
./packaging/test.sh
```

اسکریپت ساخت، Python مدیریت‌شده و نصب تمیز وابستگی‌های ثابت را از کش آماده می‌کند. فقط کد مشخص، پروفایل‌ها، مستندات، آرشیوهای موتور و شمارندهٔ توکن به بسته می‌روند. AppImage کتابخانه‌های Qt و اطلاعیه‌های مجوز آن‌ها را هم دارد. نتیجه در `dist/desktop` است. اسکریپت تست هر دو فرمت را با HOME و محل تنظیمات موقت اجرا می‌کند و بدون نصب سراسری سازگاری راه‌اندازی آفلاین را می‌سنجد.
