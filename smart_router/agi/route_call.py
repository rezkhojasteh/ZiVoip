#!/usr/bin/env python3
"""ZiVoip Smart Router AGI script.

Called by the generated [zi-ai-router-<number>] dialplan:
  route_call.py <account> <audio files...>   transcribe + classify, set ZI_AI_* variables
  route_call.py <account> dial <ops> <mode> <timeout> <retry>
  route_call.py <account> rating <uniqueid> <operator> <caller> <service> <dept> <rating>
"""
import os
import random
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import requests




def load_env_file(path=None):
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

API_URL = os.environ.get("ZIVOIP_ROUTER_API", "http://127.0.0.1:5095/smart-router/api/transcribe")
API_TOKEN = os.environ.get("ZIVOIP_ROUTER_API_TOKEN", "")
DATA_DIR = Path(os.environ.get("ZIVOIP_ROUTER_DATA", str(Path(__file__).resolve().parent.parent / "data")))
DB_PATH = DATA_DIR / "smart_router.db"
TRUNK_HOST = os.environ.get("ZIVOIP_TRUNK_HOST", "voip.asiatech.ir")


def record_call_fallback(account, caller, uniqueid, reason, transcript=""):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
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
                source TEXT NOT NULL DEFAULT '',
                audio_path TEXT NOT NULL DEFAULT ''
            )
            """
        )
        db.execute(
            """
            INSERT INTO calls
            (created_at, caller, account_number, uniqueid, transcript, service, department, destination, confidence, routed, summary, source, audio_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.strftime("%Y-%m-%dT%H:%M:%S"),
                caller,
                account,
                uniqueid,
                transcript,
                "unknown",
                "support",
                "",
                0,
                0,
                f"SMART fallback: {reason}",
                "agi-fallback",
                "",
            ),
        )


def agi_read_env():

    env = {}
    while True:
        line = sys.stdin.readline().strip()
        if not line:
            break
        key, _, value = line.partition(":")
        env[key.strip()] = value.strip()
    return env


def agi_cmd(command):

    sys.stdout.write(command + "\n")
    sys.stdout.flush()
    return sys.stdin.readline()


def agi_exec(app, args):

    safe = str(args).replace('"', '\\"')
    return agi_cmd(f'EXEC {app} "{safe}"')


def agi_result(line):

    marker = "result="
    if marker not in line:
        return ""
    value = line.split(marker, 1)[1].split(" ", 1)[0].strip()
    return value.strip("()")


def stream_file(prompt):

    if prompt:
        agi_cmd(f'STREAM FILE "{str(prompt).replace(chr(34), "")}" ""')


def get_data(prompt, timeout_ms=8000, digits=1):

    if not prompt:
        return ""
    line = agi_cmd(f'GET DATA "{str(prompt).replace(chr(34), "")}" {int(timeout_ms)} {int(digits)}')
    return agi_result(line)


def dialstatus_value(status_line):

    match = re.search(r"\(([^)]+)\)", status_line or "")
    if match:
        return match.group(1).strip().upper()
    compact = str(status_line or "").strip().upper()
    return compact.split()[-1] if compact else ""


def set_var(name, value):

    safe = str(value).replace('"', '\\"')
    agi_cmd(f'SET VARIABLE {name} "{safe}"')


def get_var(name):

    line = agi_cmd(f"GET VARIABLE {name}")
    if "result=1" not in line:
        return ""
    if "(" in line and ")" in line:
        return line.rsplit("(", 1)[1].split(")", 1)[0].strip()
    return ""


def dial_resource(account, operators):

    resources = []
    for raw in operators or []:
        number = str(raw).strip()
        if not number:
            continue
        upper = number.upper()
        if "/" in number and upper.split("/", 1)[0] in {"PJSIP", "SIP", "LOCAL", "IAX2", "DAHDI"}:
            resources.append(number)
        else:
            resources.append(f"PJSIP/outbound-{account}/sip:{number}@{TRUNK_HOST}")
    return "&".join(resources)


