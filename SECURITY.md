# Security policy

[English](#english) · [فارسی](#فارسی)

## English

### Reporting a vulnerability

Please **do not open a public issue** for security problems. Use GitHub's
"Report a vulnerability" (Security → Advisories) on this repository. We aim to reply
within 7 days.

### Built-in protections

- No default passwords: the admin password is set at install time or generated randomly.
- Passwords for the panel are stored as salted hashes. SIP and WebRTC passwords are
  stored in clear text because Asterisk needs them; protect the server and backups.
- CSRF tokens on every POST request, `HttpOnly` + `Secure` + `SameSite=Lax` cookies.
- Login rate limit per IP and username.
- Web apps listen on 127.0.0.1 only; Asterisk HTTP/WebSocket is bound to 127.0.0.1 and
  published through nginx with TLS.
- The transcription API accepts only local requests (or a token) and is blocked in nginx.
- Optional SIP firewall: only the trunk provider may send SIP to UDP 5060.
- Services run as the unprivileged `asterisk` user.

### Hardening checklist

- Use a Let's Encrypt certificate (needed for the browser phone anyway).
- Keep Ubuntu and Asterisk updated (`unattended-upgrades`).
- Use strong SIP/WebRTC passwords and change the generated admin password.
- Keep `/etc/zivoip/zivoip.env` and backups private (mode 640/600).
- Restrict SSH and consider fail2ban.
- Remember that call recordings are personal data: set storage limits and follow local law.

---

<div dir="rtl">

## فارسی

### گزارش آسیب‌پذیری

لطفا مشکلات امنیتی را در Issue عمومی ثبت **نکنید**. از گزینه «Report a vulnerability» در بخش Security همین مخزن استفاده کنید. تلاش می‌کنیم ظرف ۷ روز پاسخ بدهیم.

### محافظت‌های داخلی

- بدون رمز پیش‌فرض: رمز مدیر هنگام نصب تعیین یا تصادفی ساخته می‌شود.
- رمزهای پنل به‌صورت هش ذخیره می‌شوند. رمزهای SIP و WebRTC به‌دلیل نیاز Asterisk به‌صورت متن ذخیره می‌شوند؛ از سرور و پشتیبان‌ها محافظت کنید.
- توکن CSRF برای همه درخواست‌های POST و کوکی‌های `HttpOnly`، `Secure` و `SameSite=Lax`.
- محدودیت تلاش ورود برای هر IP و نام کاربری.
- برنامه‌های وب فقط روی 127.0.0.1 هستند و WebSocket Asterisk هم از طریق nginx و TLS منتشر می‌شود.
- API تبدیل گفتار فقط درخواست محلی (یا دارای توکن) را می‌پذیرد و در nginx بسته است.
- فایروال SIP اختیاری: فقط سرویس‌دهنده ترانک به UDP 5060 دسترسی دارد.
- سرویس‌ها با کاربر کم‌دسترسی `asterisk` اجرا می‌شوند.

### چک‌لیست امن‌سازی

- از گواهی Let's Encrypt استفاده کنید.
- اوبونتو و Asterisk را به‌روز نگه دارید.
- رمزهای قوی برای SIP و WebRTC بگذارید و رمز تصادفی مدیر را عوض کنید.
- فایل `/etc/zivoip/zivoip.env` و پشتیبان‌ها را خصوصی نگه دارید.
- دسترسی SSH را محدود کنید و fail2ban را در نظر بگیرید.
- فایل‌های ضبط مکالمه اطلاعات شخصی هستند؛ سقف فضا تعیین کنید و قوانین را رعایت کنید.

</div>
