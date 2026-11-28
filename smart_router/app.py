"""ZiVoip Smart Router: speech-based call routing for the ZiVoip panel.

The caller says what they need, the audio is transcribed server-side (Vosk or
whisper.cpp), a weighted keyword classifier picks a service and department, and the
call is sent to the configured operators. Anything uncertain falls back to the normal
ZiVoip IVR of that account.
"""
import hmac
import os
import secrets
import sqlite3
import subprocess
import shutil
import sys
import requests
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import Flask, Response, flash, jsonify, redirect, render_template, request, send_file, session, url_for



def load_env_file(path=None):
    """Load /etc/zivoip/zivoip.env without overriding variables already set."""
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

from asr import transcribe_audio  # noqa: E402
from classifier import classify_text, ensure_config_shape, load_config, save_config  # noqa: E402


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("ZIVOIP_ROUTER_DATA", str(BASE_DIR / "data")))
CONFIG_PATH = Path(os.environ.get("ZIVOIP_ROUTER_CONFIG", str(DATA_DIR / "services.json")))
EXAMPLE_CONFIG_PATH = BASE_DIR / "config" / "services.example.json"
DB_PATH = DATA_DIR / "smart_router.db"
RECORDING_DIR = DATA_DIR / "recordings"
PANEL_DB_PATH = Path(os.environ.get("ZIVOIP_PANEL_DATA", "/var/lib/zivoip/panel")) / "voip_panel.db"
ASTERISK_CONF_DIR = Path(os.environ.get("ASTERISK_CONF_DIR", "/etc/asterisk"))
ASTERISK_CONTEXT_FILE = ASTERISK_CONF_DIR / "zivoip-smart-router.conf"
ASTERISK_CUSTOM_SOUND_DIR = Path(os.environ.get("ASTERISK_SOUNDS_DIR", "/var/lib/asterisk/sounds")) / "custom"
AGI_SCRIPT = BASE_DIR / "agi" / "route_call.py"
PYTHON_BIN = os.environ.get("ZIVOIP_PYTHON", sys.executable or "/usr/bin/python3")
PUBLIC_PREFIX = "/smart-router"
PANEL_LOGIN_URL = os.environ.get("ZIVOIP_PANEL_URL", "/")
API_TOKEN = os.environ.get("ZIVOIP_ROUTER_API_TOKEN", "")

app = Flask(__name__, static_url_path=f"{PUBLIC_PREFIX}/static")
# Same secret and cookie as the panel: users sign in once on the panel.
_secret = os.environ.get("ZIVOIP_SECRET_KEY", "")
if not _secret:
    _secret = secrets.token_urlsafe(48)
    print("WARNING: ZIVOIP_SECRET_KEY is not set; single sign-on with the panel will not work.", file=sys.stderr)