def save_rating(account, uniqueid, operator_number, caller, service, department, rating):

    try:
        rating = int(str(rating).strip())
    except (TypeError, ValueError):
        return False
    if rating < 1 or rating > 5 or not operator_number:
        return False
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as db:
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
            INSERT INTO operator_ratings
            (created_at, account_number, uniqueid, operator_number, caller, service, department, rating, active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(account_number, uniqueid, operator_number) DO UPDATE SET
                caller = excluded.caller,
                service = excluded.service,
                department = excluded.department,
                rating = excluded.rating,


                created_at = excluded.created_at,
                active = 1
            """,
            (time.strftime("%Y-%m-%dT%H:%M:%S"), account, uniqueid, operator_number, caller, service, department, rating),
        )
    return True


def dial_one_by_one(account, operators, mode, timeout, retry_seconds, agi_env):

    pairs = [(str(operator).strip(), resource) for operator, resource in zip(operators or [], dial_resource(account, operators).split("&")) if resource]
    resources = [resource for _, resource in pairs]
    if not resources:
        return False
    caller = get_var("CALLERID(num)") or agi_env.get("agi_callerid", "")
    uniqueid = agi_env.get("agi_uniqueid", "")
    service = get_var("ZI_AI_SERVICE")
    department = get_var("ZI_AI_DEPARTMENT")
    survey_prompt = get_var("ZI_AI_SURVEY_PROMPT")
    rating_thanks_prompt = get_var("ZI_AI_RATING_THANKS_PROMPT")
    deadline = time.monotonic() + max(10, int(retry_seconds or 60))
    per_try = max(5, int(timeout or 10))


    while time.monotonic() < deadline:
        order = list(resources)
        if mode == "random":
            random.shuffle(order)
        for resource in order:
            if time.monotonic() >= deadline:
                break
            operator_number = next((number for number, item in pairs if item == resource), resource)
            set_var("ZI_AI_OPERATOR_NUMBER", operator_number)
            set_var("ZI_AI_CALL_ANSWERED", "0")
            debug_log(f"dial-start resource={resource} operator={operator_number} timeout={per_try}")
            agi_exec("Dial", f"{resource},{per_try},mU(zi-ai-mark-answered^s^1)g")
            answered_flag = get_var("ZI_AI_CALL_ANSWERED")
            answered_time_raw = get_var("ANSWEREDTIME")
            status_line = agi_cmd("GET VARIABLE DIALSTATUS")
            dialstatus = dialstatus_value(status_line)
            try:
                answered_time = int(str(answered_time_raw or '0').strip() or '0')
            except ValueError:
                answered_time = 0
            was_answered = answered_flag == "1" or answered_time > 0 or dialstatus in {"ANSWER", "ANSWERED"}
            debug_log(f"dial-end resource={resource} operator={operator_number} answered_flag={answered_flag} answered_time={answered_time} status={dialstatus or status_line} was_answered={was_answered}")
            if was_answered:
                if survey_prompt:
                    rating = get_data(survey_prompt, 8000, 1)
                    set_var("ZI_AI_RATING", rating)
                    if rating in {"1", "2", "3", "4", "5"}:
                        ok = save_rating(account, uniqueid, operator_number, caller, service, department, rating)
                        debug_log(f"rating-after-dial saved={ok} uniqueid={uniqueid} operator={operator_number} rating={rating}")
                        stream_file(rating_thanks_prompt)
                    else:
                        debug_log(f"rating-after-dial skipped uniqueid={uniqueid} operator={operator_number} rating={rating}")
                return True
    return False


def wait_for_audio(path, attempts=12, delay=0.25):

    for _ in range(attempts):
        try:
            if path and path.exists() and path.stat().st_size > 44:
                return True
        except Exception:
            pass
        time.sleep(delay)
    return False


def debug_log(message):

    try:
        log_path = DATA_DIR / "agi-debug.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(message) + "\n")
    except Exception:
        pass


def merge_audio(paths, uniqueid):

    ready = [path for path in paths if path and wait_for_audio(path, attempts=8, delay=0.2)]
    if not ready:
        return None
    if len(ready) == 1:
        return ready[0]
    target = Path(f"/var/spool/asterisk/tmp/zi-ai-{uniqueid or int(time.time())}-merged.wav")
    inputs = []
    for path in ready:
        inputs.extend(["-i", str(path)])
    filter_parts = "".join(f"[{idx}:a]" for idx in range(len(ready)))
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        *inputs,
        "-filter_complex", f"{filter_parts}concat=n={len(ready)}:v=0:a=1[out]",
        "-map", "[out]", "-ar", "8000", "-ac", "1", str(target),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=8)
        return target
    except Exception as exc:
        debug_log(f"merge-audio failed: {exc}")
        return ready[-1]


def main():

    agi_env = agi_read_env()
    account = sys.argv[1] if len(sys.argv) > 1 else ""
    if len(sys.argv) > 2 and sys.argv[2] == "rating":
        ok = save_rating(
            account,
            sys.argv[3] if len(sys.argv) > 3 else "",
            sys.argv[4] if len(sys.argv) > 4 else "",
            sys.argv[5] if len(sys.argv) > 5 else "",
            sys.argv[6] if len(sys.argv) > 6 else "",
            sys.argv[7] if len(sys.argv) > 7 else "",
            sys.argv[8] if len(sys.argv) > 8 else "0",
        )
        debug_log(f"rating saved={ok} account={account} uniqueid={sys.argv[3] if len(sys.argv) > 3 else ''}")
        return 0 if ok else 1
    if len(sys.argv) > 2 and sys.argv[2] == "dial":
        operators = sys.argv[3].split("|") if len(sys.argv) > 3 else []
        mode = sys.argv[4] if len(sys.argv) > 4 else "sequential"
        timeout = int(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[5].isdigit() else 10
        retry_seconds = int(sys.argv[6]) if len(sys.argv) > 6 and sys.argv[6].isdigit() else 60
        answered = dial_one_by_one(account, operators, mode, timeout, retry_seconds, agi_env)
        set_var("ZI_AI_DIAL_RESULT", "answered" if answered else "unanswered")
        if not answered:
            set_var("ZI_AI_STATUS", "fallback")
            set_var("ZI_AI_REASON", "operators-unanswered")
        return 0


    audio_paths = [Path(arg) for arg in sys.argv[2:] if arg and arg != "-"]
    audio_path = audio_paths[0] if audio_paths else None
    caller_candidates = [
        agi_env.get("agi_callerid", ""),
        agi_env.get("agi_calleridname", ""),
        get_var("CALLERID(num)"),
        get_var("CALLERID(ani)"),
        get_var("FROM_DID"),
    ]
    caller = next((item for item in caller_candidates if item and item.lower() not in {"unknown", "anonymous", "نامشخص"}), "")
    uniqueid = agi_env.get("agi_uniqueid", "")


    audio_path = merge_audio(audio_paths, uniqueid) if audio_paths else audio_path
    debug_log(f"process uniqueid={uniqueid} caller={caller} audio={audio_path} inputs={[str(path) for path in audio_paths]}")


    if not audio_path or not wait_for_audio(audio_path):
        set_var("ZI_AI_STATUS", "no_input")
        set_var("ZI_AI_REASON", "missing-audio")
        record_call_fallback(account, caller, uniqueid, "missing-audio")
        debug_log(f"missing-audio uniqueid={uniqueid} inputs={[str(path) for path in audio_paths]}")
        return 0


    try:
        with open(audio_path, "rb") as fh:


            response = requests.post(
                API_URL,
                data={"caller": caller, "account_number": account, "uniqueid": uniqueid},
                headers={"X-ZiVoip-Token": API_TOKEN} if API_TOKEN else {},
                files={"audio": ("call.wav", fh, "audio/wav")},
                timeout=55,
            )
        payload = response.json()
        debug_log(f"api-result uniqueid={uniqueid} text={payload.get('text','')} service={payload.get('service')} dept={payload.get('department')} route={payload.get('should_route')}")
    except Exception as exc:
        set_var("ZI_AI_STATUS", "fallback")
        set_var("ZI_AI_REASON", f"api-error:{exc}")
        record_call_fallback(account, caller, uniqueid, f"api-error:{exc}")
        debug_log(f"api-error uniqueid={uniqueid} error={exc}")
        return 0
    finally:
        for path in set([audio_path, *audio_paths]):
            try:
                path.unlink()
            except Exception:
                pass


    transcript = payload.get("text", "")
    set_var("ZI_AI_TRANSCRIPT", transcript)
    set_var("ZI_AI_SERVICE", payload.get("service_label", payload.get("service", "")))
    set_var("ZI_AI_DEPARTMENT", payload.get("department_label", payload.get("department", "")))
    set_var("ZI_AI_CONFIDENCE", payload.get("confidence", 0))
    operators = payload.get("operators", [])
    set_var("ZI_AI_DESTINATION", payload.get("destination", ""))
    clean_operators = [str(item).strip() for item in operators if str(item).strip()]
    set_var("ZI_AI_OPERATORS", "|".join(clean_operators))
    set_var("ZI_AI_OPERATOR_NUMBER", clean_operators[0] if clean_operators else "")
    set_var("ZI_AI_DIAL_RESOURCE", dial_resource(account, clean_operators))
    set_var("ZI_AI_RING_MODE", payload.get("ring_mode", "sequential"))
    set_var("ZI_AI_OPERATOR_TIMEOUT", payload.get("timeout", 10))
    set_var("ZI_AI_RETRY_SECONDS", payload.get("retry_seconds", 60))
    set_var("ZI_AI_CONFIRM_PROMPT", payload.get("confirm_prompt", ""))
    set_var("ZI_AI_REGISTER_REQUEST", "1" if payload.get("register_request") else "0")
    set_var("ZI_AI_REQUEST_REGISTERED_PROMPT", payload.get("request_registered_prompt", ""))
    set_var("ZI_AI_SUMMARY", payload.get("summary", ""))


    if payload.get("should_route") and (operators or payload.get("register_request")):
        set_var("ZI_AI_STATUS", "confirm")
    else:
        set_var("ZI_AI_STATUS", "fallback")
        set_var("ZI_AI_REASON", "low-confidence-or-no-destination")
    return 0


if __name__ == "__main__":

    raise SystemExit(main())

