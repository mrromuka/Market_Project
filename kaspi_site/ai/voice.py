
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import urllib.error
import urllib.request


log = logging.getLogger(__name__)


class VoiceError(Exception):
    pass


def tts_cloud_enabled(cfg):
    return bool(cfg.get("VOICE_API_KEY") and cfg.get("VOICE_ID"))


def tts_local_enabled(cfg):
    return bool(cfg.get("TTS_LOCAL_ENABLED"))


def enabled(cfg):
    return tts_cloud_enabled(cfg) or tts_local_enabled(cfg)


_cloud_tts_blocked_until = 0.0


def synthesize(text, lang, cfg):
    """Сначала ElevenLabs, при сбое/без интернета — локальный Piper."""
    global _cloud_tts_blocked_until
    # ElevenLabs (multilingual_v2) не поддерживает казахский — если есть локальный голос, берём его сразу.
    if lang == "kk" and tts_local_enabled(cfg) and cfg.get("TTS_LOCAL_VOICE_KK"):
        try:
            return synthesize_local(text, lang, cfg)
        except VoiceError:
            log.warning("TTS: казахский голос Piper не сработал", exc_info=True)
    if tts_cloud_enabled(cfg) and time.time() >= _cloud_tts_blocked_until:
        try:
            return _synthesize_cloud(text, lang, cfg)
        except VoiceError:
            if not tts_local_enabled(cfg):
                raise
            _cloud_tts_blocked_until = time.time() + 120
            log.warning("TTS: облако недоступно — используем локальный Piper")
    if tts_local_enabled(cfg):
        return synthesize_local(text, lang, cfg)
    raise VoiceError("TTS недоступен")


_piper_lock = threading.Lock()


def synthesize_local(text, lang, cfg):
    """Локальная озвучка через Piper (pip install piper-tts + файл голоса .onnx)."""
    model = cfg.get("TTS_LOCAL_VOICE_" + lang.upper())
    if not model or not os.path.exists(model):
        raise VoiceError(f"Локальный голос для языка «{lang}» не настроен")
    fd, out_path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        with _piper_lock:
            proc = subprocess.run(
                [sys.executable, "-m", "piper", "-m", model, "-f", out_path],
                input=text.encode("utf-8"), capture_output=True,
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
                timeout=float(cfg.get("TTS_LOCAL_TIMEOUT") or 60),
            )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", "replace")[-500:]
            raise VoiceError(f"Piper завершился с ошибкой: {err}")
        with open(out_path, "rb") as fh:
            audio = fh.read()
    except (OSError, subprocess.SubprocessError) as exc:
        raise VoiceError(f"Piper недоступен: {exc}") from exc
    finally:
        try:
            os.remove(out_path)
        except OSError:
            pass
    if len(audio) < 100:
        raise VoiceError("Piper вернул пустой звук")
    return audio, "audio/wav"