app.secret_key = _secret
app.config.update(
    SESSION_COOKIE_NAME=os.environ.get("ZIVOIP_SESSION_COOKIE", "zivoip_session"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("ZIVOIP_COOKIE_SECURE", "1") == "1",
    MAX_CONTENT_LENGTH=int(os.environ.get("ZIVOIP_MAX_UPLOAD_MB", "32")) * 1024 * 1024,
)


def ensure_config_file():
    """Create the private services.json from the public example on first start."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        shutil.copyfile(EXAMPLE_CONFIG_PATH, CONFIG_PATH)


def load_router_config():
    ensure_config_file()
    return ensure_config_shape(load_config(CONFIG_PATH))


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECORDING_DIR.mkdir(parents=True, exist_ok=True)
    ensure_config_file()
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                caller TEXT NOT NULL DEFAULT '',
                account_number TEXT NOT NULL DEFAULT '',
                uniqueid TEXT NOT NULL DEFAULT '',
                transcript TEXT NOT NULL DEFAULT '',
                service TEXT NOT NULL DEFAULT '',
                department TEXT NOT NULL DEFAULT '',
                destination TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0,
                routed INTEGER NOT NULL DEFAULT 0,
                summary TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT ''
            )
            """
        )
        cols = {row[1] for row in db.execute("PRAGMA table_info(calls)").fetchall()}
        if "audio_path" not in cols:
            db.execute("ALTER TABLE calls ADD COLUMN audio_path TEXT NOT NULL DEFAULT ''")
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS service_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                call_id INTEGER,
                caller TEXT NOT NULL DEFAULT '',
                account_number TEXT NOT NULL DEFAULT '',
                uniqueid TEXT NOT NULL DEFAULT '',
                transcript TEXT NOT NULL DEFAULT '',
                service TEXT NOT NULL DEFAULT '',
                service_label TEXT NOT NULL DEFAULT '',
                department TEXT NOT NULL DEFAULT '',
                department_label TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0,
                summary TEXT NOT NULL DEFAULT '',
                audio_path TEXT NOT NULL DEFAULT '',
                sms_sent INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL DEFAULT ''
            )
            """
        )
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS operator_ratings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                account_number TEXT NOT NULL DEFAULT '',
                uniqueid TEXT NOT NULL DEFAULT '',
                operator_number TEXT NOT NULL DEFAULT '',
                caller TEXT NOT NULL DEFAULT '',
                service TEXT NOT NULL DEFAULT '',
                department TEXT NOT NULL DEFAULT '',
                rating INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                UNIQUE(account_number, uniqueid, operator_number)
            )
            """
        )
        db.execute(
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
        if db.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0:
            seed_notes(db)


def seed_notes(db):
    now = datetime.utcnow().isoformat()
    notes = [
        (
            "How classification works",
            "The router uses weighted keyword scoring: each service and department has keywords, the best "
            "service and department scores are combined into a confidence value, and calls below the "
            "minimum confidence go back to the normal IVR. The model is light enough for small servers "
            "and every decision can be explained.",
        ),
        (
            "Keyword weights",
            "Add a weight to important keywords with ^, for example payment^3 or hosting^2. Keywords "
            "without a weight count as 1.",
        ),
        (
            "Keyword suggestions",
            "The suggestions list is built from recent transcripts. Use it to add frequent or "
            "mis-transcribed words to the right service or department.",
        ),
    ]
    db.executemany("INSERT INTO notes (created_at, title, body) VALUES (?, ?, ?)", [(now, title, body) for title, body in notes])


def resolve_session_identity():
    """Map the shared panel session to a Smart Router role.

    - panel admin            -> router admin
    - account owner / colleague with IVR permission -> router "account" role, only if
      the admin enabled Smart Router for that account number.
    """
    role = session.get("role")
    if role == "admin":
        return "admin", ""
    if role == "user":
        return "account", session.get("account_number", "")
    if role == "colleague" and (session.get("permissions") or {}).get("ivr"):
        return "account", session.get("account_number", "")
    return "", ""


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        role, number = resolve_session_identity()
        if not role:
            return redirect(f"{PANEL_LOGIN_URL}?next={PUBLIC_PREFIX}/")
        if role == "account" and not current_account_config():
            return render_template("not_enabled.html", panel_url=PANEL_LOGIN_URL), 403
        if role == "admin" or endpoint_allowed(request.endpoint):
            return fn(*args, **kwargs)
        flash("دسترسی این اکانت به این بخش فعال نیست.")
        return redirect(PUBLIC_PREFIX + "/")

    return wrapper


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token
CSRF_EXEMPT_ENDPOINTS = {"api_transcribe", "api_classify", "static"}


@app.before_request
def csrf_protect():
    if request.method in {"GET", "HEAD", "OPTIONS"} or request.endpoint in CSRF_EXEMPT_ENDPOINTS:
        return None
    expected = session.get("_csrf_token", "")
    sent = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token", "")
    if not expected or not sent or not hmac.compare_digest(expected, sent):
        return Response("CSRF token missing or invalid. Reload the page and try again.", status=400)
    return None


def require_internal_api(fn):
    """The transcription API is meant for the local AGI script only.

    Requests are accepted when they come straight from localhost (nginx always adds
    X-Forwarded-For, so proxied internet traffic is rejected) or when they carry the
    ZIVOIP_ROUTER_API_TOKEN in the X-ZiVoip-Token header.
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = request.headers.get("X-ZiVoip-Token", "")
        if API_TOKEN and token and hmac.compare_digest(API_TOKEN, token):
            return fn(*args, **kwargs)
        direct_local = request.remote_addr in {"127.0.0.1", "::1"} and not request.headers.get("X-Forwarded-For")
        if direct_local:
            return fn(*args, **kwargs)
        return jsonify({"ok": False, "error": "forbidden"}), 403

    return wrapper


SECTION_ENDPOINTS = {
    "test": {"dashboard", "test_text", "upload_audio", "api_test_call", "global_sound", "route_sound"},
    "routes": {"dashboard", "settings", "route_sound"},
    "knowledge": {"dashboard", "knowledge"},
    "prompts": {"dashboard", "prompts", "global_sound", "route_sound"},
    "calls": {"dashboard", "clear_logs", "delete_log", "call_audio"},
    "requests": {"dashboard", "request_audio", "clear_requests", "delete_request"},
    "reports": {"dashboard", "call_audio", "clear_reports", "delete_report"},
    "ratings": {"dashboard"},
    "notes": {"dashboard", "add_note", "delete_note"},
    "accounts": {"dashboard"},
}


# Routes, knowledge and prompts are shared by every account on the server, so by
# default account users only test, see their own requests/reports and ratings.
DEFAULT_ACCOUNT_PERMISSIONS = ["test", "requests", "reports", "ratings"]


def current_account_config(config=None):
    role, number = resolve_session_identity()
    if role != "account" or not number:
        return None
    config = config or load_router_config()
    return next((item for item in config.get("accounts", []) if item.get("number") == number), None)


def current_account_number():
    """Account number the current user is limited to, or "" for the admin."""
    role, number = resolve_session_identity()
    return "" if role == "admin" else number


def is_admin():
    return resolve_session_identity()[0] == "admin"


def current_permissions(config=None):
    if is_admin():
        return sorted(SECTION_ENDPOINTS)
    account = current_account_config(config)
    if not account:
        return []
    return account.get("permissions") or DEFAULT_ACCOUNT_PERMISSIONS


def endpoint_allowed(endpoint):
    if not endpoint:
        return True
    if is_admin():
        return True
    if endpoint in {"logout", "login", "static"}:
        return True
    permissions = set(current_permissions())
    allowed_endpoints = set()
    for section in permissions:
        allowed_endpoints.update(SECTION_ENDPOINTS.get(section, set()))
    return endpoint in allowed_endpoints


def can_access(section):
    return is_admin() or section in set(current_permissions())


def admin_required():
    if not is_admin():
        flash("این بخش فقط برای ادمین فعال است.")
        return False
    return True


app.jinja_env.globals["can_access"] = can_access


@app.before_request
def ensure_prefix():
    if PUBLIC_PREFIX and request.path == PUBLIC_PREFIX:
        return redirect(PUBLIC_PREFIX + "/")
    return None


def prefixed(endpoint, **values):
    return url_for(endpoint, **values)


app.jinja_env.globals["prefixed"] = prefixed


def asr_configured():
    engine = os.environ.get("ASR_ENGINE", "vosk")
    if engine == "vosk":
        return Path(os.environ.get("VOSK_MODEL_FA", "/opt/zivoip/models/vosk-model-small-fa-0.42")).exists()
    return bool(os.environ.get("WHISPER_BIN") and os.environ.get("WHISPER_MODEL"))


@app.route("/smart-router/login")
def login():
    return redirect(f"{PANEL_LOGIN_URL}?next={PUBLIC_PREFIX}/")


@app.route("/smart-router/logout")
def logout():
    return redirect("/logout")


def record_result(result, caller="", account_number="", uniqueid="", source="web", audio_path="", suppress_sms=False):
    with sqlite3.connect(DB_PATH) as db:
        cursor = db.execute(
            """
            INSERT INTO calls
            (created_at, caller, account_number, uniqueid, transcript, service, department, destination, confidence, routed, summary, source, audio_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.utcnow().isoformat(),
                caller,
                account_number,
                uniqueid,
                result.get("text", ""),
                result.get("service", ""),
                result.get("department", ""),
                result.get("destination", ""),
                float(result.get("confidence", 0)),
                1 if result.get("should_route") else 0,
                result.get("summary", ""),
                source,
                str(audio_path or ""),
            ),
        )
        call_id = cursor.lastrowid
        if result.get("register_request"):
            sms_sent = False if suppress_sms else send_request_sms(result, caller)
            db.execute(
                """
                INSERT INTO service_requests
                (created_at, call_id, caller, account_number, uniqueid, transcript, service, service_label, department, department_label, confidence, summary, audio_path, sms_sent)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.utcnow().isoformat(),
                    call_id,
                    caller,
                    account_number,
                    uniqueid,
                    result.get("text", ""),
                    result.get("service", ""),
                    result.get("service_label", ""),
                    result.get("department", ""),
                    result.get("department_label", ""),
                    float(result.get("confidence", 0)),
                    result.get("summary", ""),
                    str(audio_path or ""),
                    1 if sms_sent else 0,
                ),
            )
        return call_id


def send_request_sms(result, caller):
    config = load_router_config()
    sms = config.get("sms", {})
    if not (result.get("send_request_sms") and sms.get("enabled")):
        return False
    required = ("api_key", "sender_number", "admin_mobile", "pattern_code")
    if not all(str(sms.get(key, "")).strip() for key in required):
        return False
    label = f"{result.get('service_label') or result.get('service')} - {result.get('department_label') or result.get('department')}"
    if result.get("register_request"):
        label = f"{label} - ثبت درخواست"
    payload = {
        "sending_type": "pattern",
        "from_number": sms["sender_number"].strip(),
        "code": sms["pattern_code"].strip(),
        "recipients": [sms["admin_mobile"].strip()],
        "params": {"from": str(caller or "نامشخص").strip(), "to": label},
    }
    try:
        response = requests.post(
            config.get("sms", {}).get("base_url", "https://edge.ippanel.com/v1").rstrip("/") + "/api/send",
            headers={"Authorization": sms["api_key"].strip(), "Content-Type": "application/json"},
            json=payload,
            timeout=12,
        )
        response.raise_for_status()
        data = response.json() if response.content else {}
        meta = data.get("meta", {}) if isinstance(data, dict) else {}
        return bool(meta.get("status", True))
    except Exception as exc:
        app.logger.warning("request SMS failed: %s", exc)
        return False


def account_filter(prefix="WHERE"):
    """SQL fragment restricting rows to the signed-in account (empty for admin)."""
    number = current_account_number()
    if not number:
        return "", ()
    return f" {prefix} account_number = ?", (number,)


def recent_calls(limit=30):
    where, params = account_filter()
    with sqlite3.connect(DB_PATH) as db:
        db.row_factory = sqlite3.Row
        return db.execute(f"SELECT * FROM calls{where} ORDER BY id DESC LIMIT ?", (*params, limit)).fetchall()


def all_calls(limit=200):
    return recent_calls(limit)


def all_requests(limit=200):
    where, params = account_filter()
    with sqlite3.connect(DB_PATH) as db:
        db.row_factory = sqlite3.Row
        return db.execute(f"SELECT * FROM service_requests{where} ORDER BY id DESC LIMIT ?", (*params, limit)).fetchall()


def operator_rating_summary(limit=200):
    where, params = account_filter("AND")
    with sqlite3.connect(DB_PATH) as db:
        db.row_factory = sqlite3.Row
        summary = db.execute(
            f"""
            SELECT operator_number, COUNT(*) AS rating_count, AVG(rating) AS average_rating
            FROM operator_ratings
            WHERE active = 1{where}
            GROUP BY operator_number
            ORDER BY average_rating DESC, rating_count DESC, operator_number
            """,
            params,
        ).fetchall()
        recent = db.execute(
            f"""
            SELECT *
            FROM operator_ratings
            WHERE active = 1{where}
            ORDER BY id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
    return summary, recent


def panel_accounts():
    """Accounts defined in the ZiVoip panel (read-only), for the enable list."""
    try:
        with sqlite3.connect(f"file:{PANEL_DB_PATH}?mode=ro", uri=True) as db:
            return [{"number": row[0], "label": row[1]} for row in db.execute("SELECT number, label FROM accounts ORDER BY number")]
    except sqlite3.Error:
        return []


def all_notes():
    with sqlite3.connect(DB_PATH) as db:
        db.row_factory = sqlite3.Row
        return db.execute("SELECT * FROM notes ORDER BY id DESC").fetchall()


def keyword_suggestions(limit=40):
    stopwords = {
        "من", "یه", "یک", "برای", "دارم", "داریم", "مشکل", "سلام", "خواستم", "میشه", "میکنم", "کردم",
        "که", "از", "به", "رو", "را", "در", "این", "اون", "با", "و", "یا", "the", "and", "for", "with",
    }
    counts = {}
    with sqlite3.connect(DB_PATH) as db:
        where, params = account_filter("AND")
        for (text,) in db.execute(f"SELECT transcript FROM calls WHERE transcript != ''{where} ORDER BY id DESC LIMIT 200", params):
            for token in text.replace("،", " ").replace(",", " ").split():
                token = token.strip().lower()
                if len(token) < 3 or token in stopwords:
                    continue
                counts[token] = counts.get(token, 0) + 1
    return [item for item, _ in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]]


