# Architecture

[English](#english) · [فارسی](#فارسی)

## English

### Components

| Component | Runs as | Listens | Role |
|---|---|---|---|
| Asterisk (PJSIP) | `asterisk` | UDP 5060, RTP 10000–20000, HTTP 127.0.0.1:8088 | SIP trunk, IVR, recording, WebRTC |
| `zivoip-panel` (Flask + gunicorn) | `asterisk` | 127.0.0.1:5000 | Admin and customer panel; generates Asterisk config |
| `zivoip-smart-router` (Flask + gunicorn) | `asterisk` | 127.0.0.1:5095 | Speech routing UI, knowledge base, transcription API |
| nginx | `www-data` | 80, 443 | HTTPS, `/ws` → Asterisk, `/smart-router/` → router, `/` → panel |

Both web apps run as the `asterisk` user so they can write Asterisk's config, sounds and
recordings and run `asterisk -rx` without root. They share one signed session cookie
(`ZIVOIP_SECRET_KEY` + `ZIVOIP_SESSION_COOKIE`), so a single panel login also opens the
Smart Router. All POST requests are protected with a CSRF token.

### Generated Asterisk files

| File | Written by | Content |
|---|---|---|
| `zivoip-generated-pjsip.conf` | panel | Per account: `reg-`, `auth-`, `aor-`, trunk endpoint, `identify-`, `outbound-`, WebRTC endpoint |
| `zivoip-generated-ivr.conf` | panel | Inbound DID routing, call limit, IVR menus, operator dialing, survey, outbound context, fallback entry |
| `zivoip-generated-moh.conf` | panel | Music-on-hold class per IVR menu with uploaded hold music |
| `zivoip-smart-router.conf` | Smart Router | `[zi-ai-router-<number>]` per enabled line |

The static helpers in [`asterisk/extensions.conf`](../asterisk/extensions.conf) are
`panel-call-log`, `panel-inbound-policy`, `panel-outbound-check` and
`panel-recording-policy`. Per-account switches (active, outbound, recording, storage
limit, concurrent calls) are stored in AstDB under `zivoip/<number>/...`.

### Call flow (inbound)

```
[from-asiatech-inbound] exten=<number>
  → panel-call-log
  → [panel-ivr-entry-<number>]
       call limit (GROUP_COUNT) → panel-inbound-policy (active? recording, SMS alert)
       global external processor?  → Dial(Local/s@zi-ai-router-<number>) or other SIP target / webhook
       time rules (GotoIfTime)     → [panel-ivr-<number>-<menu>]
  → [panel-ivr-<number>-<menu>]  Background(prompt) + WaitExten
       key → sub-menu | external processor | operators:
             Dial(PJSIP/outbound-<number>/sip:<operator>@<trunk>, timeout, m(<moh>)gU(panel-mark-answered-<number>))
             answered → [panel-operator-survey-<number>] → save-rating
             no answer after retry window → [panel-operator-unavailable-<number>]
```

Smart Router:

```
[zi-ai-router-<number>]
  BackgroundDetect(welcome) + MixMonitor (barge-in) → Record
  → AGI route_call.py <number> <audio>  → POST 127.0.0.1:5095/smart-router/api/transcribe
       sets ZI_AI_STATUS / SERVICE / DEPARTMENT / OPERATORS / CONFIRM_PROMPT ...
  → confirm (optional) → dial loop until retry deadline → survey
  → fallback → [panel-ivr-<number>-fallback] → default IVR menu
```

### Call log format

`/var/log/asterisk/zivoip_calls.log`, one line per leg:

```
2026-01-01 10:00:00|<uniqueid>|<account>|incoming|<caller>|<target>|<key>|<account>/<file>.wav
```

### Data

- Panel SQLite: admins, accounts, IVR configs (JSON), contacts, colleagues, ratings, login attempts, settings.
- Smart Router SQLite: calls, service requests, operator ratings, notes. Knowledge base: `services.json`.

---

<div dir="rtl">

## فارسی

### اجزا

- **Asterisk (PJSIP)**: ترانک SIP، تلفن گویا، ضبط و WebRTC. روی UDP 5060، پورت‌های صدای 10000 تا 20000 و HTTP داخلی 127.0.0.1:8088.
- **zivoip-panel**: پنل مدیر و مشتری (Flask و gunicorn) روی 127.0.0.1:5000؛ فایل‌های تنظیمات Asterisk را می‌سازد.
- **zivoip-smart-router**: رابط مسیریاب هوشمند، دانش تشخیص و API تبدیل گفتار روی 127.0.0.1:5095.
- **nginx**: HTTPS؛ مسیر `/ws` به Asterisk، `/smart-router/` به مسیریاب و `/` به پنل.

هر دو برنامه وب با کاربر `asterisk` اجرا می‌شوند تا بدون root بتوانند تنظیمات، صداها و فایل‌های ضبط Asterisk را بنویسند. هر دو از یک کوکی نشست امضاشده مشترک استفاده می‌کنند؛ پس با یک بار ورود به پنل، مسیریاب هوشمند هم باز می‌شود. همه درخواست‌های POST با توکن CSRF محافظت می‌شوند.

### فایل‌های ساخته‌شده Asterisk

- `zivoip-generated-pjsip.conf` (پنل): رجیستر، احراز هویت، endpoint ترانک، endpoint خروجی و endpoint تلفن وب برای هر اکانت.
- `zivoip-generated-ivr.conf` (پنل): مسیریابی شماره ورودی، محدودیت تماس، منوهای تلفن گویا، تماس با اپراتور، نظرسنجی، تماس خروجی و ورودی fallback.
- `zivoip-generated-moh.conf` (پنل): کلاس موزیک انتظار برای هر منو.
- `zivoip-smart-router.conf` (مسیریاب): کانتکست `[zi-ai-router-<شماره>]` برای هر خط فعال.

کانتکست‌های ثابت کمکی در `asterisk/extensions.conf` هستند و تنظیمات روشن/خاموش هر اکانت در AstDB زیر `zivoip/<شماره>/...` ذخیره می‌شود. نمودار جریان تماس ورودی و مسیریاب هوشمند در بخش انگلیسی آمده است.

### داده‌ها

- دیتابیس SQLite پنل: مدیران، اکانت‌ها، تنظیمات تلفن گویا (JSON)، مخاطبین، همکاران، امتیازها، تلاش‌های ورود و تنظیمات.
- دیتابیس SQLite مسیریاب: تماس‌ها، درخواست‌ها، امتیاز اپراتورها و یادداشت‌ها؛ دانش تشخیص در `services.json`.

</div>
