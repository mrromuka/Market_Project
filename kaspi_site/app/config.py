import os
from pathlib import Path


def _load_env_file():
    path = Path(__file__).resolve().parent.parent / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "kaspi_super_secret_key")

    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT = os.getenv("DB_PORT", "5432")
    DB_NAME = os.getenv("DB_NAME", "kaspi_market")
    DB_USER = os.getenv("DB_USER", "postgres")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "1234")

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024

    AI_API_KEY = os.getenv("AI_API_KEY") or None
    AI_PROVIDER = os.getenv("AI_PROVIDER") or None
    AI_API_BASE = os.getenv("AI_API_BASE") or None
    AI_API_MODEL = os.getenv("AI_API_MODEL") or None
    AI_API_TIMEOUT = float(os.getenv("AI_API_TIMEOUT", "40"))

    # --- Локальная модель через llama.cpp (запасной вариант, если облако недоступно) ---
    AI_LOCAL_ENABLED = os.getenv("AI_LOCAL_ENABLED", "0") == "1"
    AI_LOCAL_BASE = os.getenv("AI_LOCAL_BASE") or "http://127.0.0.1:8080/v1"
    AI_LOCAL_MODEL = os.getenv("AI_LOCAL_MODEL") or "Qwen_Qwen3.5-9B-Q5_K_M.gguf"
    AI_LOCAL_TIMEOUT = float(os.getenv("AI_LOCAL_TIMEOUT", "180"))

    # --- Голос (озвучка ответов). Значения берутся из .env ---
    VOICE_API_KEY = os.getenv("VOICE_API_KEY") or None      # ключ TTS-сервиса
    VOICE_ID = os.getenv("VOICE_ID") or None                # id выбранного голоса
    VOICE_API_URL = os.getenv("VOICE_API_URL") or "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    VOICE_MODEL = os.getenv("VOICE_MODEL") or "eleven_multilingual_v2"
    VOICE_API_TIMEOUT = float(os.getenv("VOICE_API_TIMEOUT", "30"))
    VOICE_MAX_CHARS = int(os.getenv("VOICE_MAX_CHARS", "600"))

    # --- Распознавание речи на сервере (запасной путь, Groq Whisper) ---
    # Если STT_API_KEY не задан, берётся AI_API_KEY при AI_PROVIDER=groq.
    STT_API_KEY = os.getenv("STT_API_KEY") or (AI_API_KEY if (AI_PROVIDER or "").strip().lower() == "groq" else None)
    STT_API_URL = os.getenv("STT_API_URL") or "https://api.groq.com/openai/v1/audio/transcriptions"
    STT_MODEL = os.getenv("STT_MODEL") or "whisper-large-v3"
    STT_API_TIMEOUT = float(os.getenv("STT_API_TIMEOUT", "30"))

    # --- Локальное распознавание речи (faster-whisper) — запасной вариант без интернета ---
    # pip install faster-whisper ; модель скачивается один раз (нужен интернет при первом запуске).
    STT_LOCAL_ENABLED = os.getenv("STT_LOCAL_ENABLED", "0") == "1"
    STT_LOCAL_MODEL = os.getenv("STT_LOCAL_MODEL") or "small"   # tiny / base / small / medium
    STT_LOCAL_DEVICE = os.getenv("STT_LOCAL_DEVICE") or "auto"  # auto / cpu / cuda
    STT_LOCAL_COMPUTE = os.getenv("STT_LOCAL_COMPUTE") or "int8"

    # --- Локальная озвучка (Piper) — запасной вариант без интернета ---
    # pip install piper-tts ; голос — файл .onnx (рядом должен лежать .onnx.json)
    TTS_LOCAL_ENABLED = os.getenv("TTS_LOCAL_ENABLED", "0") == "1"
    TTS_LOCAL_VOICE_RU = os.getenv("TTS_LOCAL_VOICE_RU") or None
    TTS_LOCAL_VOICE_EN = os.getenv("TTS_LOCAL_VOICE_EN") or None
    TTS_LOCAL_VOICE_KK = os.getenv("TTS_LOCAL_VOICE_KK") or None
    TTS_LOCAL_TIMEOUT = float(os.getenv("TTS_LOCAL_TIMEOUT", "60"))