@app.route("/")
@app.route("/smart-router/")
@require_auth
def dashboard():
    config = load_router_config()
    rating_summary, recent_ratings = operator_rating_summary()
    return render_template(
        "dashboard.html",
        config=config,
        calls=recent_calls(),
        report_calls=all_calls(100),
        requests=all_requests(200),
        rating_summary=rating_summary,
        recent_ratings=recent_ratings,
        notes=all_notes(),
        keyword_suggestions=keyword_suggestions(),
        asr_configured=asr_configured(),
        integration_address=f"Local/s@zi-ai-router-{current_account_number()}" if current_account_number() else "Local/s@zi-ai-router-<account number>",
        api_address="http://127.0.0.1:5095" + PUBLIC_PREFIX + "/api/transcribe",
        panel_accounts=panel_accounts(),
        panel_url=PANEL_LOGIN_URL,
        current_account=current_account_number(),
        is_admin=is_admin(),
    )


@app.route("/smart-router/settings", methods=["POST"])
@require_auth
def settings():
    config = load_router_config()
    config["min_confidence"] = max(0.0, min(float(request.form.get("min_confidence", config.get("min_confidence", 0.42))), 0.99))
    config["language"] = request.form.get("language", config.get("language", "fa"))
    capture = config["capture_settings"]
    capture["speech_end_silence_seconds"] = max(1, min(int(request.form.get("speech_end_silence_seconds", capture.get("speech_end_silence_seconds", 4)) or 4), 20))
    capture["max_record_seconds"] = max(4, min(int(request.form.get("max_record_seconds", capture.get("max_record_seconds", 25)) or 25), 120))
    capture["barge_silence_ms"] = max(80, min(int(request.form.get("barge_silence_ms", capture.get("barge_silence_ms", 150)) or 150), 2000))
    capture["barge_min_talk_ms"] = max(30, min(int(request.form.get("barge_min_talk_ms", capture.get("barge_min_talk_ms", 40)) or 40), 1000))
    capture["smart_no_speech_timeout"] = max(5, min(int(request.form.get("smart_no_speech_timeout", capture.get("smart_no_speech_timeout", 60)) or 60), 180))
    capture["ivr_no_input_timeout"] = max(5, min(int(request.form.get("ivr_no_input_timeout", capture.get("ivr_no_input_timeout", 60)) or 60), 300))
    capture["dtmf_stop_enabled"] = request.form.get("dtmf_stop_enabled") == "1"
    sms = config["sms"]
    sms["enabled"] = request.form.get("sms_enabled") == "1"
    sms["api_key"] = request.form.get("sms_api_key", sms.get("api_key", "")).strip()
    sms["sender_number"] = request.form.get("sms_sender_number", sms.get("sender_number", "")).strip()
    sms["admin_mobile"] = request.form.get("sms_admin_mobile", sms.get("admin_mobile", "")).strip()
    sms["pattern_code"] = request.form.get("sms_pattern_code", sms.get("pattern_code", "")).strip()
    sms["base_url"] = request.form.get("sms_base_url", sms.get("base_url", "https://edge.ippanel.com/v1")).strip() or "https://edge.ippanel.com/v1"
    for route_id, route in config["routes"].items():
        route["destination"] = request.form.get(f"destination_{route_id}", "").strip()
    for service in config["services"]:
        active_departments = service.get("departments") or list(config["routes"])
        for department in active_departments:
            prefix = f"route_{service['id']}_{department}"
            operators = [
                item.strip()
                for item in request.form.get(f"{prefix}_operators", "").replace("\n", ",").split(",")
                if item.strip()
            ]
            config["route_matrix"][service["id"]][department] = {
                "operators": operators,
                "ring_mode": request.form.get(f"{prefix}_ring_mode", "sequential"),
                "timeout": max(5, min(int(request.form.get(f"{prefix}_timeout", config.get("default_timeout", 10)) or 10), 60)),
                "retry_seconds": max(10, min(int(request.form.get(f"{prefix}_retry_seconds", 60) or 60), 600)),
                "confirm_prompt": config["route_matrix"][service["id"]][department].get("confirm_prompt", ""),
                "register_request": request.form.get(f"{prefix}_register_request") == "1",
                "send_request_sms": request.form.get(f"{prefix}_send_request_sms") == "1",
                "request_registered_prompt": config["route_matrix"][service["id"]][department].get("request_registered_prompt", ""),
            }
            upload = request.files.get(f"{prefix}_confirm_prompt")
            if upload and upload.filename:
                rel = save_asterisk_prompt(upload, f"confirm-{service['id']}-{department}")
                config["route_matrix"][service["id"]][department]["confirm_prompt"] = rel
            request_upload = request.files.get(f"{prefix}_request_registered_prompt")
            if request_upload and request_upload.filename:
                rel = save_asterisk_prompt(request_upload, f"request-registered-{service['id']}-{department}")
                config["route_matrix"][service["id"]][department]["request_registered_prompt"] = rel
    save_config(CONFIG_PATH, config)
    apply_asterisk_context(config)
    flash("تنظیمات ذخیره شد.")
    return redirect(PUBLIC_PREFIX + "/")


