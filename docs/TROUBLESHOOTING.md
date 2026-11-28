# Troubleshooting

[English](#english) · [فارسی](#فارسی)

## English

### Useful commands

```bash
sudo systemctl status asterisk zivoip-panel zivoip-smart-router nginx
sudo journalctl -u zivoip-panel -n 100 --no-pager
sudo journalctl -u zivoip-smart-router -n 100 --no-pager
sudo asterisk -rx "pjsip show registrations"
sudo asterisk -rx "pjsip show endpoints"
sudo asterisk -rx "dialplan show from-asiatech-inbound"
sudo asterisk -rvvvvv            # live console; type "pjsip set logger on" to see SIP
sudo tail -f /var/log/asterisk/messages
```

### The line is not registered

- Check the number and SIP password in **Admin → account** (number without the leading 0).
- `getent hosts voip.asiatech.ir` must resolve.
- Outbound UDP 5060 must be allowed by your data center.
- `Rejected` / `403`: wrong password or the line is not activated – contact Asiatech.

### Calls ring but there is no audio / one-way audio

- Open UDP 10000–20000 on the server and in the cloud firewall.
- Server behind NAT: set `external_media_address` / `external_signaling_address` in
  `/etc/asterisk/pjsip.conf` (or reinstall with "Public IP behind NAT"), then
  `sudo systemctl restart asterisk`.

### Incoming calls are rejected or hang up immediately

- `sudo asterisk -rx "dialplan show from-asiatech-inbound"` must list your number.
- Watch the console while calling. If the call arrives with a different number format,
  ZiVoip's catch-all should map it; open an issue with the `To`/request URI (remove
  personal numbers first).
- The account may be inactive or at its concurrent call limit.

### The browser phone does not connect

- The site must use a **trusted** certificate (Let's Encrypt). Self-signed certificates
  block WebRTC: run `sudo /opt/zivoip/scripts/enable-letsencrypt.sh you@example.com`.
- `ZIVOIP_SIP_WS_URL` must be `wss://<your-domain>/ws`.
- `sudo asterisk -rx "http show status"` must show the server on 127.0.0.1:8088.
- Allow the microphone in the browser.

### "CSRF token missing or invalid"

The page was open for a long time or you signed in again in another tab. Reload the
page and submit again.

### Smart Router always falls back to the IVR

- Smart Router → **Test** with text: does it find the right service/department?
- Check that ASR is configured (the dashboard shows a warning) and that the Vosk models
  exist in `/opt/zivoip/models`.
- Lower **minimum confidence** or add keywords. Make sure the route has operators.
- AGI log: `/var/lib/zivoip/smart-router/agi-debug.log`.

### Uploaded audio is not played

`ffmpeg` must be installed. Uploaded files are converted to 8 kHz mono WAV in
`/var/lib/asterisk/sounds/custom/`. Check ownership: `asterisk:asterisk`.

---

<div dir="rtl">

## فارسی

دستورهای مفید بررسی وضعیت در بخش انگلیسی آمده است.

### خط رجیستر نمی‌شود

- شماره (بدون صفر اول) و رمز SIP را در **مدیر ← اکانت** بررسی کنید.
- دستور `getent hosts voip.asiatech.ir` باید جواب بدهد.
- دیتاسنتر باید ارتباط خروجی UDP 5060 را اجازه دهد.
- اگر خطای `403` یا `Rejected` می‌بینید، رمز اشتباه است یا خط فعال نشده؛ با آسیاتک تماس بگیرید.

### تماس برقرار می‌شود ولی صدا نیست یا یک‌طرفه است

- پورت‌های UDP 10000 تا 20000 را روی سرور و فایروال دیتاسنتر باز کنید.
- اگر سرور پشت NAT است، `external_media_address` و `external_signaling_address` را در `/etc/asterisk/pjsip.conf` تنظیم و Asterisk را ری‌استارت کنید.

### تماس ورودی رد می‌شود یا فوری قطع می‌شود

- خروجی `sudo asterisk -rx "dialplan show from-asiatech-inbound"` باید شماره شما را نشان دهد.
- هنگام تماس، کنسول Asterisk را ببینید. اکانت ممکن است غیرفعال باشد یا به سقف تماس همزمان رسیده باشد.

### تلفن تحت وب وصل نمی‌شود

- سایت باید گواهی **معتبر** (Let's Encrypt) داشته باشد؛ گواهی خودامضا جلوی WebRTC را می‌گیرد. دستور `enable-letsencrypt.sh` را اجرا کنید.
- مقدار `ZIVOIP_SIP_WS_URL` باید `wss://<دامنه>/ws` باشد.
- اجازه میکروفون را در مرورگر بدهید.

### خطای «CSRF token missing or invalid»

صفحه مدت زیادی باز مانده یا در تب دیگری دوباره وارد شده‌اید. صفحه را رفرش کنید و دوباره ارسال کنید.

### مسیریاب هوشمند همیشه به تلفن گویا برمی‌گردد

- در بخش **تست** با متن امتحان کنید که سرویس و واحد درست تشخیص داده می‌شود یا نه.
- مطمئن شوید تشخیص گفتار تنظیم شده و مدل‌های Vosk در `/opt/zivoip/models` هستند.
- حداقل اطمینان را کمتر کنید یا کلمه کلیدی اضافه کنید و مطمئن شوید مسیر، اپراتور دارد.
- لاگ AGI: `/var/lib/zivoip/smart-router/agi-debug.log`.

### صدای آپلودشده پخش نمی‌شود

`ffmpeg` باید نصب باشد و مالکیت فایل‌ها در `/var/lib/asterisk/sounds/custom/` باید `asterisk:asterisk` باشد.

</div>