def _synthesize_cloud(text, lang, cfg):
   

    api_key = cfg["VOICE_API_KEY"]                    
    voice_id = cfg["VOICE_ID"]                          
    url = cfg["VOICE_API_URL"].format(voice_id=voice_id)
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    body = {
        "text": text,
        "model_id": cfg["VOICE_MODEL"],
                           
    }
    mimetype = "audio/mpeg"
   

    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=cfg["VOICE_API_TIMEOUT"]) as resp:
            audio = resp.read()
    except urllib.error.HTTPError as exc:
        raise VoiceError(f"TTS вернул {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise VoiceError("TTS недоступен") from exc
    if not audio:
        raise VoiceError("TTS вернул пустой ответ")
    return audio, mimetype




def stt_cloud_enabled(cfg):
    return bool(cfg.get("STT_API_KEY"))


def stt_local_enabled(cfg):
    return bool(cfg.get("STT_LOCAL_ENABLED"))


def stt_enabled(cfg):
    return stt_cloud_enabled(cfg) or stt_local_enabled(cfg)


# --- Локальное распознавание речи (faster-whisper), работает без интернета ---
_whisper = None
_whisper_lock = threading.Lock()
_whisper_error = None
_whisper_retry_at = 0.0
_cloud_stt_blocked_until = 0.0


def _load_whisper(cfg):
    global _whisper, _whisper_error, _whisper_retry_at
    with _whisper_lock:
        if _whisper is not None:
            return _whisper
        if _whisper_error is not None and time.time() < _whisper_retry_at:
            raise VoiceError(f"Локальный STT не загрузился: {_whisper_error}")
        try:
            from faster_whisper import WhisperModel

            started = time.time()
            _whisper = WhisperModel(
                cfg.get("STT_LOCAL_MODEL") or "small",
                device=cfg.get("STT_LOCAL_DEVICE") or "auto",
                compute_type=cfg.get("STT_LOCAL_COMPUTE") or "int8",
            )
            log.info("STT: локальная модель загружена за %.0f с", time.time() - started)
        except Exception as exc:
            _whisper_error = exc
            _whisper_retry_at = time.time() + 20  # через 20 с пробуем снова (например, когда появится интернет)
            log.error("STT: не удалось загрузить модель Whisper «%s»: %s: %s. "
                      "Для первой загрузки нужен интернет.", cfg.get("STT_LOCAL_MODEL") or "small",
                      type(exc).__name__, exc)
            raise VoiceError("Локальный STT недоступен") from exc
        return _whisper


def preload_local_stt(cfg):
    """Загрузить модель заранее в фоне, чтобы первый запрос не ждал."""
    if stt_local_enabled(cfg):
        threading.Thread(target=lambda: _safe(_load_whisper, cfg), daemon=True, name="stt-loader").start()


def _safe(fn, *args):
    try:
        fn(*args)
    except VoiceError:
        pass


def transcribe_local(audio, lang, cfg):
    model = _load_whisper(cfg)
    try:
        with _whisper_lock:
            segments, _info = model.transcribe(
                io.BytesIO(audio), language=lang, beam_size=1, vad_filter=True,
                condition_on_previous_text=False,
            )
            text = " ".join(seg.text.strip() for seg in segments)
    except Exception as exc:
        log.exception("STT: ошибка локального распознавания")
        raise VoiceError("Локальный STT: ошибка распознавания") from exc
    return text.strip()


def transcribe(audio, filename, mimetype, lang, cfg):
    """Сначала облако (Groq Whisper), при сбое/отсутствии интернета — локальный Whisper."""
    global _cloud_stt_blocked_until
    if stt_cloud_enabled(cfg) and time.time() >= _cloud_stt_blocked_until:
        try:
            return _transcribe_cloud(audio, filename, mimetype, lang, cfg)
        except VoiceError:
            if not stt_local_enabled(cfg):
                raise
            _cloud_stt_blocked_until = time.time() + 120  # 2 минуты не ждём облако
            log.warning("STT: облако недоступно — используем локальный Whisper")
    if stt_local_enabled(cfg):
        return transcribe_local(audio, lang, cfg)
    raise VoiceError("STT недоступен")


def _transcribe_cloud(audio, filename, mimetype, lang, cfg):
   
    boundary = "----kaspi" + uuid.uuid4().hex
    chunks = []

    def field(name, value):
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )

    field("model", cfg["STT_MODEL"])
    field("language", lang)
    field("response_format", "json")
    field("temperature", "0")
    chunks.append(
        (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
         f"Content-Type: {mimetype}\r\n\r\n").encode("utf-8")
    )
    chunks.append(audio)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))

    req = urllib.request.Request(
        cfg["STT_API_URL"],
        data=b"".join(chunks),
        headers={
            "Authorization": "Bearer " + cfg["STT_API_KEY"],
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
            "User-Agent": "kaspi-site/1.0",   
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=cfg["STT_API_TIMEOUT"]) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise VoiceError(f"STT вернул {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise VoiceError("STT недоступен") from exc
    return (data.get("text") or "").strip()