@app.route("/smart-router/knowledge", methods=["POST"])
@require_auth
def knowledge():
    config = load_router_config()
    delete_services = set(request.form.getlist("delete_service"))
    delete_departments = set(request.form.getlist("delete_department"))
    config["services"] = [service for service in config["services"] if service["id"] not in delete_services]
    for service_id in delete_services:
        config.get("route_matrix", {}).pop(service_id, None)
    for dep_id in delete_departments:
        config.get("departments", {}).pop(dep_id, None)
        config.get("routes", {}).pop(dep_id, None)
        for service in config.get("services", []):
            service["departments"] = [item for item in service.get("departments", []) if item != dep_id]
        for service_routes in config.get("route_matrix", {}).values():
            service_routes.pop(dep_id, None)

    for service in config["services"]:
        service["name_fa"] = request.form.get(f"service_{service['id']}_name_fa", service.get("name_fa", "")).strip() or service.get("name_fa", "")
        service["name_en"] = request.form.get(f"service_{service['id']}_name_en", service.get("name_en", "")).strip() or service.get("name_en", "")
        service["keywords"] = split_keywords(request.form.get(f"service_{service['id']}_keywords", ""))
        service["departments"] = [
            dep_id for dep_id in config.get("routes", {})
            if request.form.get(f"service_{service['id']}_department_{dep_id}") == "1"
        ] or service.get("departments", [])
    for dep_id, keywords in list(config["departments"].items()):
        config["departments"][dep_id] = split_keywords(request.form.get(f"department_{dep_id}_keywords", ""))
        if dep_id in config["routes"]:
            config["routes"][dep_id]["label_fa"] = request.form.get(f"department_{dep_id}_label", config["routes"][dep_id].get("label_fa", dep_id)).strip() or config["routes"][dep_id].get("label_fa", dep_id)

    new_service_id = slug(request.form.get("new_service_id", ""))
    if new_service_id and new_service_id not in {item["id"] for item in config["services"]}:
        config["services"].append({
            "id": new_service_id,
            "name_fa": request.form.get("new_service_name_fa", new_service_id).strip() or new_service_id,
            "name_en": request.form.get("new_service_name_en", new_service_id).strip() or new_service_id,
            "keywords": split_keywords(request.form.get("new_service_keywords", "")),
            "departments": request.form.getlist("new_service_departments") or list(config.get("routes", {})),
        })
    new_dep_id = slug(request.form.get("new_department_id", ""))
    if new_dep_id and new_dep_id not in config["departments"]:
        config["departments"][new_dep_id] = split_keywords(request.form.get("new_department_keywords", ""))
        config["routes"][new_dep_id] = {"label_fa": request.form.get("new_department_label", new_dep_id).strip() or new_dep_id, "destination": ""}
    save_config(CONFIG_PATH, ensure_config_shape(config))
    flash("دانش تشخیص و ساختار سرویس‌ها ذخیره شد.")
    return redirect(PUBLIC_PREFIX + "/#knowledge")


