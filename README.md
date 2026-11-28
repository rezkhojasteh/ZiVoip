# ZiVoip

**Open-source cloud PBX panel for Asterisk, prepared for the Asiatech cloud fixed-line service (تلفن ثابت ابری آسیاتک).**

[English](#english) · [فارسی](#فارسی)

---

## English

ZiVoip turns one Ubuntu server into a multi-tenant cloud phone system. Each customer
line (a DID from your SIP provider) becomes an account with its own web panel, IVR,
browser phone, call reports and recordings. The built-in **Smart Router** lets callers
say what they need instead of pressing keys and sends them to the right operator.

### Features

**Web panel**
- Multi-tenant: an admin creates accounts (one per phone line), and each account owner signs in to their own panel.
- Visual IVR builder: multiple menus, sub-menus, per-key operator groups (sequential or random ringing, ring timeout, retry window), time-based rules, per-menu welcome prompt and hold music. Audio is uploaded in the browser and converted automatically.
- Browser phone (WebRTC + JsSIP): place and receive calls over HTTPS with no softphone.
- Call reports with recordings, Jalali (Persian) dates and contact names.
- Contacts, colleagues (sub-users with permissions), operator satisfaction survey (callers rate 1–5 after the call).
- Recording with per-account storage quota (oldest files removed automatically).
- Concurrent-call limit and inbound/outbound enable switches per account.
- SMS alert for new calls (IPPanel pattern API, optional).
- External processor/webhook per IVR key or for all calls (send calls to a bot, another PBX or your CRM).

**Smart Router (speech-based routing)**
- The caller speaks; speech is transcribed on the server (offline Vosk for Persian/English, or whisper.cpp).
- A transparent weighted-keyword classifier picks the service and department.
- Optional confirmation prompt, then sequential/random operator dialing.
- Low confidence, silence or no answer → the call falls back to the account's normal IVR.
- "Register request" mode (no operator, the request is logged and an SMS can be sent).
- Browser test call, text test, keyword suggestions, reports and operator ratings.
- Single sign-on with the panel: admins see everything, account users only their own data.

**Operations**
- One-command installer for Ubuntu 22.04 / 24.04 (Asterisk, nginx, HTTPS, systemd).
- Let's Encrypt or self-signed certificate.
- SIP firewall that only accepts SIP from the trunk provider.
- All per-account Asterisk configuration is generated from the panel database.
- Backup, update and uninstall scripts.

### How it works

```
 PSTN ── Asiatech SIP trunk ──► Asterisk (PJSIP) ──► generated IVR ──► operators (mobile/landline via trunk)
                                   │      ▲                │
                                   │      │ AGI            └──► Smart Router context ──► speech → text → route
                                   │      │                                           └─ fallback → IVR
                     WebSocket /ws │      │ config files + reloads
 Browser ── HTTPS ── nginx ────────┴──► ZiVoip panel (Flask, :5000)
                                   └──► Smart Router (Flask, :5095)   (shared login session)
```

- **panel/** writes `/etc/asterisk/zivoip-generated-{pjsip,ivr,moh}.conf` for every account and reloads Asterisk.
- **smart_router/** writes `/etc/asterisk/zivoip-smart-router.conf` (one `[zi-ai-router-<number>]` context per enabled line) and serves the AGI transcription API on localhost.
- **asterisk/** holds the static base configuration installed by `install.sh`.

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Requirements

- A server with **Ubuntu 22.04 or 24.04** (1 vCPU / 2 GB RAM is enough; 2 GB+ recommended with Smart Router), a public IPv4.
- A **domain** (A record) pointing to the server. HTTPS is required for the browser phone.
- An **Asiatech cloud fixed line** (or another SIP provider): the line number and its SIP password. See [docs/ASIATECH.md](docs/ASIATECH.md).
- Open ports: TCP 80, 443; UDP 5060 (from the provider); UDP 10000–20000 (RTP).

### Quick start

```bash
git clone https://github.com/rezkhojasteh/ZiVoip.git
cd ZiVoip
sudo ./install.sh
```

The installer asks for the domain, the admin password, an e-mail for Let's Encrypt
(optional) and whether to install offline speech recognition. When it finishes, open
`https://<your-domain>/`, sign in as admin and add your first line:

1. **Admin → New account**: line number (e.g. `21xxxxxxxx`), SIP password from Asiatech, web username/password for the customer, WebRTC username/password.
2. **Admin → IVR settings**: build the menu and upload a welcome prompt.
3. Call your number. Check `sudo asterisk -rx "pjsip show registrations"` if it does not ring.

Non-interactive install:

```bash
sudo ZIVOIP_DOMAIN=voip.example.com ZIVOIP_ADMIN_PASSWORD='S3cure-Pass' \
     ZIVOIP_LETSENCRYPT_EMAIL=you@example.com ZIVOIP_ENABLE_FIREWALL=y ./install.sh --yes
```

Full guide: [docs/INSTALL.md](docs/INSTALL.md).

### Documentation

| Topic | File |
|---|---|
| Installation, upgrade, backup, uninstall | [docs/INSTALL.md](docs/INSTALL.md) |
| Connecting an Asiatech line | [docs/ASIATECH.md](docs/ASIATECH.md) |
| Configuration reference (`/etc/zivoip/zivoip.env`) | [docs/CONFIGURATION.md](docs/CONFIGURATION.md) |
| Smart Router | [docs/SMART_ROUTER.md](docs/SMART_ROUTER.md) |
| Architecture and generated Asterisk contexts | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Troubleshooting | [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) |
| Security policy | [SECURITY.md](SECURITY.md) |

### Project layout

```
install.sh              one-command installer (also used for upgrades)
.env.example            all settings, copied to /etc/zivoip/zivoip.env
panel/                  web panel (Flask) – voip_panel_app.py, templates/, static/
smart_router/           Smart Router (Flask) – app.py, classifier.py, asr.py, agi/route_call.py
asterisk/               base Asterisk configs (pjsip, extensions, http, rtp, moh, modules)
deploy/                 nginx template, systemd units, SIP firewall
scripts/                backup, update, uninstall, enable-letsencrypt
docs/                   documentation (English + Persian)
```

### Language

The web interface is in Persian (right-to-left); the Smart Router also has an English
switch. Contributions that add English translations to the panel are welcome.

### Contributing and license

Issues and pull requests are welcome – see [CONTRIBUTING.md](CONTRIBUTING.md).
Released under the [MIT License](LICENSE). Asiatech is a trademark of its owner; this
project is independent and not affiliated with Asiatech.

---

<div dir="rtl">

## فارسی

**ZiVoip پنل متن‌باز تلفن ابری روی Asterisk است که برای سرویس «تلفن ثابت ابری آسیاتک» آماده‌سازی شده است.**

ZiVoip یک سرور اوبونتو را به یک سامانه تلفن ابری چندمشتری تبدیل می‌کند. هر خط (شماره‌ای که از آسیاتک یا هر سرویس‌دهنده SIP دیگری گرفته‌اید) یک اکانت می‌شود با پنل اختصاصی، تلفن گویا، تلفن تحت وب، گزارش تماس و ضبط مکالمه. **مسیریاب هوشمند** داخلی هم به تماس‌گیرنده اجازه می‌دهد به‌جای فشردن کلید، نیازش را بگوید و مستقیم به اپراتور درست وصل شود.

### امکانات

**پنل وب**
- چندمشتری: مدیر برای هر خط یک اکانت می‌سازد و صاحب هر خط وارد پنل خودش می‌شود.
- سازنده بصری تلفن گویا: چند منو و زیرمنو، گروه اپراتور برای هر کلید (زنگ پشت‌سرهم یا تصادفی، زمان زنگ، مدت تلاش مجدد)، قوانین زمانی، صدای خوش‌آمد و موزیک انتظار برای هر منو. فایل صوتی در مرورگر آپلود و خودکار تبدیل می‌شود.
- تلفن تحت وب (WebRTC و JsSIP): تماس گرفتن و جواب دادن روی HTTPS بدون نصب نرم‌افزار.
- گزارش تماس با فایل ضبط‌شده، تاریخ شمسی و نام مخاطب.
- مخاطبین، همکاران (زیرکاربر با سطح دسترسی)، نظرسنجی رضایت از اپراتور (امتیاز ۱ تا ۵ بعد از تماس).
- ضبط مکالمه با سقف فضای جداگانه برای هر اکانت (قدیمی‌ترین فایل‌ها خودکار پاک می‌شوند).
- محدودیت تماس همزمان و فعال/غیرفعال کردن تماس ورودی و خروجی برای هر اکانت.
- اطلاع‌رسانی پیامکی تماس جدید (API پترن IPPanel، اختیاری).
- پردازشگر خارجی و Webhook برای هر کلید یا برای همه تماس‌ها (ارسال تماس به ربات، PBX دیگر یا CRM).

**مسیریاب هوشمند (Smart Router)**
- تماس‌گیرنده صحبت می‌کند و صدا روی خود سرور به متن تبدیل می‌شود (Vosk آفلاین برای فارسی و انگلیسی، یا whisper.cpp).
- یک طبقه‌بند شفاف مبتنی بر کلمات کلیدی وزن‌دار، سرویس و واحد را تشخیص می‌دهد.
- پخش پیام تایید (اختیاری) و سپس تماس پشت‌سرهم یا تصادفی با اپراتورها.
- اطمینان پایین، سکوت یا جواب ندادن اپراتور ← تماس به تلفن گویای عادی همان خط برمی‌گردد.
- حالت «ثبت درخواست» (بدون اپراتور؛ درخواست ثبت و در صورت نیاز پیامک می‌شود).
- تماس آزمایشی در مرورگر، تست متنی، پیشنهاد کلمات کلیدی، گزارش و امتیاز اپراتورها.
- ورود یکپارچه با پنل: مدیر همه‌چیز را می‌بیند و کاربر هر خط فقط اطلاعات خودش را.

**نگهداری**
- نصب با یک دستور روی اوبونتو ۲۲.۰۴ و ۲۴.۰۴ (Asterisk، nginx، HTTPS و سرویس‌های systemd).
- گواهی Let's Encrypt یا گواهی خودامضا.
- فایروال SIP که فقط از سرویس‌دهنده ترانک SIP قبول می‌کند.
- همه تنظیمات Asterisk هر اکانت از دیتابیس پنل ساخته می‌شود.
- اسکریپت پشتیبان‌گیری، به‌روزرسانی و حذف.

### پیش‌نیازها

- سرور **Ubuntu 22.04 یا 24.04** با IPv4 عمومی (۱ هسته و ۲ گیگ رم کافی است؛ با مسیریاب هوشمند ۲ گیگ یا بیشتر پیشنهاد می‌شود).
- یک **دامنه** که رکورد A آن به سرور اشاره کند. تلفن تحت وب بدون HTTPS کار نمی‌کند.
- یک **خط تلفن ثابت ابری آسیاتک** (یا سرویس‌دهنده SIP دیگر): شماره خط و رمز SIP آن. راهنما: [docs/ASIATECH.md](docs/ASIATECH.md).
- پورت‌های باز: TCP 80 و 443؛ UDP 5060 (از سمت سرویس‌دهنده)؛ UDP 10000 تا 20000 (صدا/RTP).

### شروع سریع

<div dir="ltr">

```bash
git clone https://github.com/rezkhojasteh/ZiVoip.git
cd ZiVoip
sudo ./install.sh
```

</div>

نصب‌کننده دامنه، رمز مدیر، ایمیل Let's Encrypt (اختیاری) و نصب تشخیص گفتار آفلاین را می‌پرسد. بعد از پایان نصب، `https://<دامنه-شما>/` را باز کنید، با کاربر admin وارد شوید و اولین خط را اضافه کنید:

۱. **مدیر ← اکانت جدید**: شماره خط (مثلا `21xxxxxxxx`)، رمز SIP که آسیاتک داده، نام کاربری و رمز وب برای مشتری، نام کاربری و رمز تلفن وب.
۲. **مدیر ← تنظیمات تلفن گویا**: منو را بسازید و صدای خوش‌آمد را آپلود کنید.
۳. با شماره خودتان تماس بگیرید. اگر زنگ نخورد، دستور `sudo asterisk -rx "pjsip show registrations"` را بررسی کنید.

راهنمای کامل نصب: [docs/INSTALL.md](docs/INSTALL.md)

### مستندات

| موضوع | فایل |
|---|---|
| نصب، به‌روزرسانی، پشتیبان‌گیری و حذف | [docs/INSTALL.md](docs/INSTALL.md) |
| اتصال خط آسیاتک | [docs/ASIATECH.md](docs/ASIATECH.md) |
| مرجع تنظیمات (`/etc/zivoip/zivoip.env`) | [docs/CONFIGURATION.md](docs/CONFIGURATION.md) |
| مسیریاب هوشمند | [docs/SMART_ROUTER.md](docs/SMART_ROUTER.md) |
| معماری و کانتکست‌های Asterisk | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| رفع اشکال | [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) |
| سیاست امنیتی | [SECURITY.md](SECURITY.md) |

### زبان

رابط کاربری پنل فارسی و راست‌به‌چپ است. مسیریاب هوشمند دکمه تغییر زبان به انگلیسی هم دارد. ترجمه انگلیسی پنل از طریق Pull Request پذیرفته می‌شود.

### مشارکت و مجوز

Issue و Pull Request پذیرفته می‌شود؛ [CONTRIBUTING.md](CONTRIBUTING.md) را ببینید. این پروژه با [مجوز MIT](LICENSE) منتشر شده است. آسیاتک نام تجاری صاحب آن است و این پروژه مستقل است و وابستگی رسمی به آسیاتک ندارد.

</div>
