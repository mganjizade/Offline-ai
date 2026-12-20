# وضعیت NPU در نسخهٔ ۱٫۱

در این نسخه سرویس اصلی فایل‌های GGUF را با CPU یا Vulkan اجرا می‌کند. `ai doctor` در صورت مشاهدهٔ درایور amdxdna، تشخیص NPU و سقف حافظهٔ قفل‌شدنی فرایند را هم گزارش می‌دهد. تشخیص سخت‌افزار به معنی اجرای مدل روی آن نیست.

## بررسی بدون تغییر سیستم

```bash
ai doctor
ls -l /dev/accel/
readlink -f /sys/class/accel/accel0/device/driver
cat /sys/class/accel/accel0/device/fw_version
ulimit -Sl
ulimit -Hl
systemctl --user show --property=DefaultLimitMEMLOCK
```

در ترمینال Bash مقادیر `ulimit` بالا بر حسب کیبی‌بایت هستند. اگر FastFlowLM از قبل نصب شده است، تشخیص جداگانه را با این دستور انجام دهید.

```bash
flm validate --json
```

## نتیجهٔ آزمایش روی Ryzen AI 9 HX 370

در اوبونتوی ۲۶٫۰۴، درایور amdxdna و دستگاه هشت‌ستونی با firmware نسخهٔ ۱٫۱٫۲٫۶۴ شناسایی شدند. موتورهای llama.cpp همراه برنامه دستگاه NPU را در خروجی `--list-devices` ارائه نکردند. برای آزمایش مستقل از FastFlowLM نسخهٔ ۱٫۰٫۱۶ و XRT استفاده شد. فایل‌های مدل آزمایشی Qwen3 0.6B مخصوص NPU با `flm check` بررسی شدند.

هنگام بارگذاری، سقف قفل حافظه ۸ مگابایت بود و موتور برای اجرای آزمایشی با زمینهٔ ۲۰۴۸ توکن حدود ۱۱۷۵ مگابایت درخواست کرد. `memlock_ok` و `ready` هر دو نادرست بودند و تخصیص حافظه شکست خورد. این آزمایش پاسخ مدل روی NPU را تأیید نکرد. تنظیمات سیستم تغییر نکرده‌اند. سرویس اصلی روی Radeon 890M از Vulkan استفاده می‌کند.

## برای آزمایش روی سیستم سازگار

سازگاری درایور، firmware، XRT و توزیع لینوکس را بر اساس [راهنمای لینوکس FastFlowLM](https://github.com/ROCm/FastFlowLM/blob/main/docs/linux-getting-started.md) و [نسخه‌های رسمی موتور](https://github.com/ROCm/FastFlowLM/releases) بررسی کنید. در صورت نامناسب بودن سقف سخت حافظه، رفع آن به تنظیمات مدیر سیستم برای همان سرویس نیاز دارد. تا قبل از آماده بودن محیط، از مسیر عادی CPU یا GPU استفاده کنید.

دستورهای زیر برای FastFlowLM مستقل هستند. مرحلهٔ دریافت به اینترنت و حدود ۷۰۰ مگابایت فضا نیاز دارد. این مدل با وزن GGUF موجود در پوشهٔ models تفاوت دارد.

```bash
flm pull qwen3:0.6b --dry-run
flm pull qwen3:0.6b
flm check qwen3:0.6b
flm validate --json
```

پس از تأیید آماده بودن دستگاه می‌توان با `flm run qwen3:0.6b --ctx-len 2048` اجرا را جداگانه سنجید. FastFlowLM و مدل آن داخل بسته‌های نصب پروژه قرار ندارند.