@app.route("/smart-router/notes", methods=["POST"])
@require_auth
def add_note():
    title = request.form.get("title", "").strip()
    body = request.form.get("body", "").strip()
    if title or body:
        with sqlite3.connect(DB_PATH) as db:
            db.execute("INSERT INTO notes (created_at, title, body) VALUES (?, ?, ?)", (datetime.utcnow().isoformat(), title or "یادداشت", body))
    flash("یادداشت ذخیره شد.")
    return redirect(PUBLIC_PREFIX + "/#notes")


@app.route("/smart-router/notes/<int:note_id>/delete", methods=["POST"])
@require_auth
def delete_note(note_id):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    flash("یادداشت حذف شد.")
    return redirect(PUBLIC_PREFIX + "/#notes")


def split_keywords(value):
    return [item.strip() for item in (value or "").replace("\n", ",").split(",") if item.strip()]


def slug(value):
    cleaned = "".join(ch.lower() if ch.isalnum() else "-" for ch in (value or "").strip())
    cleaned = "-".join(part for part in cleaned.split("-") if part)
    return cleaned[:50]


def save_asterisk_prompt(upload, name):
    sound_dir = ASTERISK_CUSTOM_SOUND_DIR
    sound_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = BASE_DIR / "data" / "prompt-uploads"
    raw_dir.mkdir(parents=True, exist_ok=True)
    safe_name = "zi_ai_" + (slug(name).replace("-", "_") or "prompt")
    raw = raw_dir / f"{safe_name}{Path(upload.filename).suffix or '.webm'}"
    upload.save(raw)
    target = sound_dir / f"{safe_name}.wav"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(raw), "-ar", "8000", "-ac", "1", "-acodec", "pcm_s16le", str(target)
    ], check=True, timeout=20)
    alaw_target = sound_dir / f"{safe_name}.alaw"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(target), "-ar", "8000", "-ac", "1", "-acodec", "pcm_alaw", "-f", "alaw", str(alaw_target)
    ], check=True, timeout=20)
    for prompt_file in (target, alaw_target):
        shutil.chown(prompt_file, user="asterisk", group="asterisk")
        prompt_file.chmod(0o644)
    return f"custom/{safe_name}"


def sound_path_from_rel(rel):
    if not rel:
        return None
    if rel.startswith("custom/"):
        return ASTERISK_CUSTOM_SOUND_DIR / f"{rel.removeprefix('custom/')}.wav"
    return None


