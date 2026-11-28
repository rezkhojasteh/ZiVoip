# Configuration reference

[English](#english) · [فارسی](#فارسی)

## English

All settings live in **`/etc/zivoip/zivoip.env`** (template: [`.env.example`](../.env.example)).
The file is read by both services and by the scripts Asterisk runs. After a change:

```bash
sudo systemctl restart zivoip-panel zivoip-smart-router
```

| Variable | Default | Purpose |
|---|---|---|
| `ZIVOIP_DOMAIN` | – | Public domain of the server. |
| `ZIVOIP_SIP_WS_URL` | `wss://<domain>/ws` | WebSocket URL for the browser phone. |
| `ZIVOIP_SECRET_KEY` | random (installer) | Signs the shared login session. Changing it signs everyone out. |
| `ZIVOIP_SESSION_COOKIE` | `zivoip_session` | Shared cookie name of the panel and Smart Router. |
| `ZIVOIP_COOKIE_SECURE` | `1` | Send cookies only over HTTPS. Set `0` only for local testing. |
| `ZIVOIP_MAX_LOGIN_ATTEMPTS` / `ZIVOIP_LOGIN_WINDOW_MINUTES` | `5` / `60` | Login brute-force limit per IP and username. |
| `ZIVOIP_ADMIN_USER` / `ZIVOIP_ADMIN_PASSWORD` | `admin` / empty | First admin, used only when the database has none. |
| `ZIVOIP_TRUNK_HOST` | `voip.asiatech.ir` | SIP server of the trunk provider. |
| `ZIVOIP_TRUNK_IPS` | empty | Extra provider IPs for the SIP firewall. |
| `ZIVOIP_TIMEZONE` | `Asia/Tehran` | Time zone of time-based IVR rules. |
| `ZIVOIP_ROUTER_API_TOKEN` | empty | Lets another host call the transcription API with header `X-ZiVoip-Token`. |
| `ZIVOIP_PANEL_DATA` | `/var/lib/zivoip/panel` | Panel database folder. |
| `ZIVOIP_ROUTER_DATA` | `/var/lib/zivoip/smart-router` | Smart Router database, knowledge base and test recordings. |
| `ZIVOIP_PYTHON` | venv python | Interpreter Asterisk uses for panel/AGI scripts. |
| `ASTERISK_CONF_DIR` / `ASTERISK_SOUNDS_DIR` | `/etc/asterisk` / `/var/lib/asterisk/sounds` | Asterisk folders. |
| `ZIVOIP_MAX_UPLOAD_MB` | `32` | Max upload size (audio files). |
| `IPPANEL_BASE_URL` | `https://edge.ippanel.com/v1` | SMS API base URL (keys are set per account in the panel). |
| `ASR_ENGINE` | `vosk` | `vosk` or `whisper` (whisper.cpp). |
| `VOSK_MODEL_FA` / `VOSK_MODEL_EN` | `/opt/zivoip/models/...` | Vosk model folders. |
| `WHISPER_BIN` / `WHISPER_MODEL` | empty | whisper.cpp binary and model, when `ASR_ENGINE=whisper`. |

If you change `ZIVOIP_TRUNK_HOST` or `ZIVOIP_TIMEZONE`, regenerate the Asterisk files:

```bash
sudo -u asterisk /opt/zivoip/venv/bin/python /opt/zivoip/panel/voip_panel_app.py regenerate
```

### Per-account settings (in the panel)

- **Admin → account**: SIP/web/WebRTC credentials, recording, storage limit, concurrent call limit, outbound on/off, active on/off.
- **Account → Settings**: recording, SMS alerts (IPPanel API key, sender, admin mobile, pattern code with `from`/`to` variables), global external processor/webhook, panel password.
- **Account → IVR**: menus, keys, operators, ring mode, timeouts, time rules, prompts, hold music, unavailable message, satisfaction survey.

---

<div dir="rtl">

## فارسی

همه تنظیمات در فایل **`/etc/zivoip/zivoip.env`** است (نمونه: [`.env.example`](../.env.example)). هر دو سرویس و اسکریپت‌هایی که Asterisk اجرا می‌کند این فایل را می‌خوانند. بعد از هر تغییر، سرویس‌ها را با `sudo systemctl restart zivoip-panel zivoip-smart-router` دوباره اجرا کنید.

مهم‌ترین متغیرها:

- `ZIVOIP_DOMAIN`: دامنه عمومی سرور.
- `ZIVOIP_SECRET_KEY`: کلید امضای نشست ورود مشترک پنل و مسیریاب. تغییرش همه کاربران را از سیستم خارج می‌کند.
- `ZIVOIP_COOKIE_SECURE`: کوکی فقط روی HTTPS. فقط برای تست محلی `0` بگذارید.
- `ZIVOIP_MAX_LOGIN_ATTEMPTS` و `ZIVOIP_LOGIN_WINDOW_MINUTES`: محدودیت تلاش ناموفق ورود.
- `ZIVOIP_TRUNK_HOST`: سرور SIP سرویس‌دهنده (پیش‌فرض `voip.asiatech.ir`).
- `ZIVOIP_TRUNK_IPS`: IPهای اضافه سرویس‌دهنده برای فایروال SIP.
- `ZIVOIP_TIMEZONE`: منطقه زمانی قوانین زمانی تلفن گویا (پیش‌فرض `Asia/Tehran`).
- `ZIVOIP_ROUTER_API_TOKEN`: برای فراخوانی API تبدیل گفتار از سرور دیگر با هدر `X-ZiVoip-Token`.
- `ASR_ENGINE`، `VOSK_MODEL_FA`، `VOSK_MODEL_EN`، `WHISPER_BIN`، `WHISPER_MODEL`: موتور تشخیص گفتار مسیریاب هوشمند.

جدول کامل متغیرها در بخش انگلیسی آمده است. اگر `ZIVOIP_TRUNK_HOST` یا `ZIVOIP_TIMEZONE` را تغییر دادید، دستور `regenerate` را اجرا کنید تا فایل‌های Asterisk دوباره ساخته شوند.

### تنظیمات هر اکانت (داخل پنل)

- **مدیر ← اکانت**: اطلاعات SIP، وب و تلفن وب، ضبط، سقف فضا، محدودیت تماس همزمان، فعال بودن تماس خروجی و خود اکانت.
- **اکانت ← تنظیمات**: ضبط، پیامک (API Key، شماره ارسال‌کننده، موبایل مدیر و کد پترن با متغیرهای `from` و `to`)، پردازشگر خارجی کلی، رمز پنل.
- **اکانت ← تلفن گویا**: منوها، کلیدها، اپراتورها، نوع زنگ، زمان‌ها، قوانین زمانی، صداها، موزیک انتظار، پیام در دسترس نبودن و نظرسنجی.

</div>
