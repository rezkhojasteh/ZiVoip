(function () {
  const STORAGE_KEY = "zi_ai_router_lang";
  const faToEn = {
    "فارسی": "Persian",
    "انگلیسی": "English",
    "اپراتور": "Operator",
    "سرویس نامشخص": "Unknown Service",
    "فنی": "Technical",
    "مالی": "Financial",
    "فروش": "Sales",
    "مدیریت": "Management",
    "پشتیبانی عمومی": "General Support",
    "تست هوشمند": "Smart Test",
    "مسیریابی": "Routing",
    "دانش تشخیص": "Detection Knowledge",
    "صوت‌ها": "Audio Prompts",
    "اکانت‌ها": "Accounts",
    "درخواست‌ها": "Requests",
    "امتیاز اپراتورها": "Operator Ratings",
    "یادداشت‌ها": "Notes",
    "گزارش تماس": "Call Reports",
    "کدها": "Code",
    "خروج": "Logout",
    "سامانه تلفن ثابت ابری": "Cloud Landline System",
    "داشبورد سامانه هوشمند تلفن ثابت ابری": "Cloud Smart Landline Dashboard",
    "مدیریت مسیر تماس‌ها، درخواست‌ها، صوت‌های سیستم و گزارش‌ها در یک پنل واحد.": "Manage call routing, requests, system prompts, and reports from one panel.",
    "ASR: فعال": "ASR: Active",
    "ASR: نیازمند نصب مدل": "ASR: Model required",
    "زبان پیش‌فرض: فارسی": "Default language: Persian",
    "زبان پیش‌فرض: انگلیسی": "Default language: English",
    "تست متنی": "Text Test",
    "بدون تماس واقعی": "No live call",
    "تحلیل کن": "Analyze",
    "تست صوتی": "Voice Test",
    "میکروفون یا فایل": "Microphone or file",
    "زبان": "Language",
    "فایل صوتی": "Audio File",
    "شروع ضبط": "Start Recording",
    "شروع تماس": "Start Call",
    "توقف": "Stop",
    "برای تست آنلاین می‌توانید مستقیم از میکروفون مرورگر ضبط کنید.": "For online testing, record directly from the browser microphone.",
    "ارسال صوت و تحلیل": "Upload and Analyze",
    "تست تماس": "Call Test",
    "بدون ارسال پیامک": "No SMS sent",
    "تماس آزمایشی": "Test Call",
    "آماده شروع تماس": "Ready to start",
    "بعد از شروع، صوت خوش‌آمد پخش می‌شود و پاسخ شما با میکروفون مرورگر ضبط خواهد شد.": "After starting, the welcome prompt plays and your response is recorded through the browser microphone.",
    "۱ تایید": "1 Confirm",
    "۰ برگشت به IVR": "0 Return to IVR",
    "قطع تماس": "Hang Up",
    "ماتریس مسیریابی سرویس × واحد": "Service x Department Routing Matrix",
    "در هر خانه چند اپراتور را با کاما یا خط جدید وارد کنید.": "Enter one or more operators in each cell, separated by comma or new line.",
    "حداقل اطمینان": "Minimum Confidence",
    "زبان پیش‌فرض": "Default Language",
    "پایان گفتار بعد از سکوت": "Speech Ends After Silence",
    "حداکثر زمان ضبط مشکل": "Maximum Issue Recording Time",
    "انتظار شروع صحبت در Smart": "Smart No-Speech Timeout",
    "اگر کاربر بعد از خوش‌آمد تا این مدت جمله‌ای نگوید، Smart به IVR برمی‌گردد. حین مکالمه با اپراتور اعمال نمی‌شود.": "If the caller says nothing after the welcome prompt, Smart returns to IVR. It does not apply during operator calls.",
    "بی‌فعالیتی IVR": "IVR Inactivity",
    "برای منوی IVR/fallback است؛ روی تماس متصل‌شده به اپراتور اثر ندارد.": "Used for IVR/fallback menus; it does not affect calls connected to operators.",
    "سرعت قطع خوش‌آمد": "Welcome Interrupt Speed",
    "میلی‌ثانیه سکوت بعد از تشخیص صحبت؛ مقدار کمتر سریع‌تر ولی حساس‌تر است.": "Milliseconds of silence after speech detection; lower values are faster but more sensitive.",
    "حداقل زمان صحبت برای قطع خوش‌آمد": "Minimum Talk Time to Interrupt Welcome",
    "توقف ضبط با کلید ۱": "Stop recording with key 1",
    "ارسال پیامک ثبت درخواست": "Send request SMS",
    "API Key سامانه IPPanel": "IPPanel API Key",
    "شماره ارسال‌کننده پیامک": "SMS Sender Number",
    "شماره موبایل دریافت‌کننده": "Recipient Mobile Number",
    "کد پترن": "Pattern Code",
    "آدرس IPPanel": "IPPanel URL",
    "اپراتورها": "Operators",
    "روش تماس": "Ring Mode",
    "به ترتیب": "Sequential",
    "تصادفی": "Random",
    "ثانیه برای هر اپراتور": "Seconds per Operator",
    "مدت کل تلاش": "Total Retry Time",
    "ثبت درخواست": "Register Request",
    "پیامک ثبت درخواست": "Request SMS",
    "صوت تایید اختصاصی": "Custom Confirmation Prompt",
    "ضبط": "Record",
    "ضبط آماده ارسال است.": "Recording is ready to upload.",
    "در حال ضبط...": "Recording...",
    "در حال ضبط... {seconds} ثانیه": "Recording... {seconds} seconds",
    "در حال ضبط": "Recording",
    "دسترسی به میکروفون ممکن نشد:": "Could not access microphone:",
    "بدون فایل؛ انتقال مستقیم": "No file; direct transfer",
    "صوت ثبت درخواست اختصاصی": "Custom Request Prompt",
    "استفاده از صوت ثبت درخواست کلی": "Use the global request prompt",
    "ذخیره مسیریابی": "Save Routing",
    "دانش تشخیص": "Detection Knowledge",
    "سیستم فعلی با keyword scoring کار می‌کند. سرویس‌ها، واحدها و کلمات کلیدی را از اینجا تنظیم کنید.": "Configure services, departments, and weighted keywords here.",
    "نام فارسی": "Persian Name",
    "نام انگلیسی": "English Name",
    "کلمات کلیدی": "Keywords",
    "برای اهمیت بیشتر از وزن استفاده کنید: مثلا درگاه^3 یا هاست^2": "Use weights for priority, such as gateway^3 or hosting^2.",
    "واحدهای فعال این سرویس": "Active Departments",
    "حذف این سرویس": "Delete this service",
    "افزودن سرویس جدید": "Add New Service",
    "شناسه لاتین": "Latin ID",
    "واحدهای فعال": "Active Departments",
    "واحد": "Department",
    "فرمت وزن‌دار: مالی^2، تسویه^3": "Weighted format: billing^2, settlement^3",
    "حذف این واحد": "Delete this department",
    "افزودن واحد جدید": "Add New Department",
    "پیشنهاد کلمات از تماس‌ها": "Keyword Suggestions from Calls",
    "روی هر کلمه کلیک کنید تا به textarea فعال اضافه شود. برای اهمیت بیشتر بعد از اضافه شدن وزن بدهید، مثلا ^2.": "Click a word to add it to the active textarea. Add a weight afterward for priority, such as ^2.",
    "ذخیره دانش تشخیص": "Save Detection Knowledge",
    "صوت‌های سیستم": "System Prompts",
    "خوش‌آمد قبل از ضبط مشکل پخش می‌شود. صوت ثبت درخواست بعد از ثبت موفق درخواست پخش و تماس قطع می‌شود.": "The welcome prompt plays before recording the issue. The request prompt plays after successful request registration, then the call ends.",
    "خوش‌آمد": "Welcome",
    "صوت ثبت درخواست": "Request Registered Prompt",
    "صوت قبل از بازگشت به IVR": "Prompt Before Returning to IVR",
    "صوت عدم دسترسی اپراتورها": "Operators Unavailable Prompt",
    "صوت نظرسنجی اپراتور": "Operator Survey Prompt",
    "صوت تایید امتیازدهی": "Rating Confirmation Prompt",
    "ذخیره صوت‌ها": "Save Prompts",
    "اکانت‌ها و آدرس اتصال": "Accounts and Connection Address",
    "این آدرس را در پردازشگر خارجی پنل اصلی یا Asterisk همان سرور وارد کنید.": "Use this address in the main panel external processor or the server Asterisk.",
    "آدرس آماده برای خط فعلی": "Ready Address for Current Line",
    "API پردازش صوت": "Audio Processing API",
    "شماره خط جدید": "New Line Number",
    "عنوان": "Title",
    "نام کاربری": "Username",
    "رمز عبور": "Password",
    "دسترسی‌های اکانت جدید": "New Account Permissions",
    "تست": "Test",
    "دانش": "Knowledge",
    "گزارش": "Report",
    "لاگ‌ها": "Logs",
    "افزودن اکانت": "Add Account",
    "شماره": "Number",
    "آدرس Local": "Local Address",
    "دسترسی‌ها": "Permissions",
    "رمز جدید": "New Password",
    "ذخیره": "Save",
    "حذف": "Delete",
    "خط اصلی": "Primary Line",
    "آخرین تست‌ها و تماس‌ها": "Latest Tests and Calls",
    "حذف همه لاگ‌ها": "Delete All Logs",
    "زمان": "Time",
    "متن": "Text",
    "سرویس": "Service",
    "مقصد": "Destination",
    "اطمینان": "Confidence",
    "تشخیص": "Detection",
    "نتیجه": "Result",
    "اتصال": "Connected",
    "درخواست‌های ثبت‌شده همراه با صوت، متن و واحد تشخیص‌داده‌شده.": "Registered requests with audio, text, and detected department.",
    "حذف همه درخواست‌ها": "Delete All Requests",
    "تماس‌گیرنده": "Caller",
    "پیامک": "SMS",
    "صوت": "Audio",
    "ارسال شد": "Sent",
    "بعد از مکالمه، صوت نظرسنجی پخش می‌شود و کاربر با کلیدهای ۱ تا ۵ امتیاز می‌دهد.": "After the call, the survey prompt plays and the caller rates with keys 1 to 5.",
    "اپراتور": "Operator",
    "میانگین": "Average",
    "تعداد امتیاز": "Rating Count",
    "امتیاز": "Rating",
    "یادداشت‌های پژوهشی، تصمیم‌های فنی، ایده‌های بهبود و نکات ارائه پروژه.": "Research notes, technical decisions, improvement ideas, and presentation notes.",
    "متن یادداشت": "Note Text",
    "افزودن یادداشت": "Add Note",
    "متن استخراج‌شده، تشخیص نهایی، مقصد و وضعیت انتقال.": "Extracted text, final detection, destination, and transfer status.",
    "حذف همه گزارش‌ها": "Delete All Reports",
    "متنی ثبت نشده است.": "No text recorded.",
    "منتقل شد": "Transferred",
    "صوت تماس": "Call Audio",
    "ورود به پردازشگر هوشمند تماس": "Login to Smart Call Processor",
    "ورود": "Login",
    "آخرین کدهای سیستم هوشمند تماس": "Latest Smart Call System Code",
    "این بخش نسخه عمومی و آماده انتشار کدها را نشان می‌دهد. تنظیمات واقعی سرور، شماره‌ها، دامنه‌ها، فایل‌های nginx/Asterisk عملیاتی و secretها حذف یا نمونه‌سازی شده‌اند.": "This section shows the public, release-ready code. Real server settings, numbers, domains, operational nginx/Asterisk files, and secrets are removed or replaced with examples.",
    "دانلود tar.gz": "Download tar.gz",
    "دانلود همه": "Download All",
    "نتیجه تحلیل": "Analysis Result",
    "بازگشت": "Back",
    "تنظیم نشده": "Not Set",
    "رفتار تماس": "Call Behavior",
    "اتصال مستقیم": "Direct Transfer",
    "بازگشت به IVR فعلی": "Return to Current IVR",
    "ثبت درخواست": "Registering Request",
    "صوت ثبت درخواست پخش می‌شود و تماس آزمایشی پایان می‌یابد.": "The request prompt plays and the test call ends.",
    "درخواست ثبت شد": "Request Registered",
    "این تست بدون ارسال پیامک انجام شد.": "This test was completed without sending SMS.",
    "انتقال به اپراتور": "Transfer to Operator",
    "مقصد شبیه‌سازی‌شده:": "Simulated destination:",
    "بازگشت به IVR": "Return to IVR",
    "اطمینان کافی نبود یا کاربر تایید نکرد.": "Confidence was not sufficient or the caller did not confirm.",
    "در حال پردازش": "Processing",
    "صدا به همان مسیر تشخیص تماس ارسال شد.": "Audio was sent to the same call detection path.",
    "پردازش صوت ناموفق بود.": "Audio processing failed.",
    "نیاز به تایید": "Confirmation Required",
    "صوت تایید مقصد پخش شد. کلید ۱ یا ۰ را انتخاب کنید.": "The destination confirmation prompt played. Choose key 1 or 0.",
    "خطا در تست تماس": "Call Test Error",
    "در حال ضبط پاسخ": "Recording Response",
    "با سکوت طولانی یا قطع تماس، ضبط متوقف می‌شود.": "Recording stops after long silence or hangup.",
    "صحبت کاربر تشخیص داده شد و پخش خوش‌آمد متوقف شد.": "Caller speech was detected and the welcome prompt stopped.",
    "پخش خوش‌آمد": "Playing Welcome",
    "اگر حین خوش‌آمد صحبت کنید، پخش قطع و ضبط ادامه پیدا می‌کند.": "If you speak during the welcome prompt, playback stops and recording continues.",
    "خطا در شروع تست": "Start Test Error",
    "تماس آزمایشی قطع شد": "Test Call Ended",
    "هیچ پیامکی برای تست تماس ارسال نمی‌شود.": "No SMS is sent for call tests.",
    "دسترسی این اکانت به این بخش فعال نیست.": "This account does not have access to this section.",
    "این بخش فقط برای ادمین فعال است.": "This section is only available to admins.",
    "بیش از حد مجاز تلاش برای ورود انجام شده. یک ساعت بعد دوباره امتحان کنید.": "Too many login attempts. Try again in one hour.",
    "نام کاربری یا رمز عبور نادرست است.": "The username or password is incorrect.",
    "تنظیمات ذخیره شد.": "Settings saved.",
    "دانش تشخیص و ساختار سرویس‌ها ذخیره شد.": "Detection knowledge and service structure saved.",
    "یادداشت ذخیره شد.": "Note saved.",
    "یادداشت حذف شد.": "Note deleted.",
    "لاگ‌ها حذف شدند.": "Logs deleted.",
    "لاگ حذف شد.": "Log deleted.",
    "گزارش‌های تماس حذف شدند.": "Call reports deleted.",
    "گزارش تماس حذف شد.": "Call report deleted.",
    "درخواست‌ها حذف شدند.": "Requests deleted.",
    "درخواست حذف شد.": "Request deleted.",
    "اکانت جدید اضافه شد. برای فعال‌سازی تلفنی، Dialplan متناظر هم باید روی Asterisk مقصد include شود.": "New account added. To enable phone routing, include the matching dialplan on the destination Asterisk.",
    "دسترسی‌های اکانت ذخیره شد.": "Account permissions saved.",
    "اکانت خط اصلی حذف نمی‌شود.": "The primary line account cannot be deleted.",
    "اکانت حذف شد.": "Account deleted.",
    "فایل صوتی انتخاب نشده است.": "No audio file selected.",
    "فایل‌های صوتی ذخیره شدند.": "Audio files saved.",
    "متن قابل اتکا دریافت نشد؛ تماس باید به IVR فعلی برگردد.": "No reliable text was received; the call should return to the current IVR."
  };

  const placeholders = {
    "مثلا: هاستم قطع شده و دامنه بالا نمیاد": "Example: my hosting is down and the domain is not loading",
    "هر شماره با کاما یا خط جدید": "One number per line or comma",
    "حقوقی": "Legal",
    "نام مشتری یا کسب‌وکار": "Customer or business name",
    "خالی یعنی بدون تغییر": "Leave empty to keep unchanged",
    "مثلا معیار ارزیابی": "Example: evaluation criteria"
  };

  const confirms = {
    "این اکانت حذف شود؟": "Delete this account?",
    "همه لاگ‌ها حذف شوند؟": "Delete all logs?",
    "همه درخواست‌ها حذف شوند؟": "Delete all requests?",
    "این درخواست حذف شود؟": "Delete this request?",
    "همه گزارش‌های تماس حذف شوند؟": "Delete all call reports?",
    "این گزارش حذف شود؟": "Delete this report?"
  };

  function translateValue(value, lang) {
    if (!value || lang === "fa") return value;
    if (faToEn[value] || placeholders[value] || confirms[value]) {
      return faToEn[value] || placeholders[value] || confirms[value];
    }
    const routeMatch = value.match(/^اگر تشخیص سیستم به (.+) برسد\.$/);
    if (routeMatch) {
      const routeName = routeMatch[1]
        .split(" / ")
        .map((part) => translateValue(part, lang))
        .join(" / ");
      return `When detection resolves to ${routeName}.`;
    }
    const defaultLanguageMatch = value.match(/^زبان پیش‌فرض:\s*(.+)$/);
    if (defaultLanguageMatch) return `Default language: ${translateValue(defaultLanguageMatch[1], lang)}`;
    const summaryMatch = value.match(/^درخواست درباره (.+) و احتمالا واحد (.+) است\. اطمینان: ([0-9.]+)\. متن: (.*)$/);
    if (summaryMatch) {
      return `Request is about ${translateValue(summaryMatch[1], lang)} and likely ${translateValue(summaryMatch[2], lang)}. Confidence: ${summaryMatch[3]}. Text: ${summaryMatch[4]}`;
    }
    return value;
  }

  function translateTextNodes(root, lang) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const parent = node.parentElement;
        if (!parent || ["SCRIPT", "STYLE", "TEXTAREA", "PRE", "CODE"].includes(parent.tagName)) {
          return NodeFilter.FILTER_REJECT;
        }
        return node.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach((node) => {
      if (!node.__ziOriginal) node.__ziOriginal = node.nodeValue;
      const original = node.__ziOriginal.trim();
      const translated = translateValue(original, lang);
      node.nodeValue = node.__ziOriginal.replace(original, translated);
    });
  }

  function translateAttributes(lang) {
    document.querySelectorAll("[placeholder]").forEach((node) => {
      if (!node.dataset.ziOriginalPlaceholder) node.dataset.ziOriginalPlaceholder = node.getAttribute("placeholder");
      node.setAttribute("placeholder", translateValue(node.dataset.ziOriginalPlaceholder, lang));
    });
    document.querySelectorAll("[onsubmit]").forEach((node) => {
      if (!node.dataset.ziOriginalOnsubmit) node.dataset.ziOriginalOnsubmit = node.getAttribute("onsubmit");
      let value = node.dataset.ziOriginalOnsubmit;
      if (lang === "en") {
        Object.entries(confirms).forEach(([fa, en]) => {
          value = value.replace(fa, en);
        });
      }
      node.setAttribute("onsubmit", value);
    });
  }

  function applyLanguage(lang) {
    const selected = lang === "en" ? "en" : "fa";
    localStorage.setItem(STORAGE_KEY, selected);
    document.documentElement.lang = selected;
    document.documentElement.dir = selected === "en" ? "ltr" : "rtl";
    document.body.classList.toggle("is-ltr", selected === "en");
    translateTextNodes(document.body, selected);
    translateAttributes(selected);
    document.querySelectorAll("[data-lang-switch]").forEach((button) => {
      button.classList.toggle("active", button.dataset.langSwitch === selected);
    });
  }

  window.ZiI18n = {
    t(value) {
      const lang = localStorage.getItem(STORAGE_KEY) || "fa";
      return translateValue(value, lang);
    },
    applyLanguage
  };

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-lang-switch]").forEach((button) => {
      button.addEventListener("click", () => applyLanguage(button.dataset.langSwitch));
    });
    applyLanguage(localStorage.getItem(STORAGE_KEY) || "fa");
  });
})();
