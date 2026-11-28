"""ZiVoip panel: multi-tenant web panel for an Asterisk PBX connected to a SIP trunk
(prepared for the Asiatech cloud fixed-line service).

All deployment-specific values come from environment variables, normally loaded from
/etc/zivoip/zivoip.env (see .env.example in the repository).
"""
import hmac
import json
import os
import secrets
import random
import re
import shlex
import sqlite3
import shutil
import subprocess
import sys
from datetime import datetime
from datetime import timedelta
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


def load_env_file(path=None):
    """Load KEY=VALUE pairs into os.environ without overriding existing values.

    Asterisk runs this script (System()/AGI) without the systemd environment, so the
    shared configuration file is read here as well.
    """
    path = Path(path or os.environ.get("ZIVOIP_ENV_FILE", "/etc/zivoip/zivoip.env"))
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


load_env_file()

BASE_DIR = Path(__file__).resolve().parent
APP_DIR = Path(os.environ.get("ZIVOIP_PANEL_HOME", str(BASE_DIR)))
DATA_DIR = Path(os.environ.get("ZIVOIP_PANEL_DATA", str(APP_DIR / "data")))
TEMPLATE_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"
DB_PATH = DATA_DIR / "voip_panel.db"
PANEL_SCRIPT = Path(__file__).resolve()
PYTHON_BIN = os.environ.get("ZIVOIP_PYTHON", sys.executable or "/usr/bin/python3")
ASTERISK_CONF_DIR = Path(os.environ.get("ASTERISK_CONF_DIR", "/etc/asterisk"))
ASTERISK_SOUNDS_DIR = Path(os.environ.get("ASTERISK_SOUNDS_DIR", "/var/lib/asterisk/sounds"))
ASTERISK_CUSTOM_SOUNDS_DIR = ASTERISK_SOUNDS_DIR / "custom"
GENERATED_IVR_CONF = ASTERISK_CONF_DIR / "zivoip-generated-ivr.conf"
GENERATED_MOH_CONF = ASTERISK_CONF_DIR / "zivoip-generated-moh.conf"
IVR_SOUND_DIR = Path(os.environ.get("ZIVOIP_IVR_SOUND_DIR", str(ASTERISK_CUSTOM_SOUNDS_DIR / "zivoip")))
IVR_MOH_DIR = Path(os.environ.get("ZIVOIP_IVR_MOH_DIR", "/var/lib/asterisk/moh/zivoip"))
PANEL_CALL_LOG = Path(os.environ.get("ZIVOIP_CALL_LOG", "/var/log/asterisk/zivoip_calls.log"))
MONITOR_DIR = Path(os.environ.get("ZIVOIP_MONITOR_DIR", "/var/spool/asterisk/monitor"))
APP_NAME = os.environ.get("ZIVOIP_APP_NAME", "ZiVoip")
MAX_LOGIN_ATTEMPTS = int(os.environ.get("ZIVOIP_MAX_LOGIN_ATTEMPTS", "5"))
LOGIN_WINDOW_MINUTES = int(os.environ.get("ZIVOIP_LOGIN_WINDOW_MINUTES", "60"))
SIP_DOMAIN = os.environ.get("ZIVOIP_DOMAIN", "localhost")
SIP_WS_URL = os.environ.get("ZIVOIP_SIP_WS_URL", f"wss://{SIP_DOMAIN}/ws")
# SIP trunk provider. ZiVoip is prepared for the Asiatech cloud fixed-line service
# (https://asiatech.ir); any provider that uses username = DID registration works.
TRUNK_HOST = os.environ.get("ZIVOIP_TRUNK_HOST", "voip.asiatech.ir")
TRUNK_CONTEXT = "from-asiatech-inbound"
TIMEZONE = os.environ.get("ZIVOIP_TIMEZONE", "Asia/Tehran")
SMART_ROUTER_URL = os.environ.get("ZIVOIP_SMART_ROUTER_URL", "/smart-router/")
IPPANEL_BASE_URL = os.environ.get("IPPANEL_BASE_URL", "https://edge.ippanel.com/v1")
DEFAULT_SMS_GUIDE = "شماره ارسال‌کننده IPPanel، API Key و کد پترن را وارد کنید. در کد پترن باید متغیرهای from و to وجود داشته باشند."
DEFAULT_CONCURRENT_CALL_LIMIT = 3
EXTERNAL_ACTIONS = {"operator", "menu", "external"}
GENERATED_PJSIP_ACCOUNTS = ASTERISK_CONF_DIR / "zivoip-generated-pjsip.conf"


app = Flask(__name__, template_folder=str(TEMPLATE_DIR), static_folder=str(STATIC_DIR))
# The panel and the Smart Router share one signed session cookie (same secret and
# cookie name), which gives single sign-on across both apps.
_secret = os.environ.get("ZIVOIP_SECRET_KEY", "")
if not _secret:
    _secret = secrets.token_urlsafe(48)
    print("WARNING: ZIVOIP_SECRET_KEY is not set; sessions will reset on restart.", file=sys.stderr)
app.secret_key = _secret
app.config.update(
    SESSION_COOKIE_NAME=os.environ.get("ZIVOIP_SESSION_COOKIE", "zivoip_session"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ZIVOIP_COOKIE_SECURE", "1") == "1",
    MAX_CONTENT_LENGTH=int(os.environ.get("ZIVOIP_MAX_UPLOAD_MB", "32")) * 1024 * 1024,
)

CSRF_EXEMPT_ENDPOINTS = {"static", "favicon"}


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.before_request
def csrf_protect():
    if request.method in {"GET", "HEAD", "OPTIONS"} or request.endpoint in CSRF_EXEMPT_ENDPOINTS:
        return None
    expected = session.get("_csrf_token", "")
    sent = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token", "")
    if not expected or not sent or not hmac.compare_digest(expected, sent):
        abort(400, description="CSRF token missing or invalid. Reload the page and try again.")
    return None


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def run_cmd(cmd):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True)


def asterisk_db_put(number, key, value):
    cmd = f"asterisk -rx \"database put zivoip {number}/{key} {value}\""
    return run_cmd(cmd)


def sync_account_to_astdb(account):
    asterisk_db_put(account["number"], "active", int(account["active"]))
    asterisk_db_put(account["number"], "outbound_enabled", int(account["outbound_enabled"]))
    asterisk_db_put(account["number"], "recording_enabled", int(account["recording_enabled"]))
    asterisk_db_put(account["number"], "storage_limit_mb", int(account["storage_limit_mb"]))
    asterisk_db_put(account["number"], "concurrent_call_limit", int(account["concurrent_call_limit"] or 0))


def client_ip():
    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def login_attempts_exceeded(username):
    window_start = (datetime.utcnow() - timedelta(minutes=LOGIN_WINDOW_MINUTES)).isoformat()
    row = get_db().execute(
        """
        SELECT COUNT(*) AS failures
        FROM login_attempts
        WHERE attempted_at >= ?
          AND success = 0
          AND (ip_address = ? OR (? != '' AND username = ?))
        """,
        (window_start, client_ip(), username, username),
    ).fetchone()
    return (row["failures"] if row else 0) >= MAX_LOGIN_ATTEMPTS


def record_login_attempt(username, success):
    get_db().execute(
        """

        INSERT INTO login_attempts (username, ip_address, attempted_at, success)

        VALUES (?, ?, ?, ?)

        """,
        (username, client_ip(), datetime.utcnow().isoformat(), 1 if success else 0),
    )
    get_db().commit()


def require_login(role=None):
    if "user_id" not in session:
        return redirect(url_for("login"))
    if role and session.get("role") != role:
        return redirect(url_for("login"))
    return None


def require_panel_permission(permission=None):
    if "user_id" not in session:
        return redirect(url_for("login"))
    if session.get("role") == "admin":
        return None
    if session.get("role") not in {"user", "colleague"}:
        return redirect(url_for("login"))
    if permission and not has_permission(permission):
        flash("برای این بخش دسترسی ندارید.", "error")
        return redirect(url_for("user_dashboard"))
    return None



def has_permission(permission):
    if session.get("role") == "user":
        return True
    permissions = session.get("permissions") or {}
    return bool(permissions.get(permission))


def current_account_number():
    return session.get("account_number") or session.get("user_id")


def normalize_digits(value):
    digit_map = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return (value or "").translate(digit_map)


def normalize_phone_number(value):
    cleaned = "".join(ch for ch in normalize_digits(value).strip() if ch.isdigit() or ch == "+")
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    return cleaned


def iran_mobile_local_number(value):
    digits = "".join(ch for ch in normalize_digits(value).strip() if ch.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    # Some call logs contain repeated country prefixes, e.g. 98989120000000.
    while digits.startswith("98") and len(digits) > 11 and digits[2:].startswith("9"):
        digits = digits[2:]
    if digits.startswith("98") and len(digits) == 12 and digits[2] == "9":
        return "0" + digits[2:]
    if digits.startswith("9") and len(digits) == 10:
        return "0" + digits
    if digits.startswith("0") and len(digits) == 11 and digits[1] == "9":
        return digits
    return ""


def phone_match_keys(value):
    normalized = normalize_phone_number(value)
    digits = "".join(ch for ch in normalized if ch.isdigit())
    keys = {item for item in {normalized, normalized.lstrip("+"), digits} if item}
    local = iran_mobile_local_number(value)
    if local:
        national = local[1:]
        keys.update({local, national, f"98{national}", f"+98{national}"})
    return keys


def display_contact_phone(value):
    return iran_mobile_local_number(value) or normalize_phone_number(value)


def normalize_sip_resource(value):
    text = normalize_digits(value or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._~:+@/%-]{3,180}", text):
        return ""
    return text


def external_dial_target(resource):
    text = normalize_sip_resource(resource)
    if not text:
        return ""
    tech = text.split("/", 1)[0].upper() if "/" in text else ""
    if tech in {"PJSIP", "SIP", "LOCAL", "IAX2", "DAHDI"}:
        return text
    return f"PJSIP/{text}"


def normalize_webhook_url(value):
    text = (value or "").strip()
    if not text:
        return ""
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return text[:500]


def slugify_ivr_id(value, fallback="menu"):
    text = normalize_digits(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_-]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-_")
    return text or fallback


def safe_ivr_identifier(value, fallback="menu"):
    cleaned = slugify_ivr_id(value, fallback)
    if cleaned and cleaned[0].isdigit():
        cleaned = f"{fallback}-{cleaned}"
    return cleaned or fallback


def db_to_bool(value, default=False):
    if value is None:
        return default
    return bool(int(value))


def ivr_menu_sound_path(account_number, menu_id):
    return IVR_SOUND_DIR / account_number / menu_id / "welcome.wav"


def ivr_menu_moh_dir(account_number, menu_id):
    return IVR_MOH_DIR / account_number / menu_id


def ivr_menu_moh_file(account_number, menu_id):
    return ivr_menu_moh_dir(account_number, menu_id) / "hold.wav"


def ivr_system_sound_path(account_number, kind):
    return IVR_SOUND_DIR / account_number / "_system" / f"{kind}.wav"



def valid_system_sound_kinds():
    return {"unavailable", "survey", "survey_thanks"}


def sounds_relative_path(file_path):
    try:
        return str(Path(file_path).resolve().relative_to(ASTERISK_SOUNDS_DIR.resolve())).replace("\\", "/")
    except Exception:
        return ""


def existing_prompt_rel(account):
    candidate = (ASTERISK_CUSTOM_SOUNDS_DIR / f"{Path(account['greeting_file']).stem}.wav")
    if candidate.exists():
        prompt_rel = sounds_relative_path(candidate)
        return prompt_rel[:-4] if prompt_rel.endswith(".wav") else prompt_rel
    return f"custom/{Path(account['greeting_file']).stem}"


def convert_audio_to_wav(source_path, target_path):
    target_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(source_path),
            "-ac",
            "1",
            "-ar",
            "8000",
            "-sample_fmt",
            "s16",
            str(target_path),
        ]
        proc = subprocess.run(cmd, text=True, capture_output=True)
        if proc.returncode == 0 and target_path.exists():
            return True, ""
        return False, (proc.stderr or proc.stdout or "ffmpeg failed").strip()

    sox = shutil.which("sox")
    if sox:
        cmd = [
            sox,
            str(source_path),
            "-c",
            "1",
            "-r",
            "8000",
            str(target_path),
        ]
        proc = subprocess.run(cmd, text=True, capture_output=True)
        if proc.returncode == 0 and target_path.exists():
            return True, ""
        return False, (proc.stderr or proc.stdout or "sox failed").strip()

    return False, "ffmpeg یا sox روی سرور نصب نیست."


def default_ivr_config(account):
    primary = normalize_phone_number(account["primary_destination"])
    secondary = normalize_phone_number(account["secondary_destination"])
    zero = normalize_phone_number(account["zero_destination"])
    operator_numbers = [value for value in [primary, secondary, zero] if value]
    if not operator_numbers:
        operator_numbers = [normalize_phone_number(account["outbound_callerid"]) or account["number"]]
    return {
        "version": 1,
        "default_menu_id": "main",
        "no_input_timeout": 60,
        "time_rules": [],
        "global_external": {
            "enabled": False,
            "external_sip": "",
            "webhook_url": "",
            "timeout": 60,
        },
        "survey": {
            "enabled": False,
        },
        "menus": [
            {
                "id": "main",
                "title": "منوی اصلی",
                "entries": [
                    {
                        "id": "entry-1",
                        "digit": "1",
                        "action": "operator",
                        "target_menu_id": "",
                        "operator_numbers": operator_numbers[:1],
                        "external_sip": "",
                        "webhook_url": "",
                        "ring_mode": "sequential",
                        "ring_timeout": 10,
                        "retry_seconds": 60,
                        "operator_attempts": 1,
                    },
                    {
                        "id": "entry-2",
                        "digit": "2",
                        "action": "operator",
                        "target_menu_id": "",
                        "operator_numbers": operator_numbers[1:2] or operator_numbers[:1],
                        "external_sip": "",
                        "webhook_url": "",
                        "ring_mode": "sequential",
                        "ring_timeout": 10,
                        "retry_seconds": 60,
                        "operator_attempts": 1,
                    },
                    {
                        "id": "entry-0",
                        "digit": "0",
                        "action": "operator",
                        "target_menu_id": "",
                        "operator_numbers": operator_numbers[2:3] or operator_numbers[:1],
                        "external_sip": "",
                        "webhook_url": "",
                        "ring_mode": "sequential",
                        "ring_timeout": 10,
                        "retry_seconds": 60,
                        "operator_attempts": 1,
                    },
                ],
            }
        ],
    }


