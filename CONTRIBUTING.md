# Contributing

[English](#english) · [فارسی](#فارسی)

## English

Thanks for helping! Bug reports, translations, docs and code are all welcome.

1. Open an issue first for larger changes so we can agree on the approach.
2. Fork, create a branch, keep the change focused.
3. Test on a disposable Ubuntu 22.04/24.04 server or VM with `sudo ./install.sh`.
4. Run a quick check: `python3 -m pyflakes panel smart_router` and `bash -n install.sh scripts/*.sh`.
5. Open a pull request describing what changed and how you tested it.

Guidelines:

- **Never commit real data**: phone numbers, SIP passwords, API keys, domains, IPs,
  recordings or databases. Use `21xxxxxxxx`, `0912xxxxxxx`, `voip.example.com`.
- Everything deployment-specific belongs in `/etc/zivoip/zivoip.env`, not in code.
- Generated Asterisk files are written only by the panel / Smart Router.
- Documentation is bilingual: English first, then Persian.

---

<div dir="rtl">

## فارسی

از مشارکت شما ممنونیم! گزارش باگ، ترجمه، مستندات و کد پذیرفته می‌شود.

۱. برای تغییرات بزرگ اول یک Issue باز کنید تا درباره روش توافق کنیم.
۲. Fork کنید، یک branch بسازید و تغییر را متمرکز نگه دارید.
۳. روی یک سرور یا VM آزمایشی Ubuntu 22.04/24.04 با `sudo ./install.sh` تست کنید.
۴. بررسی سریع: `python3 -m pyflakes panel smart_router` و `bash -n install.sh scripts/*.sh`.
۵. Pull Request باز کنید و بنویسید چه چیزی تغییر کرده و چطور تست شده است.

نکته‌ها:

- **هرگز داده واقعی commit نکنید**: شماره تلفن، رمز SIP، کلید API، دامنه، IP، فایل ضبط یا دیتابیس. از نمونه‌هایی مثل `21xxxxxxxx`، `0912xxxxxxx` و `voip.example.com` استفاده کنید.
- هر تنظیم مخصوص سرور باید در `/etc/zivoip/zivoip.env` باشد، نه در کد.
- مستندات دوزبانه است: اول انگلیسی، بعد فارسی.

</div>
