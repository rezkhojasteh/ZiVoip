# Installation guide

[English](#english) · [فارسی](#فارسی)

## English

### 1. Prepare the server

- Fresh **Ubuntu 22.04 or 24.04** server, root access, public IPv4.
- DNS: create an `A` record, for example `voip.example.com → <server IP>`, and wait until it resolves.
- Firewall / cloud security group: allow TCP 80, 443; UDP 5060; UDP 10000–20000.
- Have your Asiatech line ready: the **line number** and its **SIP password** ([ASIATECH.md](ASIATECH.md)).

### 2. Run the installer

```bash
sudo apt-get install -y git
git clone https://github.com/rezkhojasteh/ZiVoip.git
cd ZiVoip
sudo ./install.sh
```

Questions asked on a first install:

| Question | Notes |
|---|---|
| Domain | Must point to this server. Used for HTTPS and the browser phone. |
| Admin username / password | Empty password = a random one is generated and printed at the end. |
| Let's Encrypt e-mail | Empty = self-signed certificate (browsers will warn; the WebRTC phone needs a trusted certificate). |
| Public IP behind NAT | Only for servers whose network card has a private address (e.g. some cloud VMs). |
| SIP firewall | Recommended. Only the trunk provider may send SIP to UDP 5060. |
| Speech recognition | Installs Vosk and downloads the small Persian and English models (~100 MB). |

What the installer does:

1. Installs `asterisk`, sound packages, `nginx`, `python3-venv`, `ffmpeg`, `certbot`.
2. Copies the code to `/opt/zivoip` and creates a virtualenv in `/opt/zivoip/venv`.
3. Writes `/etc/zivoip/zivoip.env` with a random `ZIVOIP_SECRET_KEY`.
4. Backs up the Asterisk files it replaces to `/etc/asterisk/zivoip-backup-<date>/` and installs the files from `asterisk/`.
5. Creates the data folders `/var/lib/zivoip/{panel,smart-router}` (owned by `asterisk`).
6. Installs and starts `zivoip-panel`, `zivoip-smart-router` (and `zivoip-sip-firewall` if chosen).
7. Configures nginx with HTTPS and requests a Let's Encrypt certificate if an e-mail was given.

Non-interactive example:

```bash
sudo ZIVOIP_DOMAIN=voip.example.com ZIVOIP_ADMIN_USER=admin ZIVOIP_ADMIN_PASSWORD='S3cure-Pass' \
     ZIVOIP_LETSENCRYPT_EMAIL=you@example.com ZIVOIP_ENABLE_FIREWALL=y ZIVOIP_INSTALL_ASR=y \
     ./install.sh --yes
```

Use `--no-asr` to skip speech recognition entirely.

### 3. First login

Open `https://voip.example.com/` and sign in as the admin. Then follow
[ASIATECH.md](ASIATECH.md) to add the first line.

### Services and files

| Item | Location |
|---|---|
| Settings | `/etc/zivoip/zivoip.env` |
| Code | `/opt/zivoip` |
| Panel database | `/var/lib/zivoip/panel/voip_panel.db` |
| Smart Router data and knowledge base | `/var/lib/zivoip/smart-router/` (`services.json`, `smart_router.db`) |
| Generated Asterisk files | `/etc/asterisk/zivoip-*.conf` |
| Call log / recordings | `/var/log/asterisk/zivoip_calls.log`, `/var/spool/asterisk/monitor/<number>/` |
| Logs | `journalctl -u zivoip-panel`, `journalctl -u zivoip-smart-router`, `/var/log/asterisk/messages` |

```bash
sudo systemctl status zivoip-panel zivoip-smart-router asterisk nginx
```

### Upgrade

```bash
cd ZiVoip && git pull
sudo ./scripts/update.sh      # takes a backup, then re-runs install.sh --yes
```

Settings and data are kept. Asterisk base files are re-installed (the previous copies are backed up).

### Backup and restore

```bash
sudo /opt/zivoip/scripts/backup.sh            # -> /var/backups/zivoip/zivoip-<date>.tar.gz
```

The archive contains `/etc/zivoip`, both databases, the Smart Router knowledge base,
generated Asterisk files, uploaded prompts, hold music, recordings and the call log.
To restore on a new server: install ZiVoip, stop the services, extract the archive
(`tar -xzf ... -C /`, then copy the two `.db` files from the archive root into their
data folders), `chown -R asterisk:asterisk /var/lib/zivoip`, and start the services again.

### Admin password reset

```bash
sudo -u asterisk /opt/zivoip/venv/bin/python /opt/zivoip/panel/voip_panel_app.py set-admin-password admin 'New-Pass'
```

### Regenerate Asterisk files

```bash
sudo -u asterisk /opt/zivoip/venv/bin/python /opt/zivoip/panel/voip_panel_app.py regenerate
```

### Uninstall

```bash
sudo /opt/zivoip/scripts/uninstall.sh          # keeps data in /var/lib/zivoip and /etc/zivoip
sudo /opt/zivoip/scripts/uninstall.sh --purge  # removes data as well
```

Asterisk stays installed; the original configs are in `/etc/asterisk/zivoip-backup-*`.

---

<div dir="rtl">

## فارسی

### ۱. آماده‌سازی سرور

- سرور تازه **Ubuntu 22.04 یا 24.04** با دسترسی root و IPv4 عمومی.
- DNS: یک رکورد `A` بسازید، مثلا `voip.example.com ← IP سرور` و صبر کنید تا resolve شود.
- فایروال یا Security Group دیتاسنتر: TCP 80 و 443، UDP 5060 و UDP 10000 تا 20000 را باز کنید.
- اطلاعات خط آسیاتک را آماده داشته باشید: **شماره خط** و **رمز SIP** ([ASIATECH.md](ASIATECH.md)).

### ۲. اجرای نصب‌کننده

<div dir="ltr">

```bash
sudo apt-get install -y git
git clone https://github.com/rezkhojasteh/ZiVoip.git
cd ZiVoip
sudo ./install.sh
```

</div>

سوال‌های نصب اول:

| سوال | توضیح |
|---|---|
| دامنه | باید به همین سرور اشاره کند. برای HTTPS و تلفن تحت وب لازم است. |
| نام کاربری و رمز مدیر | اگر رمز را خالی بگذارید، رمز تصادفی ساخته و در پایان نمایش داده می‌شود. |
| ایمیل Let's Encrypt | خالی = گواهی خودامضا (مرورگر هشدار می‌دهد و تلفن وب به گواهی معتبر نیاز دارد). |
| IP عمومی پشت NAT | فقط برای سرورهایی که کارت شبکه‌شان IP خصوصی دارد (مثل بعضی VMهای ابری). |
| فایروال SIP | پیشنهاد می‌شود. فقط سرویس‌دهنده ترانک می‌تواند به UDP 5060 درخواست SIP بفرستد. |
| تشخیص گفتار | Vosk را نصب و مدل‌های کوچک فارسی و انگلیسی (حدود ۱۰۰ مگابایت) را دانلود می‌کند. |

کارهایی که نصب‌کننده انجام می‌دهد:

۱. نصب `asterisk`، بسته‌های صدا، `nginx`، `python3-venv`، `ffmpeg` و `certbot`.
۲. کپی کد در `/opt/zivoip` و ساخت virtualenv در `/opt/zivoip/venv`.
۳. ساخت فایل `/etc/zivoip/zivoip.env` با `ZIVOIP_SECRET_KEY` تصادفی.
۴. پشتیبان‌گیری از فایل‌های Asterisk که جایگزین می‌شوند در `/etc/asterisk/zivoip-backup-<تاریخ>/` و نصب فایل‌های پوشه `asterisk/`.
۵. ساخت پوشه‌های داده `/var/lib/zivoip/{panel,smart-router}` با مالکیت کاربر `asterisk`.
۶. نصب و اجرای سرویس‌های `zivoip-panel` و `zivoip-smart-router` (و `zivoip-sip-firewall` در صورت انتخاب).
۷. تنظیم nginx با HTTPS و دریافت گواهی Let's Encrypt اگر ایمیل داده باشید.

برای نصب بدون سوال، همان مثال بخش انگلیسی را با متغیرهای محیطی و `--yes` اجرا کنید. با `--no-asr` تشخیص گفتار نصب نمی‌شود.

### ۳. اولین ورود

آدرس `https://voip.example.com/` را باز کنید و با کاربر مدیر وارد شوید. سپس طبق [ASIATECH.md](ASIATECH.md) اولین خط را اضافه کنید.

### محل فایل‌ها

| مورد | مسیر |
|---|---|
| تنظیمات | `/etc/zivoip/zivoip.env` |
| کد | `/opt/zivoip` |
| دیتابیس پنل | `/var/lib/zivoip/panel/voip_panel.db` |
| داده و دانش مسیریاب هوشمند | `/var/lib/zivoip/smart-router/` |
| فایل‌های ساخته‌شده Asterisk | `/etc/asterisk/zivoip-*.conf` |
| لاگ تماس و فایل‌های ضبط | `/var/log/asterisk/zivoip_calls.log` و `/var/spool/asterisk/monitor/<شماره>/` |
| لاگ سرویس‌ها | `journalctl -u zivoip-panel` و `journalctl -u zivoip-smart-router` |

### به‌روزرسانی

<div dir="ltr">

```bash
cd ZiVoip && git pull
sudo ./scripts/update.sh
```

</div>

تنظیمات و داده‌ها حفظ می‌شوند و قبل از به‌روزرسانی پشتیبان گرفته می‌شود.

### پشتیبان‌گیری و بازگردانی

دستور `sudo /opt/zivoip/scripts/backup.sh` یک فایل در `/var/backups/zivoip/` می‌سازد که شامل تنظیمات، دو دیتابیس، دانش مسیریاب، فایل‌های Asterisk، صداهای آپلودی، موزیک انتظار، فایل‌های ضبط و لاگ تماس است. برای بازگردانی روی سرور جدید: ZiVoip را نصب کنید، سرویس‌ها را متوقف کنید، آرشیو را در `/` باز کنید، دو فایل `.db` را در پوشه داده خودشان کپی کنید، مالکیت `/var/lib/zivoip` را به `asterisk` بدهید و سرویس‌ها را دوباره اجرا کنید.

### بازنشانی رمز مدیر و ساخت دوباره فایل‌های Asterisk

از دستورهای `set-admin-password` و `regenerate` در بخش انگلیسی استفاده کنید.

### حذف

`sudo /opt/zivoip/scripts/uninstall.sh` سرویس‌ها و کد را حذف می‌کند و داده‌ها را نگه می‌دارد؛ با `--purge` داده‌ها هم پاک می‌شوند. خود Asterisk حذف نمی‌شود و تنظیمات اصلی آن در `/etc/asterisk/zivoip-backup-*` است.

</div>
