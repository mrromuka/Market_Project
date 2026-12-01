import threading
import time
from collections import defaultdict, deque

from flask import Blueprint, Response, current_app, jsonify, request

from ai import intents as nlu
from ai import voice
from ..auth import csrf_token

bp = Blueprint("voice", __name__, url_prefix="/api/voice")

RATE_LIMIT = 30
RATE_WINDOW = 60
_hits = defaultdict(deque)
_lock = threading.Lock()


def _limited():
    key = csrf_token()
    now = time.monotonic()
    with _lock:
        q = _hits[key]
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return True
        q.append(now)
    return False


def _error(status, message):
    return jsonify(ok=False, error=message), status


@bp.route("/status")
def status():
    cfg = current_app.config
    return jsonify(ok=True, tts=voice.enabled(cfg), stt=voice.stt_enabled(cfg))


_AUDIO_NAMES = {"audio/webm": "voice.webm", "audio/ogg": "voice.ogg", "audio/mp4": "voice.mp4", "audio/mpeg": "voice.mp3", "audio/wav": "voice.wav"}


@bp.route("/transcribe", methods=["POST"])
def transcribe():
    cfg = current_app.config
    if not voice.stt_enabled(cfg):
        return _error(503, "Распознавание речи на сервере не настроено.")
    file = request.files.get("audio")
    audio = file.read() if file else b""
    if len(audio) < 500:
        return _error(400, "Пустая запись.")
    lang = request.form.get("lang")
    lang = lang if lang in ("ru", "en", "kk") else "ru"
    mimetype = (file.mimetype or "audio/webm").split(";")[0].strip().lower()
    filename = _AUDIO_NAMES.get(mimetype, "voice.webm")
    if mimetype not in _AUDIO_NAMES:
        mimetype = "audio/webm"
    if _limited():
        return _error(429, "Слишком много запросов.")
    try:
        text = voice.transcribe(audio, filename, mimetype, lang, cfg)
    except voice.VoiceError:
        current_app.logger.warning("Распознавание речи недоступно", exc_info=True)
        return _error(502, "Не удалось распознать речь.")
    return jsonify(ok=True, text=text[:500])


@bp.route("/speak", methods=["POST"])
def speak():
    cfg = current_app.config
    if not voice.enabled(cfg):
        # JS получит 503 и переключится на голос браузера
        return _error(503, "Голосовой сервис не настроен.")

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("text"), str):
        return _error(400, "Пустой текст.")
    text = " ".join(payload["text"].split())[: cfg["VOICE_MAX_CHARS"]]
    if not text:
        return _error(400, "Пустой текст.")
    lang = payload.get("lang") if payload.get("lang") in ("ru", "en", "kk") else "ru"
    # Язык озвучки берём по самому тексту ответа (казахские буквы/слова -> kk), а не по вопросу.
    detected = nlu.detect_language(text)
    if detected == "kk" or (detected == "en" and lang != "kk"):
        lang = detected

    if _limited():
        return _error(429, "Слишком много запросов озвучки.")

    try:
        audio, mimetype = voice.synthesize(text, lang, cfg)
    except voice.VoiceError:
        current_app.logger.warning("Озвучка недоступна", exc_info=True)
        return _error(502, "Не удалось озвучить ответ.")
    return Response(audio, mimetype=mimetype, headers={"Cache-Control": "no-store"})
