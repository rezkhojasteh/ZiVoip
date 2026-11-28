import json
import math
import re
from pathlib import Path


WORD_RE = re.compile(r"[\w\u0600-\u06ff]+", re.UNICODE)

# Optional default departments per service id, used when a service has none set.
DEFAULT_SERVICE_DEPARTMENTS = {}


def normalize(text):
    text = (text or "").lower()
    replacements = {
        "ي": "ی",
        "ك": "ک",
        "‌": " ",
        "\u200c": " ",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def load_config(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def parse_weighted_keyword(value):
    raw = str(value or "").strip()
    if "^" in raw:
        phrase, _, weight_text = raw.rpartition("^")
        try:
            weight = float(weight_text.strip())
        except ValueError:
            return raw, 1.0
        return phrase.strip(), max(0.2, min(weight, 5.0))
    if "|" in raw:
        phrase, _, weight_text = raw.rpartition("|")
        try:
            weight = float(weight_text.strip())
        except ValueError:
            return raw, 1.0
        return phrase.strip(), max(0.2, min(weight, 5.0))
    return raw, 1.0


def _phrase_score(text, phrase):
    phrase = normalize(phrase)
    if not phrase:
        return 0.0
    if phrase in text:
        return 2.0 + min(len(phrase) / 20.0, 1.5)
    tokens = set(WORD_RE.findall(text))
    phrase_tokens = WORD_RE.findall(phrase)
    if not phrase_tokens:
        return 0.0
    hits = sum(1 for token in phrase_tokens if token in tokens)
    if hits == 0:
        return 0.0
    return hits / math.sqrt(len(phrase_tokens))


def classify_text(text, config):
    config = ensure_config_shape(config)
    text = normalize(text)
    service_scores = {}
    for service in config["services"]:
        score = 0.0
        for keyword in service.get("keywords", []):
            phrase, weight = parse_weighted_keyword(keyword)
            score += _phrase_score(text, phrase) * weight
        service_scores[service["id"]] = score

    best_service = max(service_scores, key=service_scores.get)
    service_meta = next((item for item in config["services"] if item["id"] == best_service), None)
    allowed_departments = service_meta.get("departments", []) if service_meta else []
    if not allowed_departments:
        allowed_departments = list(config["departments"])

    dept_scores = {}
    for department in allowed_departments:
        keywords = config["departments"].get(department, [])
        score = 0.0
        for keyword in keywords:
            phrase, weight = parse_weighted_keyword(keyword)
            score += _phrase_score(text, phrase) * weight
        dept_scores[department] = score

    best_department = max(dept_scores, key=dept_scores.get) if dept_scores else "support"
    raw = service_scores[best_service] + dept_scores[best_department]
    confidence = round(min(raw / 8.0, 0.98), 3)

    if not text:
        confidence = 0.0
    service_detected = service_scores[best_service] > 0
    department_ambiguous = dept_scores[best_department] <= 0
    if department_ambiguous and service_detected:
        best_department = "support" if "support" in allowed_departments else (allowed_departments[0] if allowed_departments else "support")
        confidence = max(confidence, 0.55 if len(allowed_departments) == 1 else 0.48)
    if service_scores[best_service] <= 0 and dept_scores[best_department] <= 0:
        best_service = "unknown"
        service_meta = None
        best_department = "support"
        confidence = 0.0

    route = resolve_route(config, best_service, best_department)
    should_route = confidence >= float(config.get("min_confidence", 0.42)) and (bool(route.get("operators")) or bool(route.get("register_request")))

    return {
        "text": text,
        "service": best_service,
        "service_label": service_meta["name_fa"] if service_meta else "نامشخص",
        "department": best_department,
        "department_label": route.get("label_fa", best_department),
        "destination": route.get("destination", ""),
        "operators": route.get("operators", []),
        "ring_mode": route.get("ring_mode", "sequential"),
        "timeout": route.get("timeout", config.get("route_defaults", {}).get("timeout", 10)),
        "retry_seconds": route.get("retry_seconds", config.get("route_defaults", {}).get("retry_seconds", 60)),
        "confirm_prompt": route.get("confirm_prompt", ""),
        "register_request": bool(route.get("register_request", False)),
        "send_request_sms": bool(route.get("send_request_sms", False)),
        "request_registered_prompt": route.get("request_registered_prompt") or config.get("audio_prompts", {}).get("request_registered", ""),
        "confidence": confidence,
        "should_route": should_route,
        "summary": build_summary(text, service_meta, route, confidence),
        "scores": {
            "services": service_scores,
            "departments": dept_scores,
        },
    }


def build_summary(text, service_meta, route, confidence):
    service = service_meta["name_fa"] if service_meta else "سرویس نامشخص"
    department = route.get("label_fa", "پشتیبانی عمومی")
    if text:
        return f"درخواست درباره {service} و احتمالا واحد {department} است. اطمینان: {confidence:.2f}. متن: {text}"
    return "متن قابل اتکا دریافت نشد؛ تماس باید به IVR فعلی برگردد."


def ensure_config_shape(config):
    config.setdefault("route_defaults", {"ring_mode": "simultaneous", "timeout": 25})
    config.setdefault("capture_settings", {})
    capture = config["capture_settings"]
    capture["speech_end_silence_seconds"] = max(1, min(int(capture.get("speech_end_silence_seconds") or 4), 20))
    capture["max_record_seconds"] = max(4, min(int(capture.get("max_record_seconds") or 25), 120))
    capture["barge_silence_ms"] = max(80, min(int(capture.get("barge_silence_ms") or 150), 2000))
    capture["barge_min_talk_ms"] = max(30, min(int(capture.get("barge_min_talk_ms") or 40), 1000))
    capture["barge_max_talk_ms"] = max(1000, min(int(capture.get("barge_max_talk_ms") or 12000), 30000))
    capture["barge_analysis_ms"] = max(3000, min(int(capture.get("barge_analysis_ms") or 30000), 60000))
    capture["dtmf_stop_enabled"] = bool(capture.get("dtmf_stop_enabled", True))
    capture["smart_no_speech_timeout"] = max(5, min(int(capture.get("smart_no_speech_timeout") or 60), 180))
    capture["ivr_no_input_timeout"] = max(5, min(int(capture.get("ivr_no_input_timeout") or 60), 300))
    config.setdefault("accounts", [])
    config["accounts"] = [account for account in config["accounts"] if str(account.get("number", "")).strip()]
    for account in config["accounts"]:
        account.setdefault("permissions", ["test", "requests", "reports", "ratings"])
        account.setdefault("label", account["number"])
        account.setdefault("local_address", f"Local/s@zi-ai-router-{account['number']}")
        account.pop("username", None)
        account.pop("password_hash", None)
        account.pop("api_address", None)
    config["route_defaults"]["ring_mode"] = "sequential" if config["route_defaults"].get("ring_mode") == "simultaneous" else config["route_defaults"].get("ring_mode", "sequential")
    config["route_defaults"]["timeout"] = int(config["route_defaults"].get("timeout") or 10)
    config["route_defaults"].setdefault("retry_seconds", 60)
    config.setdefault("audio_prompts", {"welcome": "", "request_registered": "", "fallback": ""})
    audio_prompts = config.get("audio_prompts", {})
    config["audio_prompts"] = {
        "welcome": audio_prompts.get("welcome", ""),
        "request_registered": audio_prompts.get("request_registered", ""),
        "fallback": audio_prompts.get("fallback", ""),
        "operator_unavailable": audio_prompts.get("operator_unavailable", ""),
        "survey": audio_prompts.get("survey", ""),
        "rating_thanks": audio_prompts.get("rating_thanks", ""),
    }
    if not any(service.get("id") == "operator" for service in config.get("services", [])):
        config.setdefault("services", []).append({
            "id": "operator",
            "name_fa": "اپراتور",
            "name_en": "Operator",
            "keywords": ["ارتباط با اپراتور^5", "اپراتور^4", "وصل به اپراتور^5", "مسئول^3", "پشتیبان انسانی^4"],
            "departments": ["support"],
        })
    matrix = config.setdefault("route_matrix", {})
    for service in config.get("services", []):
        service["departments"] = normalize_service_departments(service, config)
        service_routes = matrix.setdefault(service["id"], {})
        for department, route in config.get("routes", {}).items():
            service_routes.setdefault(
                department,
                {
                    "operators": [route.get("destination")] if route.get("destination") else [],
                    "ring_mode": config["route_defaults"].get("ring_mode", "sequential"),
                    "timeout": config["route_defaults"].get("timeout", 10),
                    "retry_seconds": config["route_defaults"].get("retry_seconds", 60),
                },
            )
            if service_routes[department].get("ring_mode") == "simultaneous":
                service_routes[department]["ring_mode"] = "sequential"
            service_routes[department].setdefault("retry_seconds", config["route_defaults"].get("retry_seconds", 60))
            service_routes[department].setdefault("register_request", False)
            service_routes[department].setdefault("send_request_sms", False)
            service_routes[department].setdefault("confirm_prompt", "")
            service_routes[department].setdefault("request_registered_prompt", "")
    config.setdefault("sms", {})
    sms = config["sms"]
    sms.setdefault("enabled", False)
    sms.setdefault("api_key", "")
    sms.setdefault("sender_number", "")
    sms.setdefault("admin_mobile", "")
    sms.setdefault("pattern_code", "")
    sms.setdefault("base_url", "https://edge.ippanel.com/v1")
    return config


def normalize_service_departments(service, config):
    known = list(config.get("routes", {}).keys())
    current = service.get("departments")
    if not current:
        current = DEFAULT_SERVICE_DEPARTMENTS.get(service.get("id", ""), known)
    normalized = []
    for department in current:
        if department in known and department not in normalized:
            normalized.append(department)
    if not normalized and known:
        normalized.append(known[0])
    return normalized


def resolve_route(config, service_id, department):
    config = ensure_config_shape(config)
    default = config.get("route_defaults", {})
    cell = (config.get("route_matrix", {}).get(service_id, {}) or {}).get(department, {}) if service_id != "unknown" else {}
    fallback = config.get("routes", {}).get(department, {})
    operators = [str(item).strip() for item in cell.get("operators", []) if str(item).strip()]
    if not operators and fallback.get("destination"):
        operators = [fallback["destination"]]
    return {
        "label_fa": fallback.get("label_fa", department),
        "operators": operators,
        "destination": ",".join(operators),
        "ring_mode": cell.get("ring_mode") or default.get("ring_mode", "sequential"),
        "timeout": int(cell.get("timeout") or default.get("timeout", 10)),
        "retry_seconds": int(cell.get("retry_seconds") or default.get("retry_seconds", 60)),
        "confirm_prompt": cell.get("confirm_prompt", ""),
        "request_registered_prompt": cell.get("request_registered_prompt", ""),
        "register_request": bool(cell.get("register_request", False)),
        "send_request_sms": bool(cell.get("send_request_sms", False)),
    }


def save_config(path, config):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(config, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    tmp.replace(path)