def normalize_ivr_config(account, config):
    base = default_ivr_config(account)
    if not isinstance(config, dict):
        return base
    try:
        no_input_timeout = int(normalize_digits(str(config.get("no_input_timeout", base.get("no_input_timeout", 60)))) or 60)
    except (TypeError, ValueError):
        no_input_timeout = 60
    normalized = {
        "version": int(config.get("version") or 1),
        "default_menu_id": safe_ivr_identifier(config.get("default_menu_id") or base["default_menu_id"], base["default_menu_id"]),
        "no_input_timeout": max(5, min(no_input_timeout, 300)),
        "time_rules": [],
        "global_external": {
            "enabled": False,
            "external_sip": "",
            "webhook_url": "",
            "timeout": 60,
        },
        "survey": {
            "enabled": bool((config.get("survey") or {}).get("enabled")) if isinstance(config.get("survey") or {}, dict) else False,
        },
        "menus": [],
    }
    raw_global_external = config.get("global_external") or {}
    if isinstance(raw_global_external, dict):
        global_timeout = raw_global_external.get("timeout", 60)
        try:
            global_timeout = max(10, min(int(global_timeout), 300))
        except (TypeError, ValueError):

            global_timeout = 60
        global_external_sip = normalize_sip_resource(raw_global_external.get("external_sip", ""))
        global_webhook_url = normalize_webhook_url(raw_global_external.get("webhook_url", ""))
        normalized["global_external"] = {
            "enabled": bool(raw_global_external.get("enabled")) and bool(global_external_sip or global_webhook_url),
            "external_sip": global_external_sip,
            "webhook_url": global_webhook_url,
            "timeout": global_timeout,
        }
    raw_rules = config.get("time_rules") or []

    if isinstance(raw_rules, list):
        for rule in raw_rules:
            if not isinstance(rule, dict):
                continue
            start = normalize_digits(rule.get("start", "")).strip()
            end = normalize_digits(rule.get("end", "")).strip()
            menu_id = safe_ivr_identifier(rule.get("menu_id") or "", base["default_menu_id"])
            label = (rule.get("label") or "").strip()
            if re.fullmatch(r"\d{1,2}:\d{2}", start) and re.fullmatch(r"\d{1,2}:\d{2}", end):
                normalized["time_rules"].append(
                    {
                        "label": label or menu_id,
                        "start": start,
                        "end": end,
                        "menu_id": menu_id,
                    }
                )
    raw_menus = config.get("menus") or []
    if isinstance(raw_menus, dict):
        raw_menus = list(raw_menus.values())
    if not isinstance(raw_menus, list):
        raw_menus = []
    seen_ids = set()
    for menu in raw_menus:
        if not isinstance(menu, dict):
            continue
        menu_id = safe_ivr_identifier(menu.get("id") or menu.get("menu_id") or "", f"menu-{len(seen_ids)+1}")
        if menu_id in seen_ids:
            continue
        seen_ids.add(menu_id)
        title = (menu.get("title") or menu_id).strip()
        entries = []
        raw_entries = menu.get("entries") or []
        if isinstance(raw_entries, list):
            for index, entry in enumerate(raw_entries):
                if not isinstance(entry, dict):
                    continue
                digit = normalize_digits(entry.get("digit", "")).strip()
                action = entry.get("action", "operator")
                target_menu_id = safe_ivr_identifier(entry.get("target_menu_id") or "", "")
                operator_numbers = []
                raw_numbers = entry.get("operator_numbers") or []
                if isinstance(raw_numbers, list):
                    for item in raw_numbers:
                        number = normalize_phone_number(item)
                        if number:
                            operator_numbers.append(number)
                timeout = entry.get("ring_timeout", 10)
                try:
                    timeout = max(1, min(int(timeout), 60))
                except (TypeError, ValueError):
                    timeout = 10
                legacy_attempts = entry.get("operator_attempts", 1)
                try:
                    legacy_attempts = max(1, min(int(legacy_attempts), 20))
                except (TypeError, ValueError):
                    legacy_attempts = 1
                retry_seconds = entry.get("retry_seconds", legacy_attempts * timeout)
                try:
                    retry_seconds = max(timeout, min(int(retry_seconds), 600))
                except (TypeError, ValueError):
                    retry_seconds = max(timeout, legacy_attempts * timeout)
                attempts = max(1, min((retry_seconds + timeout - 1) // timeout, 60))
                ring_mode = entry.get("ring_mode", "sequential")
                if ring_mode not in {"sequential", "random"}:
                    ring_mode = "sequential"
                action = entry.get("action", "operator")
                if action not in EXTERNAL_ACTIONS:
                    action = "operator"
                entries.append(
                    {
                        "id": safe_ivr_identifier(entry.get("id") or f"{menu_id}-{index+1}", f"{menu_id}-{index+1}"),
                        "digit": digit[:1],
                        "action": action,
                        "target_menu_id": target_menu_id,
                        "operator_numbers": operator_numbers,
                        "external_sip": normalize_sip_resource(entry.get("external_sip", "")),
                        "webhook_url": normalize_webhook_url(entry.get("webhook_url", "")),
                        "ring_mode": ring_mode,
                        "ring_timeout": timeout,
                        "retry_seconds": retry_seconds,
                        "operator_attempts": attempts,
                    }
                )
        if not entries:
            entries = default_ivr_config(account)["menus"][0]["entries"]
        normalized["menus"].append({"id": menu_id, "title": title, "entries": entries})
    if not normalized["menus"]:
        return base
    if normalized["default_menu_id"] not in {menu["id"] for menu in normalized["menus"]}:
        normalized["default_menu_id"] = normalized["menus"][0]["id"]
    return normalized


def load_ivr_config(account_number):
    db = get_db()
    account = fetch_account(account_number)
    if not account:
        return None
    row = db.execute("SELECT config_json FROM ivr_configs WHERE account_number = ?", (account_number,)).fetchone()
    if not row:
        config = default_ivr_config(account)
        db.execute(
            "INSERT INTO ivr_configs (account_number, config_json, updated_at) VALUES (?, ?, ?)",
            (account_number, json.dumps(config, ensure_ascii=False), datetime.utcnow().isoformat()),
        )
        db.commit()
        refresh_generated_ivr_files()
        return config
    try:
        parsed = json.loads(row["config_json"] or "{}")
    except json.JSONDecodeError:
        parsed = {}
    config = normalize_ivr_config(account, parsed)
    if json.dumps(config, ensure_ascii=False, sort_keys=True) != json.dumps(parsed, ensure_ascii=False, sort_keys=True):
        db.execute(
            "UPDATE ivr_configs SET config_json = ?, updated_at = ? WHERE account_number = ?",
            (json.dumps(config, ensure_ascii=False), datetime.utcnow().isoformat(), account_number),
        )
        db.commit()
        refresh_generated_ivr_files()
    return config


def save_ivr_config(account_number, config):
    account = fetch_account(account_number)
    if not account:
        return False
    normalized = normalize_ivr_config(account, config)
    db = get_db()
    db.execute(
        """

        INSERT INTO ivr_configs (account_number, config_json, updated_at)

        VALUES (?, ?, ?)

        ON CONFLICT(account_number) DO UPDATE SET config_json = excluded.config_json, updated_at = excluded.updated_at

        """,
        (account_number, json.dumps(normalized, ensure_ascii=False), datetime.utcnow().isoformat()),
    )
    db.commit()
    refresh_generated_ivr_files()
    reload_asterisk_dialplan()
    reload_asterisk_moh()
    return True


def load_all_ivr_configs(connection=None):
    conn = connection or sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        accounts = conn.execute("SELECT * FROM accounts ORDER BY number").fetchall()
        configs = {}
        for row in conn.execute("SELECT * FROM ivr_configs").fetchall():
            try:
                configs[row["account_number"]] = json.loads(row["config_json"] or "{}")
            except json.JSONDecodeError:
                configs[row["account_number"]] = {}
        return accounts, configs
    finally:
        if connection is None:
            conn.close()


def render_menu_prompt_rel(account, menu):
    preview = ivr_menu_sound_path(account["number"], menu["id"])
    if preview.exists():
        prompt_rel = sounds_relative_path(preview)
        return prompt_rel[:-4] if prompt_rel.endswith(".wav") else prompt_rel
    if menu["id"] == "main":
        return existing_prompt_rel(account)
    return ""


def render_hold_music_dir(account_number, menu_id):
    hold_file = ivr_menu_moh_file(account_number, menu_id)
    if hold_file.exists():
        return str(hold_file.parent)
    return ""



def render_system_sound_rel(account_number, kind):
    target = ivr_system_sound_path(account_number, kind)
    if target.exists():
        return str(target.with_suffix(""))
    return ""


def build_operator_sequence(numbers, ring_mode):
    numbers = [normalize_phone_number(number) for number in numbers if normalize_phone_number(number)]
    if not numbers:
        return []
    if ring_mode == "random":
        order = numbers[:]
        random.shuffle(order)
        return order
    return numbers


def ivr_route_display(entry):
    if entry.get("action") == "menu":
        target = entry.get("target_menu_id") or "-"
        return f"منو: {target}"
    if entry.get("action") == "external":
        target = entry.get("external_sip") or entry.get("webhook_url") or "-"
        return f"پردازشگر خارجی: {target}"
    numbers = [normalize_phone_number(number) for number in entry.get("operator_numbers") or []]
    numbers = [number for number in numbers if number]
    return "، ".join(numbers) if numbers else "-"


def build_ivr_menu_assets(account, config):
    assets = []
    main_menu_id = safe_ivr_identifier(config.get("default_menu_id"), "main")
    for menu in config.get("menus", []):
        menu_id = menu["id"]
        welcome_target = ivr_menu_sound_path(account["number"], menu_id)
        welcome_exists = welcome_target.exists()
        if not welcome_exists and menu_id == main_menu_id:
            fallback = ASTERISK_CUSTOM_SOUNDS_DIR / f"{Path(account['greeting_file']).stem}.wav"
            welcome_exists = fallback.exists()
        assets.append(
            {
                "id": menu_id,
                "title": menu.get("title") or menu_id,
                "welcome_url": url_for("admin_ivr_audio", number=account["number"], menu_id=menu_id, kind="welcome"),
                "hold_url": url_for("admin_ivr_audio", number=account["number"], menu_id=menu_id, kind="hold"),
                "welcome_exists": welcome_exists,
                "hold_exists": ivr_menu_moh_file(account["number"], menu_id).exists(),
                "entries": [
                    {
                        "digit": entry.get("digit", ""),
                        "display_target": ivr_route_display(entry),
                        "action": entry.get("action", "operator"),
                    }
                    for entry in menu.get("entries", [])
                ],
            }
        )
    return assets


def update_ivr_main_routes(config, routes):
    normalized_routes = {}
    for digit, number in routes.items():
        digit = normalize_digits(digit).strip()[:2]
        number = normalize_phone_number(number)
        if digit and number:
            normalized_routes[digit] = number
    main_menu_id = safe_ivr_identifier(config.get("default_menu_id"), "main")
    menus = config.get("menus") or []
    for menu in menus:
        if menu.get("id") != main_menu_id:
            continue
        updated_entries = []
        for entry in menu.get("entries") or []:
            digit = normalize_digits(entry.get("digit", "")).strip()[:2]
            if entry.get("action") == "operator" and digit in normalized_routes:
                entry = dict(entry)
                entry["operator_numbers"] = [normalized_routes[digit]]
            updated_entries.append(entry)
        menu["entries"] = updated_entries
        break
    return config


def process_ivr_audio_upload(account, menu_id, kind, upload):
    source_name = secure_filename(upload.filename or "audio")
    temp_source = DATA_DIR / "tmp" / f"{account['number']}-{menu_id}-{kind}-{int(datetime.utcnow().timestamp())}-{source_name}"
    temp_source.parent.mkdir(parents=True, exist_ok=True)
    upload.save(temp_source)
    if kind == "welcome":
        target = ivr_menu_sound_path(account["number"], menu_id)
    elif kind == "hold":
        target = ivr_menu_moh_file(account["number"], menu_id)
    elif kind in valid_system_sound_kinds():
        target = ivr_system_sound_path(account["number"], kind)
    else:
        return False, "نوع فایل صوتی معتبر نیست."
    ok, error = convert_audio_to_wav(temp_source, target)
    try:
        temp_source.unlink(missing_ok=True)
    except OSError:
        pass
    return ok, error


def write_if_changed(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.write_text(content, encoding="utf-8")
    return True


def ensure_include_line(path, include_line):
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    included_path = Path(include_line.split(None, 1)[-1]).name
    if included_path in text:
        return False
    text = text.rstrip() + "\n\n" + include_line + "\n"
    path.write_text(text, encoding="utf-8")
    return True


def reload_asterisk_dialplan():
    run_cmd("asterisk -rx 'dialplan reload'")


def reload_asterisk_moh():
    run_cmd("asterisk -rx 'module reload res_musiconhold.so'")


def generated_pjsip_for_account(account):
    number = account["number"]
    sip_password = account["sip_password"]
    web_username = account["webrtc_username"] or f"web{number}"
    web_password = account["webrtc_password"]
    label = account["label"]
    return [
        f"; account {number}",
        f"[reg-{number}]",
        "type=registration",
        "transport=transport-udp",
        f"outbound_auth=auth-{number}",

        f"server_uri=sip:{TRUNK_HOST}",
        f"client_uri=sip:{number}@{TRUNK_HOST}",
        f"contact_user={number}",
        "retry_interval=60",
        "forbidden_retry_interval=300",
        "expiration=300",
        "auth_rejection_permanent=no",
        "",
        f"[auth-{number}]",
        "type=auth",
        "auth_type=userpass",
        f"username={number}",
        f"password={sip_password}",
        "",
        f"[aor-{number}]",
        "type=aor",
        f"contact=sip:{TRUNK_HOST}",
        "qualify_frequency=60",
        "",
        f"[{number}]",
        "type=endpoint",
        "transport=transport-udp",
        f"context={TRUNK_CONTEXT}",
        "disallow=all",
        "allow=alaw,ulaw",
        f"outbound_auth=auth-{number}",
        f"aors=aor-{number}",
        f"from_user={number}",
        f"from_domain={TRUNK_HOST}",
        "direct_media=no",
        "rtp_symmetric=yes",
        "rewrite_contact=yes",
        "force_rport=yes",
        "dtmf_mode=rfc4733",
        "identify_by=username,ip",
        "timers=no",
        "",
        f"[identify-{number}]",
        "type=identify",
        f"endpoint={number}",
        f"match={TRUNK_HOST}",
        "",
        f"[outbound-{number}]",
        "type=endpoint",
        "transport=transport-udp",
        "disallow=all",
        "allow=alaw,ulaw",
        f"outbound_auth=auth-{number}",
        f"from_user={number}",
        f"from_domain={TRUNK_HOST}",
        "direct_media=no",
        "rtp_symmetric=yes",
        "rewrite_contact=yes",
        "force_rport=yes",
        "dtmf_mode=rfc4733",
        "timers=no",
        "",
        f"[{web_username}-auth]",
        "type=auth",
        "auth_type=userpass",
        f"username={web_username}",
        f"password={web_password}",
        "",
        f"[{web_username}]",
        "type=aor",
        "max_contacts=2",
        "remove_existing=yes",
        "qualify_frequency=30",
        "",
        f"[{web_username}]",
        "type=endpoint",
        "transport=transport-ws",
        f"context=panel-out-{number}",
        "disallow=all",
        "allow=alaw,ulaw",
        f"auth={web_username}-auth",
        f"aors={web_username}",
        f"callerid=\"{label} Web\" <{number}>",
        "webrtc=yes",
        "use_avpf=yes",
        "media_encryption=dtls",
        "dtls_auto_generate_cert=yes",
        "rtcp_mux=yes",
        "ice_support=yes",
        "dtmf_mode=rfc4733",
        "direct_media=no",
        "rtp_symmetric=yes",
        "rewrite_contact=yes",
        "force_rport=yes",
        "identify_by=username,ip",
        "timers=no",
        "media_use_received_transport=yes",
        "tos_audio=ef",
        "",
    ]


def refresh_generated_pjsip_files(accounts=None):
    if accounts is None:
        accounts = fetch_accounts()
    lines = ["; generated by ZiVoip (panel/voip_panel_app.py) - do not edit by hand", ""]
    for account in accounts:
        lines.extend(generated_pjsip_for_account(account))
    changed = write_if_changed(GENERATED_PJSIP_ACCOUNTS, "\n".join(lines).rstrip() + "\n")
    include_changed = ensure_include_line(ASTERISK_CONF_DIR / "pjsip.conf", f"#include {GENERATED_PJSIP_ACCOUNTS}")
    if changed or include_changed:
        run_cmd("asterisk -rx 'pjsip reload'")


def refresh_generated_ivr_files():
    accounts, configs = load_all_ivr_configs()
    ivr_lines = [
        "; generated by voip_panel_app.py",
        "[panel-call-limit]",
        "exten => s,1,Set(PANEL_ACCOUNT=${ARG1})",
        f" same => n,Set(PANEL_LIMIT=${{IF($[\"${{DB(zivoip/${{PANEL_ACCOUNT}}/concurrent_call_limit)}}\"=\"\"]?{DEFAULT_CONCURRENT_CALL_LIMIT}:${{DB(zivoip/${{PANEL_ACCOUNT}}/concurrent_call_limit)}})}})",
        " same => n,Set(PANEL_LIMIT_STATUS=ok)",
        f" same => n,ExecIf($[${{PANEL_LIMIT}} <= 0]?Set(PANEL_LIMIT={DEFAULT_CONCURRENT_CALL_LIMIT}))",
        " same => n,Set(PANEL_CURRENT=${GROUP_COUNT(zivoip-${PANEL_ACCOUNT})})",
        " same => n,GotoIf($[${PANEL_CURRENT} >= ${PANEL_LIMIT}]?busy)",
        " same => n,Set(GROUP()=zivoip-${PANEL_ACCOUNT})",
        " same => n(done),Return()",
        " same => n(busy),Set(PANEL_LIMIT_STATUS=busy)",
        " same => n,Return()",
        "",
    ]
    moh_lines = [
        "; generated by voip_panel_app.py",
        "[general]",
        "",
    ]
    for account in accounts:
        account_number = account["number"]
        raw_config = configs.get(account_number)
        config = normalize_ivr_config(account, raw_config)
        configs[account_number] = config
        if raw_config is None or json.dumps(raw_config, ensure_ascii=False, sort_keys=True) != json.dumps(config, ensure_ascii=False, sort_keys=True):
            conn = sqlite3.connect(DB_PATH)
            conn.execute(
                """

                INSERT INTO ivr_configs (account_number, config_json, updated_at)

                VALUES (?, ?, ?)

                ON CONFLICT(account_number) DO UPDATE SET config_json = excluded.config_json, updated_at = excluded.updated_at

                """,
                (account_number, json.dumps(config, ensure_ascii=False), datetime.utcnow().isoformat()),
            )
            conn.commit()
            conn.close()
        if True:
            ivr_lines.extend(
                [
                    f"[{TRUNK_CONTEXT}]",
                    f"exten => {account_number},1,NoOp(Incoming trunk DID {account_number})",
                    f" same => n,Gosub(panel-call-log,s,1({account_number},incoming,${{CALLERID(num)}},{account_number},-))",
                    f" same => n,Goto(panel-ivr-entry-{account_number},s,1)",
                    "",
                    f"[panel-out-{account_number}]",
                    f"exten => _X.,1,NoOp(Panel outbound via {account_number} to ${{EXTEN}})",
                    f" same => n,Gosub(panel-outbound-check,s,1({account_number}))",
                    f" same => n,Gosub(panel-recording-policy,s,1({account_number},outgoing))",
                    f" same => n,Set(CALLERID(num)={account_number})",
                    f" same => n,Gosub(panel-call-log,s,1({account_number},outgoing,{account_number},${{EXTEN}},-))",
                    f" same => n,Dial(PJSIP/outbound-{account_number}/sip:${{EXTEN}}@{TRUNK_HOST},300,t)",
                    " same => n,Hangup()",
                    # Numbers typed in international format from the browser phone.
                    "exten => _+98X.,1,Goto(0${EXTEN:3},1)",
                    "exten => _+X.,1,Goto(00${EXTEN:1},1)",
                    "",
                ]
            )
        default_menu_id = safe_ivr_identifier(config.get("default_menu_id"), "main")
        menu_map = {menu["id"]: menu for menu in config["menus"]}
        unavailable_prompt_rel = render_system_sound_rel(account_number, "unavailable")
        survey_prompt_rel = render_system_sound_rel(account_number, "survey")
        survey_thanks_prompt_rel = render_system_sound_rel(account_number, "survey_thanks")
        survey_enabled = bool((config.get("survey") or {}).get("enabled")) and bool(survey_prompt_rel)
        ivr_lines.extend(
            [
                f"[panel-ivr-entry-{account_number}]",
                "exten => s,1,NoOp(IVR entry for account %s)" % account_number,
                " same => n,Gosub(panel-call-limit,s,1(%s))" % account_number,
                " same => n,GotoIf($[\"${PANEL_LIMIT_STATUS}\"=\"busy\"]?busy)",
                " same => n,Gosub(panel-inbound-policy,s,1(%s))" % account_number,
            ]
        )
        global_external = config.get("global_external") or {}
        if global_external.get("enabled"):
            external_sip = normalize_sip_resource(global_external.get("external_sip", ""))
            webhook_url = normalize_webhook_url(global_external.get("webhook_url", ""))
            try:
                timeout = max(10, min(int(global_external.get("timeout") or 60), 300))
            except (TypeError, ValueError):
                timeout = 60
            if external_sip or webhook_url:
                ivr_lines.append(f" same => n,Gosub(panel-call-log,s,1({account_number},incoming,${{CALLERID(num)}},{external_sip or webhook_url},external))")
                if webhook_url:
                    ivr_lines.append(
                        " same => n,System(%s %s external-hook %s \"${CALLERID(num)}\" external %s \"${UNIQUEID}\" &)"
                        % (
                            shlex.quote(PYTHON_BIN),
                            shlex.quote(str(PANEL_SCRIPT)),
                            shlex.quote(account_number),
                            shlex.quote(webhook_url),
                        )
                    )
                if external_sip:
                    dial_target = external_dial_target(external_sip)
                    if str(dial_target).startswith("Local/s@zi-ai-router-"):
                        timeout = max(timeout, 900)
                        ivr_lines.append(f" same => n,Dial({dial_target},{timeout})")
                    else:
                        ivr_lines.append(f" same => n,Dial({dial_target},{timeout},m)")
                ivr_lines.extend(
                    [
                        " same => n,Playback(vm-nobodyavail)",
                        " same => n,Hangup()",
                    ]
                )
        for rule in config.get("time_rules", []):
            target_menu = menu_map.get(rule["menu_id"])
            if not target_menu:
                continue
            ivr_lines.append(
                " same => n,GotoIfTime(%s-%s,*,*,*,%s?panel-ivr-%s-%s,s,1)"
                % (rule["start"], rule["end"], TIMEZONE, account_number, target_menu["id"])
            )
        ivr_lines.extend(
            [
                " same => n,Goto(panel-ivr-%s-%s,s,1)" % (account_number, default_menu_id),
                " same => n(busy),Playback(all-circuits-busy-now)",
                " same => n,Hangup()",
                "",
                # Entry point used by the Smart Router when it falls back to the
                # normal IVR; it skips the call limit and the global processor.
                f"[panel-ivr-{account_number}-fallback]",
                "exten => s,1,NoOp(Fallback IVR for account %s)" % account_number,
                " same => n,Goto(panel-ivr-%s-%s,s,1)" % (account_number, default_menu_id),
                "",
                f"[panel-operator-unavailable-{account_number}]",
                "exten => s,1,NoOp(Operators unavailable for account %s)" % account_number,
            ]
        )
        if unavailable_prompt_rel:
            ivr_lines.append(f" same => n,Playback({unavailable_prompt_rel})")
        else:
            # Exhausted/no-answer operators are not the same as a saturated
            # account.  Reserve all-circuits-busy-now for the real call-limit
            # branch above so callers are not given a misleading diagnosis.
            ivr_lines.append(" same => n,Playback(vm-nobodyavail)")
        ivr_lines.extend(
            [
                " same => n,Hangup()",
                "",
                f"[panel-operator-survey-{account_number}]",
                "exten => s,1,NoOp(Operator survey for account %s)" % account_number,
                f" same => n,Goto({'ask' if survey_enabled else 'done'})",
                " same => n(ask),Set(TIMEOUT(digit)=8)",
                " same => n,Answer()",
                " same => n,StopMusicOnHold()",
                f" same => n,Read(PANEL_RATING,{survey_prompt_rel or 'beep'},1,,1,30)",
                " same => n,GotoIf($[\"${PANEL_RATING}\" >= \"1\" & \"${PANEL_RATING}\" <= \"5\"]?save:done)",
                f" same => n(save),System({PYTHON_BIN} {PANEL_SCRIPT} save-rating {account_number} \"${{UNIQUEID}}\" \"${{PANEL_OPERATOR_NUMBER}}\" \"${{CALLERID(num)}}\" \"${{PANEL_PRESSED_KEY}}\" \"${{PANEL_RATING}}\" &)",
            ]
        )
        if survey_thanks_prompt_rel:
            ivr_lines.append(f" same => n,Playback({survey_thanks_prompt_rel})")
        ivr_lines.extend(
            [
                " same => n(done),Hangup()",
                "",
                f"[panel-mark-answered-{account_number}]",
                "exten => s,1,NoOp(Mark panel operator call answered)",
                " same => n,Set(MASTER_CHANNEL(PANEL_CALL_ANSWERED)=1)",
                " same => n,Return()",
                "",
            ]
        )
        for menu in config["menus"]:
            menu_id = menu["id"]
            prompt_rel = render_menu_prompt_rel(account, menu)
            music_dir = render_hold_music_dir(account_number, menu_id)
            moh_class = f"ivr_{account_number}_{menu_id}"
            if music_dir:
                moh_lines.extend(
                    [
                        f"[{moh_class}]",
                        "mode=files",
                        f"directory={music_dir}",
                        "sort=alpha",
                        "",
                    ]
                )
            ivr_lines.extend(
                [
                    f"[panel-ivr-{account_number}-{menu_id}]",
                    "exten => s,1,Set(TIMEOUT(digit)=3)",
                    " same => n,Set(TIMEOUT(response)=10)",
                    " same => n,Answer()",
                ]
            )
            if prompt_rel:
                ivr_lines.append(f" same => n,Background({prompt_rel})")
            ivr_lines.extend(
                [
                    f" same => n,WaitExten({max(5, min(int(config.get('no_input_timeout') or 60), 300))})",
                    "exten => t,1,Hangup()",
                    "exten => i,1,Playback(invalid)",
                    " same => n,Goto(s,1)",
                ]
            )
            for entry in menu["entries"]:
                digit = entry["digit"]
                if entry["action"] == "menu":
                    target_menu_id = entry["target_menu_id"] or default_menu_id
                    ivr_lines.extend(
                        [
                            f"exten => {digit},1,NoOp(Route to menu {target_menu_id})",
                            f" same => n,Goto(panel-ivr-{account_number}-{target_menu_id},s,1)",
                        ]
                    )
                    continue
                if entry["action"] == "external":
                    external_sip = normalize_sip_resource(entry.get("external_sip", ""))
                    webhook_url = normalize_webhook_url(entry.get("webhook_url", ""))
                    timeout = max(5, min(60, int(entry["ring_timeout"] or 30)))
                    ivr_lines.append(f"exten => {digit},1,NoOp(Route to external processor from {menu_id})")
                    ivr_lines.append(f" same => n,Gosub(panel-call-log,s,1({account_number},incoming,${{CALLERID(num)}},{external_sip or webhook_url},{digit}))")
                    if webhook_url:
                        ivr_lines.append(
                            " same => n,System(%s %s external-hook %s \"${CALLERID(num)}\" %s %s \"${UNIQUEID}\" &)"
                            % (
                                shlex.quote(PYTHON_BIN),
                                shlex.quote(str(PANEL_SCRIPT)),
                                shlex.quote(account_number),
                                shlex.quote(digit),
                                shlex.quote(webhook_url),
                            )
                        )
                    if external_sip:
                        dial_target = external_dial_target(external_sip)
                        ivr_lines.append(f" same => n,Dial({dial_target},{timeout},m)")
                    ivr_lines.extend([" same => n,Playback(vm-nobodyavail)", " same => n,Goto(s,1)", ""])
                    continue
                numbers = build_operator_sequence(entry["operator_numbers"], entry["ring_mode"])
                timeout = max(5, min(60, int(entry["ring_timeout"] or 30)))
                retry_seconds = max(timeout, min(int(entry.get("retry_seconds") or ((entry.get("operator_attempts") or 1) * timeout) or timeout), 600))
                attempts = max(1, min((retry_seconds + timeout - 1) // timeout, 60))
                # Keep each tenant/menu on its own MOH class.  The old branches
                # below hard-coded plain `m`, which silently selected the global
                # default music even when the user had uploaded a hold track.
                dial_options = f"m({moh_class})g" if music_dir else "mg"
                primary_target = numbers[0] if numbers else ""
                ivr_lines.append(f"exten => {digit},1,NoOp(Route to operator from {menu_id})")
                ivr_lines.append(f" same => n,Set(PANEL_PRESSED_KEY={digit})")
                ivr_lines.append(f" same => n,Gosub(panel-call-log,s,1({account_number},incoming,${{CALLERID(num)}},{primary_target},{digit}))")
                ivr_lines.append(f" same => n,System({PYTHON_BIN} {PANEL_SCRIPT} sms-send {account_number} \"${{CALLERID(num)}}\" {digit} {primary_target} &)")
                if not numbers:
                    ivr_lines.extend([f" same => n,Goto(panel-operator-unavailable-{account_number},s,1)", ""])
                    continue
                if entry["ring_mode"] == "random" and len(numbers) > 1:
                    ivr_lines.append(f" same => n,Goto(panel-ivr-{account_number}-{menu_id},rand-{digit}-1,1)")
                    for attempt in range(1, attempts + 1):
                        next_target = f"panel-operator-unavailable-{account_number},s,1" if attempt == attempts else f"panel-ivr-{account_number}-{menu_id},rand-{digit}-{attempt + 1},1"
                        ivr_lines.extend([f"exten => rand-{digit}-{attempt},1,NoOp(Random operator selector attempt {attempt} of {attempts})"])
                        ivr_lines.append(f" same => n,Set(PANEL_RANDOM_INDEX=${{RAND(1,{len(numbers)})}})")
                        for idx, _ in enumerate(numbers, start=1):
                            ivr_lines.append(f" same => n,GotoIf($[${{PANEL_RANDOM_INDEX}}={idx}]?panel-ivr-{account_number}-{menu_id},try-{digit}-{attempt}-{idx},1)")
                        ivr_lines.extend([f" same => n,Goto({next_target})", ""])
                        for idx, _ in enumerate(numbers, start=1):
                            ivr_lines.extend([f"exten => try-{digit}-{attempt}-{idx},1,NoOp(Random operator attempt {attempt} of {attempts} order {idx})"])
                            number = numbers[idx - 1]
                            ivr_lines.append(f" same => n,Set(PANEL_OPERATOR_NUMBER={number})")
                            ivr_lines.append(" same => n,Set(PANEL_CALL_ANSWERED=0)")
                            ivr_lines.append(f" same => n,Dial(PJSIP/outbound-{account_number}/sip:{number}@{TRUNK_HOST},{timeout},{dial_options}U(panel-mark-answered-{account_number}^s^1))")
                            ivr_lines.append(f" same => n,Set(PANEL_ANSWEREDTIME=${{IF($[\"${{ANSWEREDTIME}}\"=\"\"]?0:${{ANSWEREDTIME}})}})")
                            ivr_lines.append(f" same => n,NoOp(Post-Dial status=${{DIALSTATUS}} answeredtime=${{PANEL_ANSWEREDTIME}} marker=${{PANEL_CALL_ANSWERED}})")
                            ivr_lines.append(f" same => n,GotoIf($[\"${{PANEL_CALL_ANSWERED}}\"=\"1\"]?panel-operator-survey-{account_number},s,1)")
                            ivr_lines.append(f" same => n,GotoIf($[${{PANEL_ANSWEREDTIME}} > 0]?panel-operator-survey-{account_number},s,1)")
                            ivr_lines.append(f" same => n,GotoIf($[\"${{DIALSTATUS}}\"=\"ANSWER\"]?panel-operator-survey-{account_number},s,1)")
                            if attempt < attempts:
                                ivr_lines.append(" same => n,Wait(2)")
                            ivr_lines.extend([f" same => n,Goto({next_target})", ""])
                else:
                    for attempt in range(1, attempts + 1):
                        number = numbers[(attempt - 1) % len(numbers)]
                        ivr_lines.append(f" same => n,NoOp(Operator attempt {attempt} of {attempts})")
                        ivr_lines.append(f" same => n,Set(PANEL_OPERATOR_NUMBER={number})")
                        ivr_lines.append(" same => n,Set(PANEL_CALL_ANSWERED=0)")
                        ivr_lines.append(f" same => n,Dial(PJSIP/outbound-{account_number}/sip:{number}@{TRUNK_HOST},{timeout},{dial_options}U(panel-mark-answered-{account_number}^s^1))")
                        ivr_lines.append(f" same => n,Set(PANEL_ANSWEREDTIME=${{IF($[\"${{ANSWEREDTIME}}\"=\"\"]?0:${{ANSWEREDTIME}})}})")
                        ivr_lines.append(f" same => n,NoOp(Post-Dial status=${{DIALSTATUS}} answeredtime=${{PANEL_ANSWEREDTIME}} marker=${{PANEL_CALL_ANSWERED}})")
                        ivr_lines.append(f" same => n,GotoIf($[\"${{PANEL_CALL_ANSWERED}}\"=\"1\"]?panel-operator-survey-{account_number},s,1)")
                        ivr_lines.append(f" same => n,GotoIf($[${{PANEL_ANSWEREDTIME}} > 0]?panel-operator-survey-{account_number},s,1)")
                        ivr_lines.append(f" same => n,GotoIf($[\"${{DIALSTATUS}}\"=\"ANSWER\"]?panel-operator-survey-{account_number},s,1)")
                        if attempt < attempts:
                            ivr_lines.append(" same => n,Wait(2)")
                    ivr_lines.extend([f" same => n,Goto(panel-operator-unavailable-{account_number},s,1)", ""])
            ivr_lines.extend(
                [
                    "exten => hang,1,Hangup()",
                    "",
                ]
            )
    numbers = [account["number"] for account in accounts]
    if numbers:
        # Some trunks deliver the DID as 0XXXXXXXXXX, 98XXXXXXXXXX, +98..., or only
        # in the To header with an empty request URI. Map all of them to the account.
        catch_s = [
            f"[{TRUNK_CONTEXT}]",
            "exten => s,1,NoOp(Inbound trunk call without DID)",
            " same => n,Set(ZIVOIP_TO=${PJSIP_HEADER(read,To)})",
        ]
        catch_x = [
            "exten => _X.,1,NoOp(Inbound trunk call with unmatched DID ${EXTEN})",
        ]
        for number in numbers:
            catch_s.append(f' same => n,GotoIf($["${{REGEX("{number}" ${{ZIVOIP_TO}})}}" = "1"]?{number},1)')
            catch_x.append(f' same => n,GotoIf($["${{REGEX("{number}$" ${{EXTEN}})}}" = "1"]?{number},1)')
        catch_s.append(" same => n,Hangup()")
        catch_x.append(" same => n,Hangup()")
        ivr_lines.extend(catch_s + catch_x + ["exten => _+X.,1,Goto(${EXTEN:1},1)", ""])
    write_if_changed(GENERATED_IVR_CONF, "\n".join(ivr_lines).rstrip() + "\n")
    write_if_changed(GENERATED_MOH_CONF, "\n".join(moh_lines).rstrip() + "\n")


def app_setting(key, default=""):
    row = get_db().execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_app_setting(key, value):
    db = get_db()
    db.execute(
        """

        INSERT INTO app_settings (key, value, updated_at)

        VALUES (?, ?, ?)

        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at

        """,
        (key, value, datetime.utcnow().isoformat()),
    )
    db.commit()


def sms_guide_text():
    text = app_setting("sms_guide_text", "").strip()
    return text or DEFAULT_SMS_GUIDE


def load_sms_config(account_number):
    account = fetch_account(account_number)
    if not account:
        return None
    return {
        "enabled": bool(account["sms_enabled"]),
        "api_key": (account["sms_api_key"] or "").strip(),
        "sender_number": normalize_phone_number(account["sms_sender_number"]),
        "admin_mobile": normalize_phone_number(account["sms_admin_mobile"]),
        "pattern_code": (account["sms_pattern_code"] or "").strip(),
        "guide_text": sms_guide_text(),
    }


def send_ippanel_pattern_sms(api_key, sender_number, recipient_number, pattern_code, params):
    payload = json.dumps(
        {
            "sending_type": "pattern",
            "from_number": sender_number,
            "code": pattern_code,
            "recipients": [recipient_number],
            "params": params,
        }
    ).encode("utf-8")
    request_obj = urllib.request.Request(
        f"{IPPANEL_BASE_URL}/api/send",
        data=payload,
        headers={
            "Authorization": api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request_obj, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def process_sms_notification(account_number, from_number, to_suffix, selected_target=""):
    config = load_sms_config(account_number)
    if not config or not config["enabled"]:
        return False
    if not (config["api_key"] and config["sender_number"] and config["admin_mobile"] and config["pattern_code"]):
        return False
    from_value = normalize_phone_number(from_number) or "نامشخص"
    selected_key = "" if not to_suffix or to_suffix == "incoming" else str(to_suffix).strip()
    to_value = account_number if not selected_key else f"{account_number} - {selected_key}"
    params = {"from": from_value, "to": to_value, "target": str(selected_target or "").strip() or "-"}
    try:
        response = send_ippanel_pattern_sms(
            config["api_key"],
            config["sender_number"],
            config["admin_mobile"],
            config["pattern_code"],
            params,
        )
        meta = response.get("meta", {}) if isinstance(response, dict) else {}
        return bool(meta.get("status", True))
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, json.JSONDecodeError, TimeoutError):
        return False


def send_external_call_webhook(account_number, caller, digit, webhook_url, uniqueid=""):
    webhook_url = normalize_webhook_url(webhook_url)
    if not webhook_url:
        return False
    payload = json.dumps(
        {
            "account_number": account_number,
            "caller": normalize_phone_number(caller) or caller or "",
            "digit": digit or "",
            "uniqueid": uniqueid or "",
            "timestamp": datetime.utcnow().isoformat(),
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request_obj = urllib.request.Request(
        webhook_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "ZiVoip-IVR/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request_obj, timeout=5) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError, TimeoutError):
        return False


def save_call_rating(account_number, uniqueid, operator_number, caller_number, pressed_key, rating):
    account_number = normalize_digits(account_number).strip()
    uniqueid = (uniqueid or "").strip()
    operator_number = normalize_phone_number(operator_number)
    caller_number = normalize_phone_number(caller_number) or (caller_number or "").strip()
    pressed_key = normalize_digits(pressed_key or "").strip()[:10]
    try:
        rating = int(normalize_digits(str(rating)))
    except (TypeError, ValueError):
        return False
    if not account_number or not uniqueid or not operator_number or rating < 1 or rating > 5:
        return False
    now = datetime.utcnow().isoformat()
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """

            CREATE TABLE IF NOT EXISTS call_ratings (

                id INTEGER PRIMARY KEY AUTOINCREMENT,

                account_number TEXT NOT NULL,

                uniqueid TEXT NOT NULL,

                operator_number TEXT NOT NULL,

                caller_number TEXT NOT NULL DEFAULT '',

                pressed_key TEXT NOT NULL DEFAULT '',

                rating INTEGER NOT NULL,

                created_at TEXT NOT NULL,

                active INTEGER NOT NULL DEFAULT 1,

                UNIQUE(account_number, uniqueid, operator_number)

            )

            """
        )
        conn.execute(
            """

            INSERT INTO call_ratings (account_number, uniqueid, operator_number, caller_number, pressed_key, rating, created_at, active)

            VALUES (?, ?, ?, ?, ?, ?, ?, 1)

            ON CONFLICT(account_number, uniqueid, operator_number) DO UPDATE SET

                caller_number = excluded.caller_number,

                pressed_key = excluded.pressed_key,

                rating = excluded.rating,

                created_at = excluded.created_at,

                active = 1

            """,
            (account_number, uniqueid, operator_number, caller_number, pressed_key, rating, now),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    cur = db.cursor()
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS admin_users (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            username TEXT NOT NULL UNIQUE,

            password_plain TEXT NOT NULL,

            password_hash TEXT NOT NULL,

            updated_at TEXT NOT NULL

        )

        """
    )
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS accounts (

            number TEXT PRIMARY KEY,

            label TEXT NOT NULL,

            web_username TEXT NOT NULL UNIQUE,

            web_password_plain TEXT NOT NULL,

            web_password_hash TEXT NOT NULL,

            sip_password TEXT NOT NULL,

            webrtc_username TEXT NOT NULL DEFAULT '',

            webrtc_password TEXT NOT NULL DEFAULT '',

            greeting_file TEXT NOT NULL,

            active INTEGER NOT NULL DEFAULT 1,

            outbound_enabled INTEGER NOT NULL DEFAULT 1,

            recording_enabled INTEGER NOT NULL DEFAULT 0,

            storage_limit_mb INTEGER NOT NULL DEFAULT 50,

            concurrent_call_limit INTEGER NOT NULL DEFAULT 3,

            sms_enabled INTEGER NOT NULL DEFAULT 0,

            sms_api_key TEXT NOT NULL DEFAULT '',

            sms_sender_number TEXT NOT NULL DEFAULT '',

            sms_admin_mobile TEXT NOT NULL DEFAULT '',

            sms_pattern_code TEXT NOT NULL DEFAULT '',

            outbound_callerid TEXT NOT NULL,

            primary_destination TEXT NOT NULL,

            secondary_destination TEXT,

            zero_destination TEXT,

            notes TEXT NOT NULL DEFAULT '',

            created_at TEXT NOT NULL,

            updated_at TEXT NOT NULL

        )

        """
    )
    columns = {row[1] for row in cur.execute("PRAGMA table_info(accounts)").fetchall()}
    if "webrtc_username" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN webrtc_username TEXT NOT NULL DEFAULT ''")
    if "webrtc_password" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN webrtc_password TEXT NOT NULL DEFAULT ''")
    if "sms_enabled" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN sms_enabled INTEGER NOT NULL DEFAULT 0")
    if "concurrent_call_limit" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN concurrent_call_limit INTEGER NOT NULL DEFAULT 3")
    if "sms_api_key" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN sms_api_key TEXT NOT NULL DEFAULT ''")
    if "sms_sender_number" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN sms_sender_number TEXT NOT NULL DEFAULT ''")
    if "sms_admin_mobile" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN sms_admin_mobile TEXT NOT NULL DEFAULT ''")
    if "sms_pattern_code" not in columns:
        cur.execute("ALTER TABLE accounts ADD COLUMN sms_pattern_code TEXT NOT NULL DEFAULT ''")
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS outbound_requests (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            account_number TEXT NOT NULL,

            destination TEXT NOT NULL,

            requested_at TEXT NOT NULL,

            status TEXT NOT NULL,

            details TEXT NOT NULL DEFAULT ''

        )

        """
    )
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS login_attempts (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            username TEXT NOT NULL,

            ip_address TEXT NOT NULL,

            attempted_at TEXT NOT NULL,

            success INTEGER NOT NULL DEFAULT 0

        )

        """
    )
    cur.execute(
        """


        CREATE TABLE IF NOT EXISTS app_settings (

            key TEXT PRIMARY KEY,

            value TEXT NOT NULL DEFAULT '',

            updated_at TEXT NOT NULL

        )

        """
    )
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS ivr_configs (

            account_number TEXT PRIMARY KEY,

            config_json TEXT NOT NULL DEFAULT '{}',

            updated_at TEXT NOT NULL

        )

        """
    )
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS contacts (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            account_number TEXT NOT NULL,

            name TEXT NOT NULL,

            phone TEXT NOT NULL,

            notes TEXT NOT NULL DEFAULT '',

            created_at TEXT NOT NULL,

            updated_at TEXT NOT NULL,

            UNIQUE(account_number, phone)

        )

        """
    )
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS colleagues (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            account_number TEXT NOT NULL,

            username TEXT NOT NULL UNIQUE,

            display_name TEXT NOT NULL,

            password_plain TEXT NOT NULL,

            password_hash TEXT NOT NULL,

            permissions_json TEXT NOT NULL DEFAULT '{}',

            active INTEGER NOT NULL DEFAULT 1,

            created_at TEXT NOT NULL,

            updated_at TEXT NOT NULL

        )

        """
    )
    cur.execute(
        """

        CREATE TABLE IF NOT EXISTS call_ratings (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            account_number TEXT NOT NULL,

            uniqueid TEXT NOT NULL,

            operator_number TEXT NOT NULL,

            caller_number TEXT NOT NULL DEFAULT '',

            pressed_key TEXT NOT NULL DEFAULT '',

            rating INTEGER NOT NULL,

            created_at TEXT NOT NULL,

            active INTEGER NOT NULL DEFAULT 1,


            UNIQUE(account_number, uniqueid, operator_number)

        )

        """
    )
    now = datetime.utcnow().isoformat()

    admin = cur.execute("SELECT id FROM admin_users LIMIT 1").fetchone()
    if not admin:
        # No default password is shipped. The installer passes ZIVOIP_ADMIN_PASSWORD;
        # otherwise a random one is generated and written to a root-only file.
        admin_user = os.environ.get("ZIVOIP_ADMIN_USER", "admin").strip() or "admin"
        admin_password = os.environ.get("ZIVOIP_ADMIN_PASSWORD", "").strip()
        generated = False
        if not admin_password:
            admin_password = secrets.token_urlsafe(12)
            generated = True
        cur.execute(
            """
            INSERT INTO admin_users (username, password_plain, password_hash, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (admin_user, "", generate_password_hash(admin_password), now),
        )
        if generated:
            note = DATA_DIR / "initial-admin-password.txt"
            note.write_text(f"username={admin_user}\npassword={admin_password}\n", encoding="utf-8")
            note.chmod(0o600)
            print(f"Created admin user '{admin_user}'. Initial password saved in {note}", file=sys.stderr)
    guide_row = cur.execute("SELECT key FROM app_settings WHERE key = 'sms_guide_text'").fetchone()
    if not guide_row:
        cur.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
            ("sms_guide_text", DEFAULT_SMS_GUIDE, now),
        )
    db.commit()
    cur.execute("UPDATE accounts SET concurrent_call_limit = ? WHERE concurrent_call_limit IS NULL OR concurrent_call_limit <= 0", (DEFAULT_CONCURRENT_CALL_LIMIT,))
    db.commit()
    rows = cur.execute("SELECT * FROM accounts").fetchall()
    for row in rows:
        ivr_row = cur.execute("SELECT account_number FROM ivr_configs WHERE account_number = ?", (row["number"],)).fetchone()
        if not ivr_row:
            cur.execute(
                "INSERT INTO ivr_configs (account_number, config_json, updated_at) VALUES (?, ?, ?)",
                (row["number"], json.dumps(default_ivr_config(row), ensure_ascii=False), now),
            )
    db.commit()
    db.close()
    refresh_generated_ivr_files()
    refresh_generated_pjsip_files(rows)
    for row in rows:
        sync_account_to_astdb(row)


def fetch_accounts():
    return get_db().execute("SELECT * FROM accounts ORDER BY number").fetchall()


def fetch_account(number):
    return get_db().execute("SELECT * FROM accounts WHERE number = ?", (number,)).fetchone()


def gregorian_to_jalali(gy, gm, gd):
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    if gm > 2:
        gy2 = gy + 1
    else:
        gy2 = gy
    days = (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400) - 80 + gd + g_d_m[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


def tehran_jalali_display(value):
    if not value:
        return ""
    dt = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(value, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        return value
    jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{jy:04d}/{jm:02d}/{jd:02d} - {dt.hour:02d}:{dt.minute:02d}"


def calls_for_account(number):
    calls = []
    by_uniqueid = {}
    if PANEL_CALL_LOG.exists():
        with PANEL_CALL_LOG.open(encoding="utf-8", errors="ignore") as handle:
            for line in reversed(handle.readlines()):
                raw = line.strip()
                if not raw:
                    continue
                parts = raw.split("|")
                if len(parts) < 8:
                    continue
                timestamp, uniqueid, account, direction, source, target, pressed_key, recording_rel = parts[:8]
                if account != number:
                    continue
                recording_rel = recording_rel.strip()
                recording_path = MONITOR_DIR / recording_rel if recording_rel else None
                if (not recording_path or not recording_path.exists()) and uniqueid:
                    matches = sorted((MONITOR_DIR / number).glob(f"*-{direction}-{uniqueid}.wav"))
                    if matches:
                        recording_path = matches[0]
                        recording_rel = str(recording_path.relative_to(MONITOR_DIR))
                call = {
                    "uniqueid": uniqueid,
                    "timestamp": timestamp,
                    "account": account,
                    "direction": direction,
                    "source": source or "",
                    "target": target or "",
                    "pressed_key_raw": pressed_key or "",
                    "time_display": tehran_jalali_display(timestamp),
                    "direction_label": "ورودی" if direction == "incoming" else "خروجی",
                    "from_number": source or "-",
                    "to_number": target or "-",
                    "pressed_key": pressed_key or "-",
                    "recording_rel": recording_rel if recording_path and recording_path.exists() and recording_path.stat().st_size > 1024 else "",
                }
                if uniqueid and uniqueid in by_uniqueid:
                    existing = by_uniqueid[uniqueid]
                    if existing.get("pressed_key") == "-" and call.get("pressed_key") != "-":
                        existing["pressed_key_raw"] = call.get("pressed_key_raw", "")
                        existing["pressed_key"] = call.get("pressed_key", "-")
                        existing["target"] = call.get("target", existing.get("target", ""))
                        existing["to_number"] = call.get("to_number", existing.get("to_number", "-"))
                    if not existing.get("recording_rel") and call.get("recording_rel"):
                        existing["recording_rel"] = call["recording_rel"]
                    continue
                calls.append(call)
                if uniqueid:
                    by_uniqueid[uniqueid] = call
    link_child_leg_recordings(calls)
    return calls

def link_child_leg_recordings(calls, window_seconds=900):
    # Operator legs of an incoming call run on a Local channel with their own uniqueid, and
    # older log lines name a recording that was never written for that leg. The recording
    # belongs to the parent row: same caller and direction, started shortly before.
    from datetime import datetime as _dt
    def parse_ts(value):
        try:
            return _dt.strptime(value, "%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError):
            return None
    parents = [(parse_ts(c["timestamp"]), c) for c in calls if c["direction"] == "incoming" and c.get("pressed_key_raw") in ("", "-", "external")]
    for call in calls:
        if call.get("recording_rel") or not call.get("source") or call["direction"] != "incoming":
            continue
        call_dt = parse_ts(call["timestamp"])
        if call_dt is None:
            continue
        best = None
        for parent_dt, parent in parents:
            if parent is call or parent_dt is None or parent["source"] != call["source"]:
                continue
            diff = (call_dt - parent_dt).total_seconds()
            if 0 <= diff <= window_seconds and (best is None or diff < best[0]):
                best = (diff, parent)
        # Only the nearest parent is this call's; an older one belongs to an earlier call.
        if best and best[1].get("recording_rel"):
            call["recording_rel"] = best[1]["recording_rel"]


def recent_calls_for(number, limit=20):
    return calls_for_account(number)[:max(int(limit or 0), 0)]


def contacts_for_account(number):
    return get_db().execute(
        "SELECT * FROM contacts WHERE account_number = ? ORDER BY updated_at DESC, id DESC",
        (number,),
    ).fetchall()


def search_contacts_for_account(number, query="", limit=200):
    query = (query or "").strip()
    if query:
        like = f"%{query}%"
        return get_db().execute(
            """

            SELECT * FROM contacts

            WHERE account_number = ? AND (name LIKE ? OR phone LIKE ? OR notes LIKE ?)

            ORDER BY updated_at DESC, id DESC

            LIMIT ?

            """,
            (number, like, like, like, int(limit)),
        ).fetchall()
    return get_db().execute(
        "SELECT * FROM contacts WHERE account_number = ? ORDER BY updated_at DESC, id DESC LIMIT ?",
        (number, int(limit)),
    ).fetchall()


def contact_map_for_account(number):
    contacts = contacts_for_account(number)
    result = {}
    for contact in contacts:
        for key in phone_match_keys(contact["phone"]):
            result[key] = contact
    return result


def enrich_calls_with_contacts(calls, number):
    contacts = contact_map_for_account(number)
    for call in calls:
        from_contact = next((contacts[key] for key in phone_match_keys(call.get("from_number", "")) if key in contacts), None)
        to_contact = next((contacts[key] for key in phone_match_keys(call.get("to_number", "")) if key in contacts), None)
        call["from_contact"] = from_contact["name"] if from_contact else ""
        call["to_contact"] = to_contact["name"] if to_contact else ""
    return calls


def upsert_contact(account_number, name, phone, notes=""):
    phone = display_contact_phone(phone)
    name = (name or "").strip()
    notes = (notes or "").strip()
    if not phone or not name:
        return False, "نام و شماره مخاطب الزامی است."
    now = datetime.utcnow().isoformat()
    get_db().execute(
        """

        INSERT INTO contacts (account_number, name, phone, notes, created_at, updated_at)

        VALUES (?, ?, ?, ?, ?, ?)

        ON CONFLICT(account_number, phone) DO UPDATE SET

            name = excluded.name,

            notes = excluded.notes,

            updated_at = excluded.updated_at

        """,
        (account_number, name, phone, notes, now, now),
    )
    get_db().commit()
    return True, "مخاطب ذخیره شد."


def contact_by_phone(account_number, phone):
    keys = list(phone_match_keys(phone))
    if not keys:
        return None
    placeholders = ",".join("?" for _ in keys)
    return get_db().execute(
        f"SELECT * FROM contacts WHERE account_number = ? AND phone IN ({placeholders})",
        (account_number, *keys),
    ).fetchone()


def active_ratings_for_account(account_number):
    return get_db().execute(
        "SELECT * FROM call_ratings WHERE account_number = ? AND active = 1 ORDER BY created_at DESC, id DESC",
        (account_number,),
    ).fetchall()


def rating_map_for_account(account_number):
    result = {}
    for row in active_ratings_for_account(account_number):
        result.setdefault(row["uniqueid"], []).append(row)
    return result


def enrich_calls_with_ratings(calls, account_number):
    ratings = rating_map_for_account(account_number)
    for call in calls:
        call_ratings = ratings.get(call.get("uniqueid"), [])
        call["ratings"] = call_ratings
        call["rating"] = call_ratings[0]["rating"] if call_ratings else None
        call["operator_number"] = call_ratings[0]["operator_number"] if call_ratings else ""
    return calls


def delete_ratings_for_uniqueids(account_number, uniqueids):
    uniqueids = [item for item in {str(item).strip() for item in uniqueids or []} if item]
    if not uniqueids:
        return 0
    placeholders = ",".join("?" for _ in uniqueids)
    cur = get_db().execute(
        f"UPDATE call_ratings SET active = 0 WHERE account_number = ? AND uniqueid IN ({placeholders}) AND active = 1",
        [account_number, *uniqueids],
    )
    get_db().commit()
    return cur.rowcount


def configured_operator_numbers(account_number):
    account = fetch_account(account_number)

    if not account:
        return []
    config = load_ivr_config(account_number)
    numbers = []
    seen = set()
    for menu in config.get("menus", []):
        for entry in menu.get("entries", []):
            if entry.get("action") != "operator":
                continue
            for item in entry.get("operator_numbers") or []:
                number = normalize_phone_number(item)
                if number and number not in seen:
                    seen.add(number)
                    numbers.append(number)
    return numbers


def operator_rating_summary(account_number):
    rows = get_db().execute(
        """

        SELECT operator_number, COUNT(*) AS rating_count, AVG(rating) AS average_rating,

               MAX(created_at) AS latest_rating_at

        FROM call_ratings

        WHERE account_number = ? AND active = 1

        GROUP BY operator_number

        ORDER BY average_rating DESC, rating_count DESC, operator_number

        """,

        (account_number,),
    ).fetchall()
    by_operator = {
        row["operator_number"]: {
            "operator_number": row["operator_number"],
            "rating_count": row["rating_count"],
            "average_rating": row["average_rating"],
            "latest_rating_at": row["latest_rating_at"],
            "latest_rating_at_display": tehran_jalali_display(row["latest_rating_at"]),
        }
        for row in rows
    }
    for number in configured_operator_numbers(account_number):
        by_operator.setdefault(
            number,
            {
                "operator_number": number,
                "rating_count": 0,
                "average_rating": None,
                "latest_rating_at": "",
                "latest_rating_at_display": "",
            },
        )
    return sorted(by_operator.values(), key=lambda row: (row["average_rating"] is not None, row["average_rating"] or 0, row["rating_count"]), reverse=True)


def colleague_permissions_from_form():
    return {
        "calls": bool(request.form.get("perm_calls")),
        "reports": bool(request.form.get("perm_reports")),
        "contacts": bool(request.form.get("perm_contacts")),
        "ivr": bool(request.form.get("perm_ivr")),
        "settings": bool(request.form.get("perm_settings")),
        "colleagues": bool(request.form.get("perm_colleagues")),
    }


def rewrite_panel_call_log(calls):
    lines = []
    for call in reversed(calls):
        lines.append(
            "|".join(
                [
                    call.get("timestamp", ""),
                    call.get("uniqueid", ""),
                    call.get("account", ""),
                    call.get("direction", ""),
                    call.get("source", ""),
                    call.get("target", ""),
                    call.get("pressed_key_raw", ""),
                    call.get("recording_rel", ""),
                ]
            )
        )
    PANEL_CALL_LOG.parent.mkdir(parents=True, exist_ok=True)
    with PANEL_CALL_LOG.open("w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
        if lines:
            handle.write("\n")



def remove_panel_call_log_entries(account_number, recording_rel=None, unique_ids=None):
    unique_ids = {item for item in (unique_ids or []) if item}
    recording_rel = (recording_rel or "").strip()
    if not PANEL_CALL_LOG.exists():
        return 0
    kept = []
    removed = 0
    with PANEL_CALL_LOG.open(encoding="utf-8", errors="ignore") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            parts = line.split("|")
            if len(parts) < 8:
                kept.append(line)
                continue
            _, uniqueid, account, _, _, _, _, rec_rel = parts[:8]
            if account != account_number:
                kept.append(line)
                continue
            if unique_ids and uniqueid in unique_ids:
                removed += 1
                continue
            if recording_rel and rec_rel == recording_rel:
                removed += 1
                continue
            if not unique_ids and not recording_rel:
                removed += 1
                continue
            kept.append(line)
    PANEL_CALL_LOG.parent.mkdir(parents=True, exist_ok=True)
    with PANEL_CALL_LOG.open("w", encoding="utf-8") as handle:
        if kept:
            handle.write("\n".join(kept) + "\n")
    return removed
def current_usage_mb(number):
    target = f"/var/spool/asterisk/monitor/{number}"
    proc = run_cmd(f"du -sm {target} 2>/dev/null | awk '{{print $1}}'")
    try:
        return int(proc.stdout.strip() or "0")
    except ValueError:
        return 0


def recording_root(number):
    return MONITOR_DIR / number


def recordings_for_account(number):
    root = recording_root(number)
    if not root.exists():
        return []
    recordings = []
    for path in root.rglob("*.wav"):
        if path.is_file():
            recordings.append(path)
    recordings.sort(key=lambda path: path.stat().st_mtime)
    return recordings


def cleanup_recordings_for_account(number, limit_mb, trigger_ratio=0.85, target_ratio=0.8):
    limit_mb = max(int(limit_mb or 0), 0)
    if limit_mb <= 0:
        return []

    usage = current_usage_mb(number)
    trigger_usage = max(1, int(limit_mb * trigger_ratio))
    if usage < trigger_usage:
        return []

    target_usage = max(0, int(limit_mb * target_ratio))
    deleted = []
    for path in recordings_for_account(number):
        if usage <= target_usage:
            break
        try:
            path.unlink()
            deleted.append(str(path.relative_to(MONITOR_DIR)))
        except FileNotFoundError:
            continue
        except OSError:
            continue
        usage = current_usage_mb(number)

    root = recording_root(number)
    if root.exists():
        for directory in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda item: len(item.parts), reverse=True):
            try:
                directory.rmdir()
            except OSError:
                pass

    return deleted


def originate_call(number, destination):
    destination = "".join(ch for ch in destination if ch.isdigit() or ch in "+*#")
    if destination.startswith("+"):
        destination = destination[1:]
    if not destination:
        return False, "شماره مقصد معتبر نیست."
    account = fetch_account(number)
    if not account:
        return False, "اکانت پیدا نشد."
    if not account["active"]:
        return False, "این شماره غیرفعال است."
    if not account["outbound_enabled"]:
        return False, "تماس خروجی برای این شماره غیرفعال است."
    cmd = f"asterisk -rx \"channel originate Local/{destination}@panel-out-{number} application Echo\""
    proc = run_cmd(cmd)
    db = get_db()
    db.execute(
        "INSERT INTO outbound_requests (account_number, destination, requested_at, status, details) VALUES (?, ?, ?, ?, ?)",
        (number, destination, datetime.utcnow().isoformat(), "queued" if proc.returncode == 0 else "failed", (proc.stdout + proc.stderr).strip()),
    )
    db.commit()
    if proc.returncode != 0:
        return False, proc.stderr or proc.stdout or "خطا در اجرای تماس."
    return True, "درخواست تماس ارسال شد."


def recording_url(recording_rel):
    return url_for("serve_recording", recording_rel=recording_rel) if recording_rel else ""


def recording_delete_url(recording_rel):
    return url_for("delete_recording", recording_rel=recording_rel) if recording_rel else ""


def page_meta():
    endpoint = request.endpoint or ""
    role = session.get("role")

    if endpoint in {"user_reports", "user_operator_ratings", "user_settings", "user_ivr_settings", "user_contacts", "user_colleagues"}:
        return url_for("user_dashboard"), "بازگشت به صفحه اصلی"
    if endpoint in {"admin_settings", "admin_account", "admin_ivr_settings"}:
        return url_for("admin_settings") if endpoint == "admin_ivr_settings" else url_for("admin_dashboard"), "بازگشت به پنل ادمین"
    if role == "admin":
        return url_for("admin_dashboard"), ""
    if role == "user":
        return url_for("user_dashboard"), ""
    return url_for("login"), ""


@app.context_processor
def inject_common():
    back_url, back_label = page_meta()
    return {
        "session_role": session.get("role"),
        "session_username": session.get("username"),
        "has_permission": has_permission,
        "app_name": APP_NAME,
        "recording_url": recording_url,
        "recording_delete_url": recording_delete_url,
        "back_url": back_url,
        "back_label": back_label,
        "csrf_token": csrf_token,
        "smart_router_url": SMART_ROUTER_URL,
    }


@app.route("/favicon.ico")
def favicon():
    return send_file(STATIC_DIR / "favicon.png", mimetype="image/png")


def safe_next_url():
    """Only allow local redirects (e.g. back to /smart-router/ after login)."""
    target = request.values.get("next", "")
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return ""


@app.route("/", methods=["GET", "POST"])
def login():
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))
    if session.get("role") == "user":

        return redirect(url_for("user_dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if login_attempts_exceeded(username):
            flash("بیش از حد مجاز تلاش برای ورود انجام شده. یک ساعت بعد دوباره امتحان کنید.", "error")
            return render_template("login.html")
        db = get_db()
        user = db.execute("SELECT * FROM admin_users WHERE username = ?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            record_login_attempt(username, True)
            session.clear()
            session.update({"role": "admin", "user_id": user["id"], "username": user["username"]})
            return redirect(safe_next_url() or url_for("admin_dashboard"))
        account = db.execute("SELECT * FROM accounts WHERE web_username = ?", (username,)).fetchone()
        if account and check_password_hash(account["web_password_hash"], password):
            record_login_attempt(username, True)
            session.clear()
            session.update({"role": "user", "user_id": account["number"], "account_number": account["number"], "username": account["web_username"]})
            return redirect(safe_next_url() or url_for("user_dashboard"))
        colleague = db.execute("SELECT * FROM colleagues WHERE username = ? AND active = 1", (username,)).fetchone()
        if colleague and check_password_hash(colleague["password_hash"], password):
            record_login_attempt(username, True)
            try:
                permissions = json.loads(colleague["permissions_json"] or "{}")
            except json.JSONDecodeError:
                permissions = {}
            session.clear()
            session.update(
                {
                    "role": "colleague",
                    "user_id": colleague["id"],
                    "account_number": colleague["account_number"],
                    "username": colleague["username"],
                    "display_name": colleague["display_name"],
                    "permissions": permissions,
                }
            )
            return redirect(safe_next_url() or url_for("user_dashboard"))
        record_login_attempt(username, False)
        flash("نام کاربری یا رمز عبور درست نیست.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/admin")
def admin_dashboard():
    guard = require_login("admin")
    if guard:
        return guard
    accounts = fetch_accounts()
    usage = {row["number"]: current_usage_mb(row["number"]) for row in accounts}
    return render_template("admin_dashboard.html", accounts=accounts, usage=usage)


@app.route("/admin/account/new", methods=["GET", "POST"])
@app.route("/admin/account/<number>", methods=["GET", "POST"])
def admin_account(number=None):
    guard = require_login("admin")
    if guard:
        return guard
    db = get_db()
    existing = fetch_account(number) if number else None
    if request.method == "POST":
        form = {
            "number": request.form.get("number", "").strip(),
            "label": request.form.get("label", "").strip(),
            "web_username": request.form.get("web_username", "").strip(),
            "web_password_plain": request.form.get("web_password_plain", "").strip(),
            "sip_password": request.form.get("sip_password", "").strip(),
            "webrtc_username": request.form.get("webrtc_username", "").strip(),
            "webrtc_password": request.form.get("webrtc_password", "").strip(),
            "greeting_file": request.form.get("greeting_file", "").strip(),
            "active": 1 if request.form.get("active") else 0,
            "outbound_enabled": 1 if request.form.get("outbound_enabled") else 0,
            "recording_enabled": 1 if request.form.get("recording_enabled") else 0,
            "storage_limit_mb": int(request.form.get("storage_limit_mb") or 50),
            "concurrent_call_limit": max(int(request.form.get("concurrent_call_limit") or 0), 0),
            "outbound_callerid": request.form.get("outbound_callerid", "").strip(),
            "primary_destination": request.form.get("primary_destination", "").strip(),
            "secondary_destination": request.form.get("secondary_destination", "").strip(),
            "zero_destination": request.form.get("zero_destination", "").strip(),
            "notes": request.form.get("notes", "").strip(),
        }
        if existing:
            if not form["web_password_plain"]:
                form["web_password_plain"] = existing["web_password_plain"]
            if not form["sip_password"]:
                form["sip_password"] = existing["sip_password"]
            if not form["webrtc_password"]:
                form["webrtc_password"] = existing["webrtc_password"]
        elif not (form["web_password_plain"] and form["sip_password"] and form["webrtc_password"]):
            flash("برای اکانت جدید، رمزهای وب، SIP و تلفن وب الزامی هستند.", "error")
            return redirect(url_for("admin_account"))
        web_password_hash_value = generate_password_hash(form["web_password_plain"]) if form["web_password_plain"] else (existing["web_password_hash"] if existing else "")
        if not existing:
            db.execute(
                """

                INSERT INTO accounts (

                    number, label, web_username, web_password_plain, web_password_hash, sip_password, webrtc_username, webrtc_password,

                    greeting_file, active, outbound_enabled, recording_enabled, storage_limit_mb,

                    concurrent_call_limit,

                    outbound_callerid, primary_destination, secondary_destination, zero_destination,

                    notes, created_at, updated_at

                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

                """,
                (
                    form["number"], form["label"], form["web_username"],
                    "", web_password_hash_value,
                    form["sip_password"], form["webrtc_username"], form["webrtc_password"],
                    form["greeting_file"], form["active"], form["outbound_enabled"],
                    form["recording_enabled"], form["storage_limit_mb"], form["concurrent_call_limit"], form["outbound_callerid"],
                    form["primary_destination"], form["secondary_destination"], form["zero_destination"],
                    form["notes"], datetime.utcnow().isoformat(), datetime.utcnow().isoformat(),
                ),
            )
        else:
            db.execute(
                """

                UPDATE accounts

                SET label = ?, web_username = ?, web_password_plain = ?, web_password_hash = ?, sip_password = ?,

                    webrtc_username = ?, webrtc_password = ?,

                    greeting_file = ?, active = ?, outbound_enabled = ?, recording_enabled = ?, storage_limit_mb = ?,

                    concurrent_call_limit = ?, outbound_callerid = ?, primary_destination = ?, secondary_destination = ?, zero_destination = ?,

                    notes = ?, updated_at = ?

                WHERE number = ?

                """,
                (
                    form["label"], form["web_username"], "",
                    web_password_hash_value, form["sip_password"],
                    form["webrtc_username"], form["webrtc_password"], form["greeting_file"],
                    form["active"], form["outbound_enabled"], form["recording_enabled"], form["storage_limit_mb"],
                    form["concurrent_call_limit"], form["outbound_callerid"], form["primary_destination"], form["secondary_destination"],
                    form["zero_destination"], form["notes"], datetime.utcnow().isoformat(), existing["number"],
                ),
            )
        db.commit()
        account = fetch_account(form["number"])
        sync_account_to_astdb(account)
        refresh_generated_ivr_files()
        refresh_generated_pjsip_files()
        flash("اطلاعات اکانت، محدودیت تماس و مسیرهای Asterisk ذخیره و به‌روزرسانی شد.", "success")
        return redirect(url_for("admin_dashboard"))
    return render_template("account_form.html", account=existing)


@app.route("/admin/settings", methods=["GET", "POST"])
def admin_settings():
    guard = require_login("admin")
    if guard:
        return guard
    db = get_db()
    admin = db.execute("SELECT * FROM admin_users WHERE id = ?", (session["user_id"],)).fetchone()
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password_plain = request.form.get("password_plain", "").strip()
        sms_guide = request.form.get("sms_guide_text", "").strip() or DEFAULT_SMS_GUIDE
        if password_plain:
            db.execute(
                "UPDATE admin_users SET username = ?, password_plain = ?, password_hash = ?, updated_at = ? WHERE id = ?",
                (username, "", generate_password_hash(password_plain), datetime.utcnow().isoformat(), admin["id"]),
            )
        else:
            db.execute(
                "UPDATE admin_users SET username = ?, updated_at = ? WHERE id = ?",
                (username, datetime.utcnow().isoformat(), admin["id"]),
            )
        db.commit()
        set_app_setting("sms_guide_text", sms_guide)
        session["username"] = username
        flash("اطلاعات ادمین به‌روزرسانی شد.", "success")
        return redirect(url_for("admin_settings"))

    accounts = fetch_accounts()
    ivr_overviews = []
    for account in accounts:
        config = load_ivr_config(account["number"])
        menu_assets = build_ivr_menu_assets(account, config)
        main_menu_id = safe_ivr_identifier(config.get("default_menu_id"), "main")
        main_menu = next((item for item in menu_assets if item["id"] == main_menu_id), menu_assets[0] if menu_assets else None)
        ivr_overviews.append(
            {
                "account": account,
                "main_menu": main_menu,
                "edit_url": url_for("admin_ivr_settings", number=account["number"]),
            }
        )
    return render_template(
        "admin_settings.html",
        admin=admin,
        sms_guide_text=sms_guide_text(),
        ivr_overviews=ivr_overviews,
    )


@app.route("/admin/ivr/<number>", methods=["GET", "POST"])
def admin_ivr_settings(number):
    guard = require_login("admin")
    if guard:
        return guard
    account = fetch_account(number)
    if not account:
        abort(404)
    config = load_ivr_config(account["number"])
    if request.method == "POST":
        payload = request.form.get("ivr_config_json", "").strip()
        if payload:
            try:
                config = json.loads(payload)
            except json.JSONDecodeError:
                flash("ساختار تنظیمات تلفن گویا معتبر نیست.", "error")
                return redirect(url_for("admin_ivr_settings", number=account["number"]))
        else:
            route_updates = {
                key.removeprefix("route_"): request.form.get(key, "").strip()
                for key in request.form
                if key.startswith("route_")
            }
            update_ivr_main_routes(config, route_updates)
        save_ivr_config(account["number"], config)
        flash("تنظیمات تلفن گویا ذخیره شد.", "success")
        return redirect(url_for("admin_ivr_settings", number=account["number"]))

    menu_assets = build_ivr_menu_assets(account, config)
    main_menu_id = safe_ivr_identifier(config.get("default_menu_id"), "main")
    main_menu = next((item for item in menu_assets if item["id"] == main_menu_id), menu_assets[0] if menu_assets else None)
    other_menus = [item for item in menu_assets if item["id"] != main_menu_id]
    return render_template(
        "admin_ivr_settings.html",
        account=account,
        ivr_config=config,
        ivr_config_json=json.dumps(config, ensure_ascii=False),
        main_menu=main_menu,
        other_menus=other_menus,
        menu_assets=menu_assets,
        system_audio={
            "unavailable_exists": ivr_system_sound_path(account["number"], "unavailable").exists(),
            "unavailable_url": url_for("admin_ivr_audio", number=account["number"], menu_id="_system", kind="unavailable"),
            "survey_exists": ivr_system_sound_path(account["number"], "survey").exists(),
            "survey_url": url_for("admin_ivr_audio", number=account["number"], menu_id="_system", kind="survey"),
            "survey_thanks_exists": ivr_system_sound_path(account["number"], "survey_thanks").exists(),
            "survey_thanks_url": url_for("admin_ivr_audio", number=account["number"], menu_id="_system", kind="survey_thanks"),
        },
    )


@app.route("/admin/ivr/<number>/upload", methods=["POST"])
def admin_ivr_upload(number):
    guard = require_login("admin")
    if guard:
        return guard
    account = fetch_account(number)
    if not account:
        abort(404)
    menu_id = safe_ivr_identifier(request.form.get("menu_id", ""), "")
    kind = request.form.get("kind", "")
    upload = request.files.get("audio_file")
    if kind in valid_system_sound_kinds():
        menu_id = "_system"
    if not menu_id or kind not in {"welcome", "hold", *valid_system_sound_kinds()} or not upload:
        flash("فایل صوتی یا اطلاعات آپلود ناقص است.", "error")
        return redirect(url_for("admin_ivr_settings", number=account["number"]))
    ok, error = process_ivr_audio_upload(account, menu_id, kind, upload)
    if not ok:
        flash(f"تبدیل فایل صوتی ناموفق بود: {error}", "error")
        return redirect(url_for("admin_ivr_settings", number=account["number"]))
    refresh_generated_ivr_files()
    reload_asterisk_dialplan()
    reload_asterisk_moh()
    flash("فایل صوتی ذخیره شد.", "success")
    return redirect(url_for("admin_ivr_settings", number=account["number"]))


@app.route("/admin/ivr/<number>/audio/<menu_id>/<kind>")
def admin_ivr_audio(number, menu_id, kind):
    guard = require_login("admin")
    if guard:
        return guard
    account = fetch_account(number)
    if not account:
        abort(404)
    menu_id = safe_ivr_identifier(menu_id, "")
    if kind == "welcome":
        target = ivr_menu_sound_path(account["number"], menu_id)
        if not target.exists() and menu_id == safe_ivr_identifier(load_ivr_config(account["number"]).get("default_menu_id"), "main"):
            fallback = ASTERISK_CUSTOM_SOUNDS_DIR / f"{Path(account['greeting_file']).stem}.wav"
            if fallback.exists():
                return send_file(fallback, mimetype="audio/wav", conditional=True)
    elif kind == "hold":
        target = ivr_menu_moh_file(account["number"], menu_id)
    elif kind in valid_system_sound_kinds():
        target = ivr_system_sound_path(account["number"], kind)
    else:
        abort(404)
    if not target.exists():
        abort(404)
    return send_file(target, mimetype="audio/wav", conditional=True)


@app.route("/panel")
def user_dashboard():
    guard = require_panel_permission()
    if guard:
        return guard
    account = fetch_account(current_account_number())
    usage = current_usage_mb(account["number"])
    storage_limit = max(int(account["storage_limit_mb"] or 0), 0)
    usage_percent = int((usage / storage_limit) * 100) if storage_limit else 0
    recent_calls = enrich_calls_with_contacts(recent_calls_for(account["number"], 20), account["number"])
    contact_query = request.args.get("contact_q", "").strip()
    return render_template(
        "user_dashboard.html",
        account=account,
        usage=usage,
        usage_percent=usage_percent,
        recent_calls=recent_calls,
        contacts=search_contacts_for_account(account["number"], contact_query, 12),
        contact_query=contact_query,
        sip_domain=SIP_DOMAIN,
        sip_ws_url=SIP_WS_URL,
    )


@app.route("/panel/outgoing", methods=["POST"])
def user_outgoing():
    guard = require_panel_permission("calls")
    if guard:
        return guard
    ok, message = originate_call(current_account_number(), request.form.get("destination", ""))
    flash(message, "success" if ok else "error")
    return redirect(url_for("user_dashboard"))


@app.route("/panel/contacts", methods=["GET", "POST"])
def user_contacts():
    guard = require_panel_permission("contacts")
    if guard:
        return guard
    account = fetch_account(current_account_number())
    if request.method == "POST":
        contact_id = request.form.get("contact_id", "").strip()
        if contact_id:
            phone = display_contact_phone(request.form.get("phone", ""))
            name = request.form.get("name", "").strip()
            notes = request.form.get("notes", "").strip()
            if not phone or not name:
                flash("نام و شماره مخاطب الزامی است.", "error")
                return redirect(url_for("user_contacts"))
            get_db().execute(
                """

                UPDATE contacts

                SET name = ?, phone = ?, notes = ?, updated_at = ?

                WHERE id = ? AND account_number = ?

                """,
                (name, phone, notes, datetime.utcnow().isoformat(), contact_id, account["number"]),
            )
            get_db().commit()
            flash("مخاطب به‌روزرسانی شد.", "success")
            return redirect(url_for("user_contacts"))
        ok, message = upsert_contact(
            account["number"],
            request.form.get("name", ""),
            request.form.get("phone", ""),
            request.form.get("notes", ""),
        )
        flash(message, "success" if ok else "error")
        return redirect(url_for("user_contacts"))
    query = request.args.get("q", "").strip()
    contacts = search_contacts_for_account(account["number"], query, 200)
    all_recent_calls = enrich_calls_with_contacts(recent_calls_for(account["number"], 120), account["number"])
    candidates = []

    seen = set()
    for call in all_recent_calls:
        candidate = call["from_number"] if call["direction"] == "incoming" else call["to_number"]
        candidate_name = call["from_contact"] if call["direction"] == "incoming" else call["to_contact"]
        candidate_keys = phone_match_keys(candidate)
        normalized = display_contact_phone(candidate)
        if not normalized or candidate == "-" or candidate_name or candidate_keys.intersection(seen):
            continue
        seen.update(candidate_keys)
        call = dict(call)
        call["candidate_number"] = normalized
        candidates.append(call)
    page = max(int(request.args.get("recent_page", "1") or "1"), 1)
    per_page = 8
    total_recent_pages = max((len(candidates) + per_page - 1) // per_page, 1)
    page = min(page, total_recent_pages)
    start = (page - 1) * per_page
    recent_calls = candidates[start:start + per_page]
    return render_template(
        "user_contacts.html",
        account=account,
        contacts=contacts,
        recent_calls=recent_calls,
        query=query,
        recent_page=page,
        recent_total_pages=total_recent_pages,
        recent_has_prev=page > 1,
        recent_has_next=page < total_recent_pages,
    )


@app.route("/panel/contacts/from-call", methods=["POST"])
def user_contact_from_call():
    guard = require_panel_permission("contacts")
    if guard:
        return guard
    account_number = current_account_number()
    phone = request.form.get("phone", "")
    name = request.form.get("name", "") or phone
    notes = request.form.get("notes", "")
    ok, message = upsert_contact(account_number, name, phone, notes)
    flash(message, "success" if ok else "error")
    return redirect(request.referrer or url_for("user_contacts"))


@app.route("/panel/contact-lookup")
def user_contact_lookup():
    guard = require_panel_permission("contacts")
    if guard:
        return guard
    contact = contact_by_phone(current_account_number(), request.args.get("phone", ""))
    if not contact:
        return {"found": False}
    return {
        "found": True,
        "id": contact["id"],
        "name": contact["name"],
        "phone": contact["phone"],
        "notes": contact["notes"],
    }


@app.route("/panel/contacts/search")
def user_contacts_search():
    guard = require_panel_permission("contacts")
    if guard:
        return guard
    rows = search_contacts_for_account(current_account_number(), request.args.get("q", ""), 50)
    return {
        "contacts": [
            {
                "id": row["id"],
                "name": row["name"],
                "phone": row["phone"],
                "notes": row["notes"],
            }
            for row in rows
        ]
    }


@app.route("/panel/contact-notes", methods=["POST"])
def user_contact_notes():
    guard = require_panel_permission("contacts")
    if guard:
        return guard
    contact_id = request.form.get("contact_id", "").strip()
    notes = request.form.get("notes", "").strip()
    get_db().execute(
        "UPDATE contacts SET notes = ?, updated_at = ? WHERE id = ? AND account_number = ?",
        (notes, datetime.utcnow().isoformat(), contact_id, current_account_number()),
    )
    get_db().commit()
    return {"ok": True}


@app.route("/panel/contacts/<int:contact_id>/delete", methods=["POST"])
def delete_contact(contact_id):
    guard = require_panel_permission("contacts")
    if guard:
        return guard
    get_db().execute(
        "DELETE FROM contacts WHERE id = ? AND account_number = ?",
        (contact_id, current_account_number()),
    )
    get_db().commit()
    flash("مخاطب حذف شد.", "success")
    return redirect(url_for("user_contacts"))


@app.route("/panel/colleagues", methods=["GET", "POST"])
def user_colleagues():
    guard = require_panel_permission("colleagues")
    if guard:
        return guard
    if session.get("role") != "user":
        flash("فقط مالک شماره می‌تواند همکار مدیریت کند.", "error")
        return redirect(url_for("user_dashboard"))
    account = fetch_account(current_account_number())
    db = get_db()
    if request.method == "POST":
        colleague_id = request.form.get("colleague_id", "").strip()
        username = request.form.get("username", "").strip()
        display_name = request.form.get("display_name", "").strip() or username
        password_plain = request.form.get("password_plain", "").strip()
        permissions = colleague_permissions_from_form()
        active = 1 if request.form.get("active") else 0
        now = datetime.utcnow().isoformat()
        if not username:
            flash("نام کاربری همکار الزامی است.", "error")
            return redirect(url_for("user_colleagues"))
        if colleague_id:
            row = db.execute(
                "SELECT * FROM colleagues WHERE id = ? AND account_number = ?",
                (colleague_id, account["number"]),
            ).fetchone()
            if not row:
                abort(404)
            if password_plain:
                db.execute(
                    """

                    UPDATE colleagues

                    SET username = ?, display_name = ?, password_plain = ?, password_hash = ?,

                        permissions_json = ?, active = ?, updated_at = ?

                    WHERE id = ? AND account_number = ?

                    """,
                    (
                        username,
                        display_name,
                        "",
                        generate_password_hash(password_plain),
                        json.dumps(permissions, ensure_ascii=False),
                        active,
                        now,
                        colleague_id,
                        account["number"],
                    ),
                )
            else:
                db.execute(
                    """

                    UPDATE colleagues

                    SET username = ?, display_name = ?, permissions_json = ?, active = ?, updated_at = ?

                    WHERE id = ? AND account_number = ?

                    """,
                    (username, display_name, json.dumps(permissions, ensure_ascii=False), active, now, colleague_id, account["number"]),
                )
        else:
            if not password_plain:
                flash("برای همکار جدید رمز عبور الزامی است.", "error")
                return redirect(url_for("user_colleagues"))
            db.execute(
                """

                INSERT INTO colleagues (

                    account_number, username, display_name, password_plain, password_hash,

                    permissions_json, active, created_at, updated_at

                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

                """,
                (
                    account["number"],
                    username,
                    display_name,
                    "",
                    generate_password_hash(password_plain),
                    json.dumps(permissions, ensure_ascii=False),
                    active,
                    now,
                    now,
                ),
            )
        db.commit()
        flash("همکار ذخیره شد.", "success")
        return redirect(url_for("user_colleagues"))
    colleagues = db.execute(
        "SELECT * FROM colleagues WHERE account_number = ? ORDER BY id DESC",
        (account["number"],),
    ).fetchall()
    parsed = []
    for colleague in colleagues:
        try:
            permissions = json.loads(colleague["permissions_json"] or "{}")
        except json.JSONDecodeError:
            permissions = {}
        parsed.append({"row": colleague, "permissions": permissions})
    return render_template("user_colleagues.html", account=account, colleagues=parsed)


@app.route("/panel/colleagues/<int:colleague_id>/delete", methods=["POST"])
def delete_colleague(colleague_id):
    guard = require_panel_permission("colleagues")
    if guard:
        return guard
    if session.get("role") != "user":
        abort(403)
    get_db().execute(
        "DELETE FROM colleagues WHERE id = ? AND account_number = ?",
        (colleague_id, current_account_number()),
    )
    get_db().commit()
    flash("همکار حذف شد.", "success")
    return redirect(url_for("user_colleagues"))


@app.route("/panel/reports", methods=["GET", "POST"])
def user_reports():
    guard = require_panel_permission("reports")
    if guard:
        return guard
    account = fetch_account(current_account_number())
    sort = request.args.get("sort", "newest")
    if sort not in {"newest", "oldest", "rating_low", "rating_high"}:
        sort = "newest"
    all_calls = enrich_calls_with_ratings(enrich_calls_with_contacts(calls_for_account(account["number"]), account["number"]), account["number"])

    if request.method == "POST":
        action = request.form.get("bulk_action", "both")
        if action == "logs_only":
            action = "both"
        if action not in {"recordings_only", "ratings_only", "both"}:
            action = "both"
        scope = request.form.get("bulk_scope", "selected")
        selected_ids = {item.strip() for item in request.form.getlist("selected_calls") if item.strip()}
        target_calls = list(all_calls) if scope == "all" else [call for call in all_calls if call["uniqueid"] in selected_ids]

        if not target_calls:
            flash("هیچ موردی برای عملیات انتخاب نشده است.", "error")

            return redirect(url_for("user_reports"))

        for call in target_calls:
            rec_rel = (call.get("recording_rel") or "").strip()
            if action in {"recordings_only", "both"} and rec_rel:
                target = (MONITOR_DIR / rec_rel).resolve()
                account_root = (MONITOR_DIR / account["number"]).resolve()
                if str(target).startswith(str(account_root)) and target.exists():
                    try:
                        target.unlink()
                    except OSError:
                        pass

        if action in {"ratings_only", "both"}:
            delete_ratings_for_uniqueids(account["number"], [call["uniqueid"] for call in target_calls])

        if action == "both":
            remove_ids = {call["uniqueid"] for call in target_calls}
            all_calls = [call for call in all_calls if call["uniqueid"] not in remove_ids]
            rewrite_panel_call_log(all_calls)

        flash("عملیات انجام شد.", "success")
        return redirect(url_for("user_reports"))

    if sort == "oldest":
        all_calls = list(reversed(all_calls))
    elif sort == "rating_low":
        all_calls = sorted(all_calls, key=lambda call: (call.get("rating") is None, call.get("rating") or 0, call.get("timestamp") or ""))
    elif sort == "rating_high":
        all_calls = sorted(all_calls, key=lambda call: (call.get("rating") is not None, call.get("rating") or 0, call.get("timestamp") or ""), reverse=True)

    page = max(int(request.args.get("page", "1") or "1"), 1)
    per_page = 20
    total = len(all_calls)
    total_pages = max((total + per_page - 1) // per_page, 1)
    if page > total_pages:
        page = total_pages
    start = (page - 1) * per_page
    calls = all_calls[start:start + per_page]

    return render_template(
        "user_reports.html",
        account=account,
        calls=calls,
        page=page,
        total_pages=total_pages,
        total_calls=total,
        has_prev=page > 1,
        has_next=page < total_pages,
        sort=sort,
    )


@app.route("/panel/operator-ratings", methods=["GET", "POST"])
def user_operator_ratings():
    guard = require_panel_permission("reports")
    if guard:
        return guard
    account = fetch_account(current_account_number())
    operator = normalize_phone_number(request.args.get("operator", ""))
    sort = request.args.get("sort", "newest")
    if sort not in {"newest", "oldest", "rating_low", "rating_high"}:
        sort = "newest"
    if request.method == "POST":
        action = request.form.get("bulk_action", "ratings_only")
        if action not in {"ratings_only", "both"}:
            action = "ratings_only"
        selected_ids = {item.strip() for item in request.form.getlist("selected_calls") if item.strip()}
        if not selected_ids:
            flash("هیچ تماسی انتخاب نشده است.", "error")
            return redirect(request.referrer or url_for("user_operator_ratings"))
        target_calls = [call for call in calls_for_account(account["number"]) if call["uniqueid"] in selected_ids]
        delete_ratings_for_uniqueids(account["number"], selected_ids)
        if action == "both":
            for call in target_calls:
                rec_rel = (call.get("recording_rel") or "").strip()
                if rec_rel:
                    target = (MONITOR_DIR / rec_rel).resolve()
                    account_root = (MONITOR_DIR / account["number"]).resolve()
                    if str(target).startswith(str(account_root)) and target.exists():
                        try:
                            target.unlink()
                        except OSError:
                            pass
            remaining = [call for call in calls_for_account(account["number"]) if call["uniqueid"] not in selected_ids]
            rewrite_panel_call_log(remaining)
        flash("عملیات انجام شد.", "success")
        return redirect(request.referrer or url_for("user_operator_ratings"))
    summary = operator_rating_summary(account["number"])
    calls = []
    if operator:
        all_calls = enrich_calls_with_ratings(enrich_calls_with_contacts(calls_for_account(account["number"]), account["number"]), account["number"])
        calls = []
        for call in all_calls:
            selected_rating = next((row for row in call.get("ratings", []) if row["operator_number"] == operator), None)
            if not selected_rating:
                continue
            call = dict(call)
            call["rating"] = selected_rating["rating"]
            call["operator_number"] = selected_rating["operator_number"]
            calls.append(call)
        if sort == "oldest":
            calls = list(reversed(calls))
        elif sort == "rating_low":
            calls = sorted(calls, key=lambda call: (call.get("rating") is None, call.get("rating") or 0, call.get("timestamp") or ""))
        elif sort == "rating_high":
            calls = sorted(calls, key=lambda call: (call.get("rating") is not None, call.get("rating") or 0, call.get("timestamp") or ""), reverse=True)
    return render_template(
        "user_operator_ratings.html",
        account=account,
        summary=summary,
        operator=operator,
        calls=calls,
        sort=sort,
    )


@app.route("/panel/settings", methods=["GET", "POST"])
def user_settings():
    guard = require_panel_permission("settings")
    if guard:
        return guard
    db = get_db()
    account = fetch_account(current_account_number())
    ivr_config = load_ivr_config(account["number"])
    if request.method == "POST":
        enabled = 1 if request.form.get("recording_enabled") else 0
        sms_enabled = 1 if request.form.get("sms_enabled") else 0
        external_enabled = bool(request.form.get("global_external_enabled"))
        external_sip = normalize_sip_resource(request.form.get("global_external_sip", ""))
        webhook_url = normalize_webhook_url(request.form.get("global_external_webhook", ""))
        try:
            external_timeout = max(10, min(int(normalize_digits(request.form.get("global_external_timeout", "60")) or 60), 300))
        except (TypeError, ValueError):
            external_timeout = 60
        if external_enabled and not (external_sip or webhook_url):
            flash("برای فعال کردن پردازشگر خارجی کلی، حداقل SIP مقصد یا Webhook را وارد کنید.", "error")
            return redirect(url_for("user_settings"))
        new_password = request.form.get("new_password", "").strip()
        sms_api_key = request.form.get("sms_api_key", "").strip()
        sms_sender_number = normalize_phone_number(request.form.get("sms_sender_number", ""))
        sms_admin_mobile = normalize_phone_number(request.form.get("sms_admin_mobile", ""))
        sms_pattern_code = request.form.get("sms_pattern_code", "").strip()
        ivr_config["global_external"] = {

            "enabled": external_enabled,
            "external_sip": external_sip,
            "webhook_url": webhook_url,
            "timeout": external_timeout,
        }
        if new_password:
            db.execute(
                """

                UPDATE accounts

                SET recording_enabled = ?, storage_limit_mb = ?, sms_enabled = ?, sms_api_key = ?, sms_sender_number = ?,

                    sms_admin_mobile = ?, sms_pattern_code = ?, web_password_plain = ?, web_password_hash = ?, updated_at = ?

                WHERE number = ?

                """,
                (
                    enabled,
                    account["storage_limit_mb"],
                    sms_enabled,
                    sms_api_key,
                    sms_sender_number,
                    sms_admin_mobile,
                    sms_pattern_code,
                    "",
                    generate_password_hash(new_password),
                    datetime.utcnow().isoformat(),
                    account["number"],
                ),
            )
        else:
            db.execute(
                """

                UPDATE accounts

                SET recording_enabled = ?, storage_limit_mb = ?, sms_enabled = ?, sms_api_key = ?, sms_sender_number = ?,

                    sms_admin_mobile = ?, sms_pattern_code = ?, updated_at = ?

                WHERE number = ?

                """,
                (
                    enabled,
                    account["storage_limit_mb"],
                    sms_enabled,
                    sms_api_key,
                    sms_sender_number,
                    sms_admin_mobile,
                    sms_pattern_code,
                    datetime.utcnow().isoformat(),
                    account["number"],
                ),
            )
        db.commit()
        sync_account_to_astdb(fetch_account(account["number"]))
        save_ivr_config(account["number"], ivr_config)
        flash("تنظیمات کاربر ذخیره شد.", "success")
        return redirect(url_for("user_settings"))
    usage = current_usage_mb(account["number"])
    return render_template("user_settings.html", account=account, usage=usage, sms_guide_text=sms_guide_text(), ivr_config=ivr_config)


@app.route("/panel/ivr", methods=["GET", "POST"])
def user_ivr_settings():
    guard = require_panel_permission("ivr")
    if guard:
        return guard
    account = fetch_account(current_account_number())
    if request.method == "POST":
        payload = request.form.get("ivr_config_json", "").strip()
        try:
            config = json.loads(payload)
        except json.JSONDecodeError:
            flash("ساختار تنظیمات تلفن گویا معتبر نیست.", "error")
            return redirect(url_for("user_ivr_settings"))
        save_ivr_config(account["number"], config)
        flash("تنظیمات تلفن گویا ذخیره شد.", "success")
        return redirect(url_for("user_ivr_settings"))
    config = load_ivr_config(account["number"])
    menu_assets = []
    for menu in config["menus"]:
        welcome_exists = ivr_menu_sound_path(account["number"], menu["id"]).exists()
        if not welcome_exists and menu["id"] == "main":
            welcome_exists = (ASTERISK_CUSTOM_SOUNDS_DIR / f"{Path(account['greeting_file']).stem}.wav").exists()
        menu_assets.append(
            {
                "id": menu["id"],
                "title": menu["title"],
                "welcome_url": url_for("ivr_audio", menu_id=menu["id"], kind="welcome"),
                "hold_url": url_for("ivr_audio", menu_id=menu["id"], kind="hold"),
                "welcome_exists": welcome_exists,
                "hold_exists": ivr_menu_moh_file(account["number"], menu["id"]).exists(),
            }
        )
    return render_template(
        "user_ivr_settings.html",
        account=account,
        ivr_config=config,
        ivr_config_json=json.dumps(config, ensure_ascii=False),

        menu_assets=menu_assets,
        menu_assets_map={item["id"]: item for item in menu_assets},
        system_audio={
            "unavailable_exists": ivr_system_sound_path(account["number"], "unavailable").exists(),
            "unavailable_url": url_for("ivr_audio", menu_id="_system", kind="unavailable"),
            "survey_exists": ivr_system_sound_path(account["number"], "survey").exists(),
            "survey_url": url_for("ivr_audio", menu_id="_system", kind="survey"),
            "survey_thanks_exists": ivr_system_sound_path(account["number"], "survey_thanks").exists(),
            "survey_thanks_url": url_for("ivr_audio", menu_id="_system", kind="survey_thanks"),
        },
    )


@app.route("/panel/ivr/upload", methods=["POST"])
def user_ivr_upload():
    guard = require_panel_permission("ivr")
    if guard:
        return guard
    account = fetch_account(current_account_number())
    menu_id = safe_ivr_identifier(request.form.get("menu_id", ""), "")
    kind = request.form.get("kind", "")
    upload = request.files.get("audio_file")

    if kind in valid_system_sound_kinds():
        menu_id = "_system"
    if not menu_id or kind not in {"welcome", "hold", *valid_system_sound_kinds()} or not upload:
        flash("فایل صوتی یا اطلاعات آپلود ناقص است.", "error")
        return redirect(url_for("user_ivr_settings"))
    ok, error = process_ivr_audio_upload(account, menu_id, kind, upload)
    if not ok:
        flash(f"تبدیل فایل صوتی ناموفق بود: {error}", "error")
        return redirect(url_for("user_ivr_settings"))
    refresh_generated_ivr_files()
    reload_asterisk_dialplan()
    reload_asterisk_moh()
    flash("فایل صوتی ذخیره شد.", "success")
    return redirect(url_for("user_ivr_settings"))


@app.route("/panel/ivr/audio/<menu_id>/<kind>")
def ivr_audio(menu_id, kind):
    guard = require_panel_permission("ivr")
    if guard:
        return guard
    account = fetch_account(current_account_number())
    menu_id = safe_ivr_identifier(menu_id, "")
    if kind == "welcome":
        target = ivr_menu_sound_path(account["number"], menu_id)
        if not target.exists() and menu_id == "main":
            fallback = ASTERISK_CUSTOM_SOUNDS_DIR / f"{Path(account['greeting_file']).stem}.wav"
            if fallback.exists():
                return send_file(fallback, mimetype="audio/wav", conditional=True)
    elif kind == "hold":
        target = ivr_menu_moh_file(account["number"], menu_id)
    elif kind in valid_system_sound_kinds():
        target = ivr_system_sound_path(account["number"], kind)
    else:
        abort(404)
    if not target.exists():
        abort(404)
    return send_file(target, mimetype="audio/wav", conditional=True)


@app.route("/panel/recording/<path:recording_rel>/delete", methods=["POST"])
def delete_recording(recording_rel):
    guard = require_panel_permission("reports")
    if guard:
        return guard
    normalized = Path(recording_rel)
    if normalized.is_absolute() or ".." in normalized.parts:
        abort(404)
    account_number = current_account_number()
    if not normalized.parts or normalized.parts[0] != account_number:
        abort(403)
    target = (MONITOR_DIR / normalized).resolve()
    account_root = (MONITOR_DIR / account_number).resolve()
    if not str(target).startswith(str(account_root)) or not target.exists():
        abort(404)
    try:
        target.unlink()
        matching_uniqueids = [
            call["uniqueid"]
            for call in calls_for_account(account_number)
            if call.get("recording_rel") == str(normalized)
        ]
        delete_ratings_for_uniqueids(account_number, matching_uniqueids)
        remove_panel_call_log_entries(account_number, recording_rel=str(normalized))
        flash("فایل صوتی حذف شد.", "success")
    except OSError:
        flash("حذف فایل صوتی ناموفق بود.", "error")
    return redirect(request.referrer or url_for("user_dashboard"))


@app.route("/panel/recordings/delete-all", methods=["POST"])
def delete_all_recordings():
    guard = require_panel_permission("reports")
    if guard:
        return guard
    account_number = current_account_number()
    deleted = 0
    for path in recordings_for_account(account_number):
        try:
            path.unlink()
            deleted += 1
        except OSError:
            continue
    root = recording_root(account_number)
    if root.exists():
        for directory in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda item: len(item.parts), reverse=True):
            try:
                directory.rmdir()
            except OSError:
                pass
    delete_ratings_for_uniqueids(account_number, [call["uniqueid"] for call in calls_for_account(account_number)])
    remove_panel_call_log_entries(account_number)
    flash(f"{deleted} فایل صوتی حذف شد.", "success")
    return redirect(request.referrer or url_for("user_dashboard"))


@app.route("/panel/webrtc-config")
def user_webrtc_config():
    guard = require_panel_permission("calls")
    if guard:
        return guard
    account = fetch_account(current_account_number())
    return {
        "label": account["label"],
        "number": account["number"],
        "username": account["webrtc_username"],
        "password": account["webrtc_password"],
        "domain": SIP_DOMAIN,
        "ws_url": SIP_WS_URL,
        "display_name": account["label"],
    }


@app.route("/panel/recording/<path:recording_rel>")
def serve_recording(recording_rel):
    guard = require_panel_permission("reports")
    if guard:
        return guard
    normalized = Path(recording_rel)
    if normalized.is_absolute() or ".." in normalized.parts:
        abort(404)
    account_number = current_account_number()
    if not normalized.parts or normalized.parts[0] != account_number:
        abort(403)
    target = (MONITOR_DIR / normalized).resolve()
    account_root = (MONITOR_DIR / account_number).resolve()
    if not str(target).startswith(str(account_root)) or not target.exists():
        abort(404)
    return send_file(target, mimetype="audio/wav", conditional=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "init-db":
        init_db()
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "cleanup-recordings":
        number = sys.argv[2] if len(sys.argv) > 2 else ""
        limit_mb = int(sys.argv[3]) if len(sys.argv) > 3 else 0
        deleted = cleanup_recordings_for_account(number, limit_mb)
        print(len(deleted))
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "sms-send":
        account_number = sys.argv[2] if len(sys.argv) > 2 else ""
        from_number = sys.argv[3] if len(sys.argv) > 3 else ""
        to_suffix = sys.argv[4] if len(sys.argv) > 4 else ""
        selected_target = sys.argv[5] if len(sys.argv) > 5 else ""
        with app.app_context():
            ok = process_sms_notification(account_number, from_number, to_suffix, selected_target)
        print("ok" if ok else "skipped")
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "external-hook":
        account_number = sys.argv[2] if len(sys.argv) > 2 else ""
        from_number = sys.argv[3] if len(sys.argv) > 3 else ""
        digit = sys.argv[4] if len(sys.argv) > 4 else ""
        webhook_url = sys.argv[5] if len(sys.argv) > 5 else ""
        uniqueid = sys.argv[6] if len(sys.argv) > 6 else ""
        ok = send_external_call_webhook(account_number, from_number, digit, webhook_url, uniqueid)
        print("ok" if ok else "skipped")
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "save-rating":
        account_number = sys.argv[2] if len(sys.argv) > 2 else ""
        uniqueid = sys.argv[3] if len(sys.argv) > 3 else ""
        operator_number = sys.argv[4] if len(sys.argv) > 4 else ""
        caller_number = sys.argv[5] if len(sys.argv) > 5 else ""
        pressed_key = sys.argv[6] if len(sys.argv) > 6 else ""
        rating = sys.argv[7] if len(sys.argv) > 7 else ""
        ok = save_call_rating(account_number, uniqueid, operator_number, caller_number, pressed_key, rating)
        print("ok" if ok else "skipped")
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "set-admin-password":
        # Usage: voip_panel_app.py set-admin-password <username> <password>
        if len(sys.argv) < 4:
            print("usage: voip_panel_app.py set-admin-password <username> <password>", file=sys.stderr)
            raise SystemExit(2)
        init_db()
        conn = sqlite3.connect(DB_PATH)
        row = conn.execute("SELECT id FROM admin_users ORDER BY id LIMIT 1").fetchone()
        conn.execute(
            "UPDATE admin_users SET username = ?, password_plain = '', password_hash = ?, updated_at = ? WHERE id = ?",
            (sys.argv[2], generate_password_hash(sys.argv[3]), datetime.utcnow().isoformat(), row[0]),
        )
        conn.commit()
        conn.close()
        print("ok")
        raise SystemExit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "regenerate":
        # Rewrite all generated Asterisk files from the database and reload Asterisk.
        init_db()
        reload_asterisk_dialplan()
        reload_asterisk_moh()
        print("ok")
        raise SystemExit(0)
    # Development server only. In production run gunicorn behind nginx (see deploy/).
    init_db()
    app.run(host=os.environ.get("ZIVOIP_PANEL_BIND", "127.0.0.1"), port=int(os.environ.get("ZIVOIP_PANEL_PORT", "5000")))