def render_account_context(config, account):
    capture = config["capture_settings"]
    welcome_prompt = config.get("audio_prompts", {}).get("welcome") or "custom/zi_ai_welcome"
    fallback_prompt = config.get("audio_prompts", {}).get("fallback", "")
    unavailable_prompt = config.get("audio_prompts", {}).get("operator_unavailable", "")
    survey_prompt = config.get("audio_prompts", {}).get("survey", "")
    rating_thanks_prompt = config.get("audio_prompts", {}).get("rating_thanks", "")
    fallback_prompt_line = f" same => n,Playback({fallback_prompt})\n" if fallback_prompt else ""
    unavailable_prompt_line = f" same => n,Playback({unavailable_prompt})\n" if unavailable_prompt else " same => n,Playback(all-circuits-busy-now)\n"
    rating_thanks_line = f" same => n,Playback({rating_thanks_prompt})\n" if rating_thanks_prompt else ""
    # Generated by the panel for every account: jumps to the default IVR menu.
    fallback_context = f"panel-ivr-{account}-fallback"
    record_options = "kqy" if capture.get("dtmf_stop_enabled", True) else "kq"
    context = f"""[zi-ai-router-{account}]
exten => s,1,NoOp(Zi AI Router for {account})
 same => n,Answer()
 same => n(capture),NoOp(Capturing caller speech for AI routing)
 same => n,Set(ZI_AI_RX_AUDIO=/var/spool/asterisk/tmp/zi-ai-${{UNIQUEID}}-rx.wav)
 same => n,Set(ZI_AI_MIX_AUDIO=/var/spool/asterisk/tmp/zi-ai-${{UNIQUEID}}-mix.wav)
 same => n,MixMonitor(${{ZI_AI_MIX_AUDIO}},r(${{ZI_AI_RX_AUDIO}})i(ZI_AI_MIXMONITOR_ID))
 same => n,BackgroundDetect({welcome_prompt},{capture["barge_silence_ms"]},{capture["barge_min_talk_ms"]},{capture["barge_max_talk_ms"]},{capture["barge_analysis_ms"]})
 same => n,StopMixMonitor(${{ZI_AI_MIXMONITOR_ID}})
 same => n,Wait(0.2)
 same => n,WaitForNoise(300,1,{capture["smart_no_speech_timeout"]})
 same => n,Set(ZI_AI_POST_AUDIO=/var/spool/asterisk/tmp/zi-ai-${{UNIQUEID}}-post.wav)
 same => n,Record(${{ZI_AI_POST_AUDIO}},{capture["speech_end_silence_seconds"]},{capture["max_record_seconds"]},{record_options})
 same => n(process),AGI({AGI_SCRIPT},{account},${{ZI_AI_RX_AUDIO}},${{ZI_AI_POST_AUDIO}})
 same => n,GotoIf($["${{ZI_AI_STATUS}}"="no_input"]?no-input)
 same => n,GotoIf($["${{ZI_AI_STATUS}}"="confirm"]?confirm)
 same => n,Goto(fallback)
 same => n(confirm),NoOp(AI detected ${{ZI_AI_SERVICE}}/${{ZI_AI_DEPARTMENT}} confidence ${{ZI_AI_CONFIDENCE}})
 same => n,GotoIf($["${{ZI_AI_CONFIRM_PROMPT}}"=""]?route)
 same => n,Playback(${{ZI_AI_CONFIRM_PROMPT}})
 same => n,Set(TIMEOUT(digit)=8)
 same => n,Read(ZI_AI_CONFIRM,beep,1,,1,8)
 same => n,GotoIf($["${{ZI_AI_CONFIRM}}"="1"]?route:fallback)
 same => n(route),NoOp(AI route confirmed to ${{ZI_AI_DESTINATION}})
 same => n,GotoIf($["${{ZI_AI_REGISTER_REQUEST}}"="1"]?register)
 same => n,Set(ZI_AI_SURVEY_PROMPT={survey_prompt})
 same => n,Set(ZI_AI_RATING_THANKS_PROMPT={rating_thanks_prompt})
 same => n,GotoIf($["${{ZI_AI_DIAL_RESOURCE}}"=""]?unavailable)
 same => n,ExecIf($["${{ZI_AI_OPERATOR_NUMBER}}"=""]?Set(ZI_AI_OPERATOR_NUMBER=${{CUT(ZI_AI_OPERATORS,|,1)}}))
 same => n,Set(ZI_AI_DIAL_DEADLINE=$[${{EPOCH}} + ${{ZI_AI_RETRY_SECONDS}}])
 same => n,Set(ZI_AI_CALL_ANSWERED=0)
 same => n(ai-dial-loop),Set(ZI_AI_REMAINING=$[${{ZI_AI_DIAL_DEADLINE}} - ${{EPOCH}}])
 same => n,GotoIf($[${{ZI_AI_REMAINING}} <= 0]?unavailable)
 same => n,Set(ZI_AI_THIS_TIMEOUT=${{IF($[${{ZI_AI_REMAINING}} < ${{ZI_AI_OPERATOR_TIMEOUT}}]?${{ZI_AI_REMAINING}}:${{ZI_AI_OPERATOR_TIMEOUT}})}})
 same => n,Dial(${{ZI_AI_DIAL_RESOURCE}},${{ZI_AI_THIS_TIMEOUT}},mU(zi-ai-mark-answered^s^1)g)
 same => n,Set(ZI_AI_ANSWEREDTIME=${{IF($["${{ANSWEREDTIME}}"=""]?0:${{ANSWEREDTIME}})}})
 same => n,NoOp(SMART post Dial status=${{DIALSTATUS}} answeredtime=${{ZI_AI_ANSWEREDTIME}} marker=${{ZI_AI_CALL_ANSWERED}})
 same => n,GotoIf($["${{ZI_AI_CALL_ANSWERED}}"="1"]?survey)
 same => n,GotoIf($[${{ZI_AI_ANSWEREDTIME}} > 0]?survey)
 same => n,GotoIf($["${{DIALSTATUS}}"="ANSWER"]?survey)
 same => n,Goto(ai-dial-loop)
 same => n(register),NoOp(AI request registered for ${{ZI_AI_SERVICE}}/${{ZI_AI_DEPARTMENT}})
 same => n,ExecIf($["${{ZI_AI_REQUEST_REGISTERED_PROMPT}}"!=""]?Playback(${{ZI_AI_REQUEST_REGISTERED_PROMPT}}))
 same => n,Hangup()
 same => n(done),Hangup()
 same => n(unavailable),NoOp(AI operators unavailable)
{unavailable_prompt_line.rstrip()}
 same => n,Hangup()
 same => n(survey),NoOp(AI operator survey for ${{ZI_AI_OPERATOR_NUMBER}})
 same => n,GotoIf($["{1 if survey_prompt else 0}"="1"]?survey-ask:done)
 same => n(survey-ask),Set(TIMEOUT(digit)=8)
 same => n,Read(ZI_AI_RATING,{survey_prompt or 'beep'},1,,1,8)
 same => n,GotoIf($["${{ZI_AI_RATING}}" >= "1" & "${{ZI_AI_RATING}}" <= "5"]?survey-save:done)
 same => n(survey-save),System({PYTHON_BIN} {AGI_SCRIPT} {account} rating "${{UNIQUEID}}" "${{ZI_AI_OPERATOR_NUMBER}}" "${{CALLERID(num)}}" "${{ZI_AI_SERVICE}}" "${{ZI_AI_DEPARTMENT}}" "${{ZI_AI_RATING}}" &)
{rating_thanks_line.rstrip()}
 same => n,Hangup()
 same => n(fallback),NoOp(AI fallback: ${{ZI_AI_REASON}})
{fallback_prompt_line.rstrip()}
 same => n,Goto({fallback_context},s,1)
 same => n(no-input),NoOp(AI no caller input - routing to fallback IVR)
 same => n,Set(ZI_AI_REASON=no-input)
 same => n,Goto(fallback)

exten => talk,1,NoOp(Caller barge-in detected during AI welcome)
 same => n,StopMixMonitor(${{ZI_AI_MIXMONITOR_ID}})
 same => n,Wait(0.2)
 same => n,Set(ZI_AI_POST_AUDIO=/var/spool/asterisk/tmp/zi-ai-${{UNIQUEID}}-post.wav)
 same => n,Record(${{ZI_AI_POST_AUDIO}},{capture["speech_end_silence_seconds"]},{capture["max_record_seconds"]},{record_options})
 same => n,Goto(s,process)

exten => i,1,NoOp(AI caught invalid extension ${{INVALID_EXTEN}} and will process captured speech)
 same => n,Goto(s,process)

exten => t,1,NoOp(AI timeout while waiting for caller input - routing to fallback IVR)
 same => n,Set(ZI_AI_REASON=timeout)
 same => n,Goto(s,fallback)
"""
    return context


