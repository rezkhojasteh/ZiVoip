# Smart Router

[English](#english) · [فارسی](#فارسی)

## English

The Smart Router answers the call, asks the caller what they need, transcribes the
answer on the server, picks a **service** and a **department**, and rings the operators
configured for that pair. Anything it is unsure about goes back to the account's
normal IVR, so it never leaves a caller stuck.

```
caller speaks ─► record (barge-in on the welcome prompt) ─► ASR (Vosk / whisper.cpp)
   ─► weighted keyword classifier ─► confidence ≥ threshold?
        yes ─► optional "press 1 to confirm" ─► dial operators (sequential/random) ─► survey 1–5
        no  ─► fallback: panel-ivr-<number>-fallback (the normal IVR)
```

### Enable it for a line

1. Sign in to the panel as admin and open **Smart Router** (مسیریاب هوشمند) in the sidebar.
2. **Accounts** (اکانت‌ها): choose the panel line and click **Enable**. ZiVoip writes a
   `[zi-ai-router-<number>]` context to `/etc/asterisk/zivoip-smart-router.conf`.
3. Back in the panel, open that account's **IVR** or **Settings** and set the *external
   processor* to:

   ```
   Local/s@zi-ai-router-<number>
   ```

   - As the **global external processor** (Settings): every call goes to the Smart Router first.
   - On a **single IVR key**: only callers who press that key are routed by speech.
4. Upload the **welcome prompt** (e.g. "Please say briefly how we can help you") under **Prompts**.

### Knowledge base

The knowledge base (`/var/lib/zivoip/smart-router/services.json`) is shared by all
lines on the server and is edited by the admin:

- **Services** – what the caller is asking about (e.g. hosting, payments), with keywords.
- **Departments** – who should handle it (technical, financial, sales, support), with keywords.
- **Route matrix** – for each service × department: operator numbers, ring mode,
  per-operator timeout, total retry time, confirmation prompt, "register request" mode
  and SMS alert.

Keywords may carry a weight: `payment^3`, `hosting^2`. The best service score plus the
best department score gives the confidence (0–0.98). Calls below **minimum confidence**
(default 0.42) fall back to the IVR. Start from the example file
[`smart_router/config/services.example.json`](../smart_router/config/services.example.json),
then use **Test** (text or browser call) and **Keyword suggestions** to tune it.

### Permissions

| Who | Access |
|---|---|
| Panel admin | Everything: accounts, routes, knowledge, prompts, all reports. |
| Account owner / colleague with IVR permission | Only if the admin enabled the line; sections chosen by the admin (default: test, requests, reports, ratings). Reports show only that line's calls. |

### Speech recognition

- **Vosk** (default): offline, light, works on a 2 GB server. The installer downloads
  `vosk-model-small-fa-0.42` and `vosk-model-small-en-us-0.15` from
  <https://alphacephei.com/vosk/models> into `/opt/zivoip/models`. If the download is
  blocked, copy the unzipped folders there manually.
- **whisper.cpp**: better Persian accuracy, needs more CPU. Build whisper.cpp, then set
  `ASR_ENGINE=whisper`, `WHISPER_BIN=/path/to/whisper-cli`, `WHISPER_MODEL=/path/to/ggml-*.bin`.

The transcription API (`/smart-router/api/transcribe`) accepts requests only from
localhost (the AGI script) or with the `X-ZiVoip-Token` header; nginx also blocks it from
the internet.

### Capture settings

In **Routes** you can tune how speech is captured: silence that ends the answer, maximum
recording length, barge-in sensitivity during the welcome prompt, no-speech timeout and
whether a key press stops recording.

---

<div dir="rtl">

## فارسی

مسیریاب هوشمند تماس را جواب می‌دهد، از تماس‌گیرنده می‌پرسد چه نیازی دارد، پاسخ را روی خود سرور به متن تبدیل می‌کند، **سرویس** و **واحد** را تشخیص می‌دهد و با اپراتورهای همان ترکیب تماس می‌گیرد. هر جا مطمئن نباشد، تماس را به تلفن گویای عادی همان خط برمی‌گرداند تا تماس‌گیرنده سردرگم نشود.

### فعال‌سازی برای یک خط

۱. با کاربر مدیر وارد پنل شوید و از منوی کناری **مسیریاب هوشمند** را باز کنید.
۲. در بخش **اکانت‌ها** خط پنل را انتخاب و **فعال‌سازی** را بزنید. کانتکست `[zi-ai-router-<شماره>]` در فایل `/etc/asterisk/zivoip-smart-router.conf` ساخته می‌شود.
۳. در پنل، در **تلفن گویا** یا **تنظیمات** همان اکانت، پردازشگر خارجی را روی `Local/s@zi-ai-router-<شماره>` بگذارید:
- به‌عنوان **پردازشگر خارجی کلی** (تنظیمات): همه تماس‌ها اول به مسیریاب هوشمند می‌روند.
- روی **یک کلید تلفن گویا**: فقط کسانی که آن کلید را می‌زنند با گفتار مسیریابی می‌شوند.
۴. در بخش **صوت‌ها** صدای خوش‌آمد را آپلود کنید (مثلا «لطفا کوتاه بفرمایید چه کمکی از ما برمی‌آید»).

### دانش تشخیص

فایل دانش (`/var/lib/zivoip/smart-router/services.json`) بین همه خط‌های سرور مشترک است و مدیر آن را ویرایش می‌کند:

- **سرویس‌ها**: موضوع درخواست (مثلا هاستینگ یا درگاه پرداخت) با کلمات کلیدی.
- **واحدها**: بخش پاسخ‌گو (فنی، مالی، فروش، پشتیبانی) با کلمات کلیدی.
- **ماتریس مسیریابی**: برای هر سرویس × واحد: شماره اپراتورها، نوع زنگ، زمان زنگ هر اپراتور، کل زمان تلاش، پیام تایید، حالت «ثبت درخواست» و پیامک.

کلمات کلیدی می‌توانند وزن داشته باشند: `پرداخت^3` یا `هاست^2`. مجموع بهترین امتیاز سرویس و واحد، میزان اطمینان را می‌سازد و تماس‌های کمتر از **حداقل اطمینان** (پیش‌فرض ۰٫۴۲) به تلفن گویا برمی‌گردند. از فایل نمونه شروع کنید و با **تست** (متنی یا تماس آزمایشی در مرورگر) و **پیشنهاد کلمات** آن را دقیق‌تر کنید.

### دسترسی‌ها

- **مدیر پنل**: همه بخش‌ها.
- **صاحب خط یا همکار دارای دسترسی تلفن گویا**: فقط اگر مدیر خط را فعال کرده باشد، و فقط بخش‌هایی که مدیر انتخاب کرده (پیش‌فرض: تست، درخواست‌ها، گزارش و امتیازها). گزارش‌ها فقط تماس‌های همان خط را نشان می‌دهند.

### تشخیص گفتار

- **Vosk** (پیش‌فرض): آفلاین و سبک، روی سرور ۲ گیگ کار می‌کند. نصب‌کننده مدل‌های کوچک فارسی و انگلیسی را در `/opt/zivoip/models` دانلود می‌کند. اگر دانلود از سرور ایران مسدود بود، پوشه‌های مدل را دستی در همین مسیر کپی کنید.
- **whisper.cpp**: دقت بهتر برای فارسی با مصرف CPU بیشتر. پس از ساخت whisper.cpp، متغیرهای `ASR_ENGINE=whisper` و `WHISPER_BIN` و `WHISPER_MODEL` را تنظیم کنید.

API تبدیل گفتار فقط از localhost (اسکریپت AGI) یا با هدر `X-ZiVoip-Token` پذیرفته می‌شود و nginx هم دسترسی اینترنتی به آن را می‌بندد.

</div>
