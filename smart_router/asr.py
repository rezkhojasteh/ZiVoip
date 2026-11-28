import os
import json
import subprocess
import tempfile
import wave
from pathlib import Path

_VOSK_MODELS = {}


def _vosk_model_path(language):
    if language == "en":
        return os.environ.get("VOSK_MODEL_EN", "/opt/zivoip/models/vosk-model-small-en-us-0.15")
    return os.environ.get("VOSK_MODEL_FA", "/opt/zivoip/models/vosk-model-small-fa-0.42")


def _transcribe_vosk(audio_path, language):
    try:
        from vosk import KaldiRecognizer, Model
    except Exception as exc:
        return {"text": "", "engine": "vosk", "ok": False, "error": f"vosk is not installed: {exc}"}

    model_path = Path(_vosk_model_path(language))
    if not model_path.exists():
        return {"text": "", "engine": "vosk", "ok": False, "error": f"vosk model not found: {model_path}"}

    source = Path(audio_path)
    with tempfile.TemporaryDirectory(prefix="zi-ai-vosk-") as tmpdir:
        wav16 = Path(tmpdir) / "input.wav"
        convert = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(source),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-acodec",
                "pcm_s16le",
                str(wav16),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        if convert.returncode != 0:
            return {"text": "", "engine": "ffmpeg", "ok": False, "error": convert.stderr.strip()}

        cache_key = str(model_path)
        if cache_key not in _VOSK_MODELS:
            _VOSK_MODELS[cache_key] = Model(cache_key)
        with wave.open(str(wav16), "rb") as wf:
            rec = KaldiRecognizer(_VOSK_MODELS[cache_key], wf.getframerate())
            parts = []
            while True:
                data = wf.readframes(4000)
                if not data:
                    break
                if rec.AcceptWaveform(data):
                    parts.append(json.loads(rec.Result()).get("text", ""))
            parts.append(json.loads(rec.FinalResult()).get("text", ""))
        text = " ".join(part for part in parts if part).strip()
        return {"text": text, "engine": f"vosk-{language}", "ok": bool(text), "error": ""}


def transcribe_audio(audio_path, language="fa"):
    engine = os.environ.get("ASR_ENGINE", "vosk").strip().lower()
    if engine == "vosk":
        return _transcribe_vosk(audio_path, "en" if language == "en" else "fa")

    whisper_bin = os.environ.get("WHISPER_BIN", "").strip()
    whisper_model = os.environ.get("WHISPER_MODEL", "").strip()
    if not whisper_bin or not whisper_model:
        return {
            "text": "",
            "engine": "none",
            "ok": False,
            "error": "ASR is not configured. Set WHISPER_BIN and WHISPER_MODEL.",
        }

    source = Path(audio_path)
    if not source.exists():
        return {"text": "", "engine": "whisper.cpp", "ok": False, "error": "audio file not found"}

    with tempfile.TemporaryDirectory(prefix="zi-ai-asr-") as tmpdir:
        wav16 = Path(tmpdir) / "input.wav"
        out_prefix = Path(tmpdir) / "out"
        ffmpeg_cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-ar",
            "16000",
            "-ac",
            "1",
            str(wav16),
        ]
        convert = subprocess.run(ffmpeg_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=20)
        if convert.returncode != 0:
            return {"text": "", "engine": "ffmpeg", "ok": False, "error": convert.stderr.strip()}

        cmd = [
            whisper_bin,
            "-m",
            whisper_model,
            "-f",
            str(wav16),
            "-l",
            "auto",
            "-otxt",
            "-of",
            str(out_prefix),
            "-nt",
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=45)
        text_file = Path(str(out_prefix) + ".txt")
        text = text_file.read_text(encoding="utf-8", errors="ignore").strip() if text_file.exists() else ""
        if proc.returncode != 0:
            return {"text": text, "engine": "whisper.cpp", "ok": False, "error": proc.stderr.strip()[-500:]}
        return {"text": text, "engine": "whisper.cpp", "ok": bool(text), "error": ""}