def apply_asterisk_context(config):
    """Write one [zi-ai-router-<number>] context per enabled account and reload."""
    config = ensure_config_shape(config)
    parts = [
        "; generated by ZiVoip Smart Router - do not edit by hand",
        "[zi-ai-mark-answered]",
        "exten => s,1,NoOp(Mark SMART operator call answered)",
        " same => n,Set(MASTER_CHANNEL(ZI_AI_CALL_ANSWERED)=1)",
        " same => n,Return()",
        "",
    ]
    for item in config.get("accounts", []):
        number = "".join(ch for ch in str(item.get("number", "")) if ch.isdigit())
        if number:
            parts.append(render_account_context(config, number))
    try:
        content = "\n".join(parts).rstrip() + "\n"
        if not ASTERISK_CONTEXT_FILE.exists() or ASTERISK_CONTEXT_FILE.read_text(encoding="utf-8") != content:
            ASTERISK_CONTEXT_FILE.write_text(content, encoding="utf-8")
            subprocess.run(["asterisk", "-rx", "dialplan reload"], check=False, timeout=10, capture_output=True)
    except Exception as exc:
        app.logger.warning("could not apply Asterisk context: %s", exc)


@app.route("/smart-router/sound/global/<key>")
@require_auth
def global_sound(key):
    config = load_router_config()
    path = sound_path_from_rel(config.get("audio_prompts", {}).get(key, ""))
    if not path or not path.exists():
        return Response("sound not found", status=404)
    return send_file(path, mimetype="audio/wav", as_attachment=False)


@app.route("/smart-router/sound/route/<service_id>/<department>")
@require_auth
def route_sound(service_id, department):
    config = load_router_config()
    cell = config.get("route_matrix", {}).get(service_id, {}).get(department, {})
    key = "request_registered_prompt" if request.args.get("kind") == "request" else "confirm_prompt"
    path = sound_path_from_rel(cell.get(key, ""))
    if not path or not path.exists():
        return Response("sound not found", status=404)
    return send_file(path, mimetype="audio/wav", as_attachment=False)


@app.route("/smart-router/logs/clear", methods=["POST"])
@require_auth
def clear_logs():
    with sqlite3.connect(DB_PATH) as db:
        where, params = account_filter()
        db.execute(f"DELETE FROM calls{where}", params)
    flash("لاگ‌ها حذف شدند.")
    return redirect(PUBLIC_PREFIX + "/#calls")


@app.route("/smart-router/logs/<int:call_id>/delete", methods=["POST"])
@require_auth
def delete_log(call_id):
    with sqlite3.connect(DB_PATH) as db:
        where, params = account_filter("AND")
        db.execute(f"DELETE FROM calls WHERE id = ?{where}", (call_id, *params))
    flash("لاگ حذف شد.")
    return redirect(PUBLIC_PREFIX + "/#calls")


@app.route("/smart-router/reports/clear", methods=["POST"])
@require_auth
def clear_reports():
    with sqlite3.connect(DB_PATH) as db:
        where, params = account_filter()
        db.execute(f"DELETE FROM calls{where}", params)
    flash("گزارش‌های تماس حذف شدند.")
    return redirect(PUBLIC_PREFIX + "/#reports")


@app.route("/smart-router/reports/<int:call_id>/delete", methods=["POST"])
@require_auth
def delete_report(call_id):
    with sqlite3.connect(DB_PATH) as db:
        where, params = account_filter("AND")
        db.execute(f"DELETE FROM calls WHERE id = ?{where}", (call_id, *params))
    flash("گزارش تماس حذف شد.")
    return redirect(PUBLIC_PREFIX + "/#reports")


@app.route("/smart-router/requests/clear", methods=["POST"])
@require_auth
def clear_requests():
    with sqlite3.connect(DB_PATH) as db:
        where, params = account_filter()
        db.execute(f"DELETE FROM service_requests{where}", params)
    flash("درخواست‌ها حذف شدند.")
    return redirect(PUBLIC_PREFIX + "/#requests")


@app.route("/smart-router/requests/<int:request_id>/delete", methods=["POST"])
@require_auth
def delete_request(request_id):
    with sqlite3.connect(DB_PATH) as db:
        where, params = account_filter("AND")
        db.execute(f"DELETE FROM service_requests WHERE id = ?{where}", (request_id, *params))
    flash("درخواست حذف شد.")
    return redirect(PUBLIC_PREFIX + "/#requests")


@app.route("/smart-router/accounts", methods=["POST"])
@require_auth
def accounts():
    """Enable Smart Router for a ZiVoip panel account."""
    if not admin_required():
        return redirect(PUBLIC_PREFIX + "/")
    config = load_router_config()
    config.setdefault("accounts", [])
    number = "".join(ch for ch in request.form.get("account_number", "") if ch.isdigit())
    known = {item["number"]: item["label"] for item in panel_accounts()}
    if not number:
        flash("شماره خط را انتخاب کنید.")
    elif number in {item.get("number") for item in config["accounts"]}:
        flash("این خط قبلا فعال شده است.")
    else:
        config["accounts"].append({
            "number": number,
            "label": request.form.get("account_label", "").strip() or known.get(number, number),
            "local_address": f"Local/s@zi-ai-router-{number}",
            "permissions": request.form.getlist("account_permissions") or DEFAULT_ACCOUNT_PERMISSIONS,
        })
        save_config(CONFIG_PATH, config)
        apply_asterisk_context(config)
        flash(f"مسیریاب هوشمند برای {number} فعال شد. در پنل، پردازشگر خارجی تلفن گویا را روی Local/s@zi-ai-router-{number} بگذارید.")
    return redirect(PUBLIC_PREFIX + "/#accounts")


@app.route("/smart-router/accounts/<number>/permissions", methods=["POST"])
@require_auth
def update_account_permissions(number):
    if not admin_required():
        return redirect(PUBLIC_PREFIX + "/")
    config = load_router_config()
    for account in config.get("accounts", []):
        if account.get("number") == number:
            account["permissions"] = request.form.getlist("permissions")
            break
    save_config(CONFIG_PATH, config)
    flash("دسترسی‌های اکانت ذخیره شد.")
    return redirect(PUBLIC_PREFIX + "/#accounts")


