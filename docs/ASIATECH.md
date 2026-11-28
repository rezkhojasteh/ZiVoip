# Connecting an Asiatech cloud fixed line

[English](#english) · [فارسی](#فارسی)

## English

ZiVoip was built and tested with the **Asiatech cloud fixed-line service** (تلفن ثابت
ابری آسیاتک). Each line is a SIP account that registers to `voip.asiatech.ir`; ZiVoip
registers it, receives its calls and sends outgoing calls through it.

### What you need from Asiatech

| Item | Example | Where it goes in ZiVoip |
|---|---|---|
| Line number (DID), without the leading 0 | `21xxxxxxxx` | Admin → New account → **Number** |
| SIP password of the line | `••••••••` | Admin → New account → **SIP password** |
| SIP server | `voip.asiatech.ir` | `ZIVOIP_TRUNK_HOST` in `/etc/zivoip/zivoip.env` (already the default) |

The SIP username is the line number itself. If your contract uses IP-based
authentication instead of registration, ask Asiatech support to allow your server's
public IP.

### Add the line

1. Sign in as admin → **New account** (اکانت جدید).
2. Fill in:
   - **Number** (شماره): the line number, e.g. `21xxxxxxxx`.
   - **Display name** (نام نمایشی): customer or business name.
   - **Web username / password** (یوزرنیم/پسورد وب): login for the customer's own panel.
   - **SIP password** (پسورد SIP): the password Asiatech gave you.
   - **Web phone username / password** (یوزرنیم/رمز تلفن وب): credentials of the browser phone, e.g. `web21xxxxxxxx` and a strong random password. They never leave your server.
   - **Outbound CallerID** (CallerID خروجی): normally the line number.
   - **Primary / second / zero destination** (مقصد اصلی/دوم/کلید صفر): mobile numbers used by the default IVR (keys 1, 2, 0). You can change everything later in the IVR builder.
   - **Storage limit** and **concurrent call limit**.
3. Save. ZiVoip writes the registration, endpoints and dialplan, then reloads Asterisk.
4. Check the registration:

```bash
sudo asterisk -rx "pjsip show registrations"
# reg-21xxxxxxxx/sip:voip.asiatech.ir   auth-21xxxxxxxx   Registered
```

5. Call the number from a phone; you should hear the IVR. Outgoing calls work from the
   browser phone (panel → **Outgoing call**) or the **Call** button.

### What ZiVoip generates for each line

```ini
[reg-<number>]        type=registration  server_uri=sip:voip.asiatech.ir  client_uri=sip:<number>@voip.asiatech.ir
[auth-<number>]       type=auth          username=<number>  password=<SIP password>
[<number>]            type=endpoint      context=from-asiatech-inbound  allow=alaw,ulaw  dtmf_mode=rfc4733
[identify-<number>]   type=identify      match=voip.asiatech.ir
[outbound-<number>]   type=endpoint      (used for calls out through this line)
[web<number>]         type=endpoint      webrtc=yes  context=panel-out-<number>   (browser phone)
```

Incoming calls arrive in `[from-asiatech-inbound]`. ZiVoip matches the number in the
request URI, and also handles `0<number>`, `98<number>`, `+98<number>` and calls that
carry the number only in the `To` header.

Operator numbers (mobiles/landlines in the IVR) are dialed through the same line:
`PJSIP/outbound-<number>/sip:<operator>@voip.asiatech.ir`. Enter them as you would dial
them in Iran, e.g. `0912xxxxxxx`.

### Firewall

With the SIP firewall enabled, only the addresses `voip.asiatech.ir` resolves to (plus
`ZIVOIP_TRUNK_IPS`) can reach UDP 5060. If Asiatech adds new signaling IPs, put them in
`ZIVOIP_TRUNK_IPS` and run `sudo systemctl restart zivoip-sip-firewall`. RTP (UDP
10000–20000) must stay open.

### Other SIP providers

Any provider that uses "username = number" registration works the same way: set
`ZIVOIP_TRUNK_HOST` to its SIP server and run the `regenerate` command (see
[INSTALL.md](INSTALL.md)). The inbound context keeps the name `from-asiatech-inbound`.

---

<div dir="rtl">

## فارسی

ZiVoip برای سرویس **تلفن ثابت ابری آسیاتک** ساخته و آزمایش شده است. هر خط یک اکانت SIP است که روی `voip.asiatech.ir` رجیستر می‌شود؛ ZiVoip خط را رجیستر می‌کند، تماس‌های ورودی را می‌گیرد و تماس خروجی را از همان خط برقرار می‌کند.

### اطلاعاتی که از آسیاتک لازم دارید

| مورد | نمونه | محل وارد کردن در ZiVoip |
|---|---|---|
| شماره خط بدون صفر اول | `21xxxxxxxx` | مدیر ← اکانت جدید ← **شماره** |
| رمز SIP خط | `••••••••` | مدیر ← اکانت جدید ← **پسورد SIP** |
| سرور SIP | `voip.asiatech.ir` | متغیر `ZIVOIP_TRUNK_HOST` در `/etc/zivoip/zivoip.env` (پیش‌فرض همین است) |

نام کاربری SIP همان شماره خط است. اگر قرارداد شما به‌جای رجیستر، احراز هویت با IP دارد، از پشتیبانی آسیاتک بخواهید IP عمومی سرور شما را مجاز کند.

### افزودن خط

۱. با کاربر مدیر وارد شوید ← **اکانت جدید**.
۲. فیلدها:
- **شماره**: شماره خط، مثلا `21xxxxxxxx`.
- **نام نمایشی**: نام مشتری یا کسب‌وکار.
- **یوزرنیم و پسورد وب**: ورود مشتری به پنل خودش.
- **پسورد SIP**: رمزی که آسیاتک داده است.
- **یوزرنیم و رمز تلفن وب**: اطلاعات تلفن تحت وب، مثلا `web21xxxxxxxx` با یک رمز قوی تصادفی. این اطلاعات از سرور شما خارج نمی‌شود.
- **CallerID خروجی**: معمولا همان شماره خط.
- **مقصد اصلی، دوم و کلید صفر**: شماره موبایل‌هایی که تلفن گویای پیش‌فرض (کلیدهای ۱، ۲ و ۰) به آن‌ها وصل می‌کند. بعدا در سازنده تلفن گویا همه را می‌توانید تغییر دهید.
- **سقف فضا** و **محدودیت تماس همزمان**.
۳. ذخیره کنید. ZiVoip تنظیمات رجیستر، endpointها و dialplan را می‌سازد و Asterisk را reload می‌کند.
۴. وضعیت رجیستر را با دستور `sudo asterisk -rx "pjsip show registrations"` بررسی کنید؛ باید `Registered` ببینید.
۵. با یک گوشی به شماره زنگ بزنید تا تلفن گویا را بشنوید. تماس خروجی از تلفن تحت وب پنل یا دکمه تماس انجام می‌شود.

### تماس ورودی و شماره اپراتورها

تماس‌های ورودی وارد کانتکست `[from-asiatech-inbound]` می‌شوند. ZiVoip علاوه بر خود شماره، حالت‌های `0<شماره>`، `98<شماره>`، `+98<شماره>` و تماس‌هایی را که شماره فقط در هدر `To` آمده هم تشخیص می‌دهد.

شماره اپراتورها (موبایل یا ثابت در تلفن گویا) از همان خط گرفته می‌شود. آن‌ها را همان‌طور که در ایران شماره می‌گیرید وارد کنید، مثلا `0912xxxxxxx`.

### فایروال

با فعال بودن فایروال SIP، فقط IPهای `voip.asiatech.ir` (و IPهای `ZIVOIP_TRUNK_IPS`) به UDP 5060 دسترسی دارند. اگر آسیاتک IP جدیدی اضافه کرد، آن را در `ZIVOIP_TRUNK_IPS` بنویسید و `sudo systemctl restart zivoip-sip-firewall` را اجرا کنید. پورت‌های صدا (UDP 10000 تا 20000) باید باز بمانند.

### سرویس‌دهنده‌های دیگر

هر سرویس‌دهنده‌ای که نام کاربری SIP آن همان شماره خط است، به همین شکل کار می‌کند: `ZIVOIP_TRUNK_HOST` را روی سرور SIP آن بگذارید و دستور `regenerate` را اجرا کنید ([INSTALL.md](INSTALL.md)).

</div>