@app.route("/smart-router/accounts/<number>/delete", methods=["POST"])
@require_auth
def delete_account(number):
    if not admin_required():
        return redirect(PUBLIC_PREFIX + "/")
    config = load_router_config()
    config["accounts"] = [account for account in config.get("accounts", []) if account.get("number") != number]
    save_config(CONFIG_PATH, config)
    apply_asterisk_context(config)
    flash("مسیریاب هوشمند برای این خط غیرفعال شد. اگر در تلفن گویای پنل به آن ارجاع داده‌اید، آن را هم حذف کنید.")
    return redirect(PUBLIC_PREFIX + "/#accounts")


@app.route("/smart-router/test", methods=["POST"])
@require_auth
def test_text():
    config = load_router_config()
    text = request.form.get("text", "")
    result = classify_text(text, config)
    record_result(result, source="text-test", suppress_sms=True)
    return render_template("result.html", result=result, config=config)


@app.route("/smart-router/upload", methods=["POST"])
@require_auth
def upload_audio():
    upload = request.files.get("audio")
    if not upload:
        flash("فایل صوتی انتخاب نشده است.")
        return redirect(PUBLIC_PREFIX + "/")
    target = RECORDING_DIR / f"upload-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4)}"
    target = target.with_suffix(Path(upload.filename or "audio.wav").suffix or ".wav")
    upload.save(target)
    language = request.form.get("language", "")
    config = load_router_config()
    asr = transcribe_audio(target, language or config.get("language", "fa"))
    result = classify_text(asr.get("text", ""), config)
    result["asr"] = asr
    record_result(result, source="audio-upload", audio_path=target, suppress_sms=True)
    return render_template("result.html", result=result, config=config)


@app.route("/smart-router/prompts", methods=["POST"])
@require_auth
def prompts():
    config = load_router_config()
    prompt_dir = BASE_DIR / "data" / "prompts"
    prompt_dir.mkdir(parents=True, exist_ok=True)
    for key in config["audio_prompts"]:
        upload = request.files.get(f"prompt_{key}")
        if upload and upload.filename:
            rel = save_asterisk_prompt(upload, key)
            config["audio_prompts"][key] = rel
    save_config(CONFIG_PATH, config)
    apply_asterisk_context(config)
    flash("فایل‌های صوتی ذخیره شدند.")
    return redirect(PUBLIC_PREFIX + "/")


@app.route("/smart-router/api/test-call", methods=["POST"])
@require_auth
def api_test_call():
    upload = request.files.get("audio")
    if not upload:
        return jsonify({"ok": False, "error": "audio file is required"}), 400
    suffix = Path(upload.filename or "browser-call.webm").suffix or ".webm"
    target = RECORDING_DIR / f"browser-call-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4)}{suffix}"
    upload.save(target)
    config = load_router_config()
    asr = transcribe_audio(target, request.form.get("language", config.get("language", "fa")))
    result = classify_text(asr.get("text", ""), config)
    result["asr"] = asr
    record_result(result, source="browser-call-test", audio_path=target, suppress_sms=True)

    service_id = result.get("service", "")
    department = result.get("department", "")
    cell = config.get("route_matrix", {}).get(service_id, {}).get(department, {})
    result.update({
        "ok": True,
        "sms_suppressed": True,
        "welcome_prompt_url": url_for("global_sound", key="welcome"),
        "confirm_prompt_url": url_for("route_sound", service_id=service_id, department=department) if cell.get("confirm_prompt") else "",
        "request_registered_prompt_url": url_for("route_sound", service_id=service_id, department=department, kind="request") if cell.get("request_registered_prompt") else "",
        "global_request_prompt_url": url_for("global_sound", key="request_registered") if config.get("audio_prompts", {}).get("request_registered") else "",
    })
    return jsonify(result)


@app.route("/smart-router/api/classify", methods=["POST"])
@require_internal_api
def api_classify():
    payload = request.get_json(silent=True) or request.form
    result = classify_text(payload.get("text", ""), load_router_config())
    record_result(
        result,
        caller=payload.get("caller", ""),
        account_number=payload.get("account_number", ""),
        uniqueid=payload.get("uniqueid", ""),
        source=payload.get("source", "api"),
        suppress_sms=True,
    )
    return jsonify(result)


@app.route("/smart-router/api/transcribe", methods=["POST"])
@require_internal_api
def api_transcribe():
    upload = request.files.get("audio")
    if not upload:
        return jsonify({"ok": False, "error": "audio file is required"}), 400
    target = RECORDING_DIR / f"api-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4)}.wav"
    upload.save(target)
    config = load_router_config()
    asr = transcribe_audio(target, request.form.get("language", config.get("language", "fa")))
    result = classify_text(asr.get("text", ""), config)
    result["asr"] = asr
    record_result(result, caller=request.form.get("caller", ""), account_number=request.form.get("account_number", ""), uniqueid=request.form.get("uniqueid", ""), source="api-audio", audio_path=target)
    return jsonify(result)


@app.route("/smart-router/audio/<int:call_id>")
@require_auth
def call_audio(call_id):
    with sqlite3.connect(DB_PATH) as db:
        db.row_factory = sqlite3.Row
        where, params = account_filter("AND")
        row = db.execute(f"SELECT audio_path FROM calls WHERE id = ?{where}", (call_id, *params)).fetchone()
    if not row or not row["audio_path"] or not Path(row["audio_path"]).exists():
        return Response("audio not found", status=404)
    return send_file(row["audio_path"], as_attachment=False)


@app.route("/smart-router/request-audio/<int:request_id>")
@require_auth
def request_audio(request_id):
    with sqlite3.connect(DB_PATH) as db:
        db.row_factory = sqlite3.Row
        where, params = account_filter("AND")
        row = db.execute(f"SELECT audio_path FROM service_requests WHERE id = ?{where}", (request_id, *params)).fetchone()
    if not row or not row["audio_path"] or not Path(row["audio_path"]).exists():
        return Response("audio not found", status=404)
    return send_file(row["audio_path"], as_attachment=False)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "init":
        init_db()
        apply_asterisk_context(load_router_config())
        raise SystemExit(0)
    init_db()
    app.run(host="127.0.0.1", port=5095)
