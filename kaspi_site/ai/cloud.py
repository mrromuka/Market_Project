

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)


PROVIDERS = {
    "gemini": ("gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini-flash-latest"),
    "groq": ("openai", "https://api.groq.com/openai/v1", "openai/gpt-oss-20b"),
    "openai": ("openai", "https://api.openai.com/v1", "gpt-4o-mini"),
    "deepseek": ("openai", "https://api.deepseek.com", "deepseek-flash"),
    "openrouter": ("openai", "https://openrouter.ai/api/v1", "openrouter/auto"),
    "xai": ("openai", "https://api.x.ai/v1", None),
    "ollama": ("openai", "http://localhost:11434/v1", "qwen2.5:7b"),
    # llama.cpp: llama-server -m Qwen_Qwen3.5-9B-Q5_K_M.gguf --jinja --port 8080
    "llamacpp": ("openai", "http://127.0.0.1:8080/v1", "local"),
    "custom": ("openai", None, None),
}
NO_KEY_PROVIDERS = {"ollama", "llamacpp"}
LOCAL_PROVIDERS = {"ollama", "llamacpp"}
_THINK_RE = re.compile(r"<think>.*?</think>", re.S)
RETRYABLE_HTTP_CODES = {408, 409, 429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 300
USER_AGENT = "KaspiAI-Assistant/1.0"


class CloudError(Exception):
    def __init__(self, message: str, code: Optional[int] = None):
        super().__init__(message)
        self.code = code


def _safe_json(value: Any, fallback: Any = None) -> Any:
    if not isinstance(value, str):
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _clean_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    result = []
    for message in messages:
        if not isinstance(message, dict):
            raise CloudError("Каждое сообщение должно быть словарём")
        item = {k: v for k, v in message.items() if isinstance(k, str) and not k.startswith("_")}
        if item.get("role") == "developer":
            item["role"] = "system"
        result.append(item)
    return result


def _join_url(base: str, path: str) -> str:
    return base.rstrip("/") + "/" + path.lstrip("/")


def _error_detail(raw: str) -> str:
    parsed = _safe_json(raw, {})
    if isinstance(parsed, dict):
        err = parsed.get("error", parsed)
        if isinstance(err, dict):
            message = err.get("message") or err.get("detail") or err.get("code")
            if message:
                return str(message)[:1200]
        if isinstance(err, str):
            return err[:1200]
    return (raw or "провайдер не вернул описание ошибки")[:1200].replace("\n", " ")


class CloudLLM:
    def __init__(self):
        self.api_key = None
        self.provider = None
        self.kind = None
        self.base_url = None
        self.model = None
        self.timeout = DEFAULT_TIMEOUT
        self.last_seconds = None
        self.last_error = None
        self.config_error = None
        self.app_url = None
        self.app_name = "Kaspi AI Assistant"
        self._model_lock = threading.Lock()
        self._gemini_models = None

    @staticmethod
    def guess_provider(key: Optional[str]) -> Optional[str]:
        key = (key or "").strip()
        if key.startswith(("AQ.", "AIza")):
            return "gemini"
        if key.startswith("gsk_"):
            return "groq"
        if key.startswith("xai-"):
            return "xai"
        if key.startswith("sk-or-"):
            return "openrouter"

            return "openai"
        return None

    def configure(self, config: Dict[str, Any]) -> None:
        """Load settings. Repeated calls reset all old provider/model state."""
        config = config or {}
        self.api_key = (config.get("AI_API_KEY") or "").strip() or None
        provider = (config.get("AI_PROVIDER") or "").strip().lower()
        if not provider:
            provider = self.guess_provider(self.api_key) or ""

        self.provider = self.kind = self.base_url = self.model = None
        self.config_error = self.last_error = None
        self.last_seconds = None
        self._gemini_models = None
        self.app_url = (config.get("AI_APP_URL") or "").strip() or None
        self.app_name = (config.get("AI_APP_NAME") or "").strip() or "Kaspi AI Assistant"

        try:
            self.timeout = max(5.0, min(float(config.get("AI_API_TIMEOUT") or DEFAULT_TIMEOUT), MAX_TIMEOUT))
        except (TypeError, ValueError):
            self.timeout = DEFAULT_TIMEOUT
            self.config_error = "AI_API_TIMEOUT должен быть числом"

        if provider in ("", "none", "off", "disabled"):
            return
        if provider == "local":
            self.config_error = "AI_PROVIDER=local не реализован здесь. Используйте ollama или отдельный Transformers-модуль."
            return
        if provider not in PROVIDERS:
            self.config_error = f"Неизвестный AI_PROVIDER «{provider}». Доступно: {', '.join(PROVIDERS)}"
            log.warning("AI configuration: %s", self.config_error)
            return

        kind, default_base, default_model = PROVIDERS[provider]
        self.provider = provider
        self.kind = kind
        self.base_url = (config.get("AI_API_BASE") or "").strip().rstrip("/") or default_base
        self.model = (config.get("AI_API_MODEL") or "").strip() or default_model

        if not self.base_url:
            self.config_error = f"Для AI_PROVIDER={provider} укажите AI_API_BASE"
        elif kind == "openai" and not self.model:
            self.config_error = f"Для AI_PROVIDER={provider} укажите AI_API_MODEL"
        elif not self.api_key and provider not in NO_KEY_PROVIDERS:
            self.config_error = "Не указан AI_API_KEY"

        if self.config_error:
            log.warning("AI configuration: %s", self.config_error)

    @property
    def enabled(self) -> bool:
        return bool(self.provider and self.kind and self.base_url and not self.config_error)

    def status(self) -> Dict[str, Any]:
        
        return {
            "cloud": self.enabled,
            "provider": self.provider if self.enabled else None,
            "model": self.model if self.enabled else None,
            "cloud_seconds": self.last_seconds,
            "last_error": self.last_error,
            "config_error": self.config_error,
        }

    def _request(self, url: str, body=None, headers=None, method="POST") -> Dict[str, Any]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request_headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)

        for attempt in range(3):
            request = urllib.request.Request(url, data=data, method=method, headers=request_headers)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8", "replace")
                if not raw:
                    return {}
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise CloudError("API вернул неожиданный формат ответа")
                return parsed
            except urllib.error.HTTPError as exc:
                raw_error = exc.read().decode("utf-8", "replace")
                detail = _error_detail(raw_error)
                if exc.code in RETRYABLE_HTTP_CODES and attempt < 2:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = float(retry_after)
                    except (TypeError, ValueError):
                        delay = 1.5 * (2 ** attempt)
                    time.sleep(min(max(delay, 1.0), 8.0))
                    continue
                self.last_error = f"HTTP {exc.code}: {detail}"
                log.warning("AI API provider=%s HTTP=%s detail=%s", self.provider, exc.code, detail)
                raise CloudError(self.last_error, exc.code) from exc
            except urllib.error.URLError as exc:
                reason = getattr(exc, "reason", exc)
                self.last_error = f"Network error: {reason}"
                log.warning("AI API provider=%s network error: %s", self.provider, reason)
                raise CloudError(f"Ошибка сети: {reason}") from exc
            except (TimeoutError, OSError) as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("AI API provider=%s request error: %s", self.provider, exc)
                raise CloudError(str(exc)) from exc
            except ValueError as exc:
                self.last_error = "Некорректный JSON в ответе API"
                raise CloudError(self.last_error) from exc
        raise CloudError("Не удалось выполнить запрос после повторных попыток")

    def chat(self, messages, tools=None, tool_choice="auto", max_tokens=1500):
        if not self.enabled:
            reason = self.config_error or "облачный ИИ отключён"
            self.last_error = reason
            raise CloudError(reason)
        if not isinstance(messages, list) or not messages:
            raise CloudError("messages должен быть непустым списком")
        try:
            max_tokens = max(1, min(int(max_tokens), 32768))
        except (TypeError, ValueError):
            max_tokens = 1500

        started = time.time()
        try:
            if self.kind == "gemini":
                result = self._gemini_chat(messages, tools, tool_choice, max_tokens)
            else:
                result = self._openai_chat(messages, tools, tool_choice, max_tokens)
            self.last_seconds = round(time.time() - started, 2)
            self.last_error = None
            return result
        except CloudError:
            self.last_seconds = round(time.time() - started, 2)
            raise

    def _provider_headers(self) -> Dict[str, str]:
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.provider == "openrouter":
            if self.app_url:
                headers["HTTP-Referer"] = self.app_url
            headers["X-Title"] = self.app_name
        return headers

    def _openai_chat(self, messages, tools, tool_choice, max_tokens):
        body = {
            "model": self.model,
            "messages": _clean_messages(messages),
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice or "auto"
        if self.provider in LOCAL_PROVIDERS:
            # Qwen3.5 по умолчанию «думает» — на локальной машине это очень долго, отключаем.
            body["chat_template_kwargs"] = {"enable_thinking": False}

        data = self._request(
            _join_url(self.base_url, "chat/completions"),
            body=body,
            headers=self._provider_headers(),
        )
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            detail = json.dumps(data, ensure_ascii=False)[:500]
            raise CloudError(f"Некорректный ответ API: {detail}") from exc
        if not isinstance(message, dict):
            raise CloudError("API вернул сообщение в неожиданном формате")
        message.setdefault("role", "assistant")
        if self.provider in LOCAL_PROVIDERS and isinstance(message.get("content"), str):
            message["content"] = _THINK_RE.sub("", message["content"]).strip()
        return message

   

    def _gemini_headers(self):
        return {"x-goog-api-key": self.api_key}

    def _gemini_candidates(self) -> List[str]:
        if self._gemini_models is not None:
            return list(self._gemini_models)

        with self._model_lock:
            if self._gemini_models is not None:
                return list(self._gemini_models)
            ranked = []
            try:
                data = self._request(
                    _join_url(self.base_url, "models?pageSize=200"),
                    headers=self._gemini_headers(),
                    method="GET",
                )
                for item in data.get("models", []):
                    name = str(item.get("name", "")).split("/")[-1]
                    methods = item.get("supportedGenerationMethods", [])
                    if "generateContent" not in methods:
                        continue
                    match = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash(?:-(lite))?", name)
                    if match:
                        ranked.append((1 if match.group(2) else 0, -float(match.group(1)), name))
            except CloudError as exc:
                log.info("Gemini model discovery unavailable: %s", exc)

            models = [name for _, _, name in sorted(ranked)]
            fallback = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"]
            if self.model:
                models.insert(0, self.model)
            for name in fallback:
                if name not in models:
                    models.append(name)
            self._gemini_models = models
            log.info("Gemini fallback model order: %s", ", ".join(models))
            return list(models)

    @staticmethod
    def _gemini_tools(tools):
        declarations = []
        for tool in tools or []:
            fn = (tool or {}).get("function") or {}
            if not fn.get("name"):
                continue
            declaration = {"name": fn["name"], "description": fn.get("description", "")}
            params = fn.get("parameters")
            if isinstance(params, dict) and params:
                declaration["parameters"] = params
            declarations.append(declaration)
        return [{"functionDeclarations": declarations}] if declarations else []

    @staticmethod
    def _gemini_contents(messages):
        system_parts = []
        contents = []
        for message in messages:
            role = message.get("role")
            content = message.get("content")
            if role in ("system", "developer"):
                if content:
                    system_parts.append(str(content))
            elif role == "user":
                contents.append({"role": "user", "parts": [{"text": str(content or "")}]})
            elif role == "assistant":
                parts = message.get("_gemini_parts")
                if not parts:
                    parts = []
                    if content:
                        parts.append({"text": str(content)})
                    for call in message.get("tool_calls") or []:
                        fn = call.get("function") or {}
                        args = _safe_json(fn.get("arguments") or "{}", {})
                        parts.append({"functionCall": {"name": fn.get("name", ""), "args": args if isinstance(args, dict) else {}}})
                if parts:
                    contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                result = _safe_json(content, None)
                if result is None:
                    result = {"result": str(content or "")}
                elif not isinstance(result, dict):
                    result = {"result": result}
                name = message.get("_name") or message.get("name") or "tool"
                response_part = {"functionResponse": {"name": name, "response": result}}
                if contents and contents[-1].get("role") == "user":
                    contents[-1]["parts"].append(response_part)
                else:
                    contents.append({"role": "user", "parts": [response_part]})
        return "\n\n".join(system_parts), contents

    @staticmethod
    def _gemini_tool_mode(tool_choice):
        if tool_choice == "none":
            return "NONE"
        if tool_choice == "required" or isinstance(tool_choice, dict):
            return "ANY"
        return "AUTO"

    def _gemini_chat(self, messages, tools, tool_choice, max_tokens):
        system, contents = self._gemini_contents(messages)
        body = {
            "contents": contents,
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        gemini_tools = self._gemini_tools(tools)
        if gemini_tools:
            body["tools"] = gemini_tools
            body["toolConfig"] = {"functionCallingConfig": {"mode": self._gemini_tool_mode(tool_choice)}}

        last_error = None
        response_data = None
        selected_model = None
        for model in self._gemini_candidates()[:5]:
            url = _join_url(self.base_url, f"models/{model}:generateContent")
            try:
                response_data = self._request(url, body=body, headers=self._gemini_headers())
                selected_model = model
                break
            except CloudError as exc:
                last_error = exc
               
                if exc.code not in (404, 429, 500, 502, 503, 504):
                    raise
                log.info("Gemini model %s unavailable (HTTP %s); trying next", model, exc.code)

        if response_data is None:
            raise last_error or CloudError("Gemini не вернул ответ")

        try:
            candidate = response_data["candidates"][0]
            parts = candidate.get("content", {}).get("parts", [])
        except (KeyError, IndexError, TypeError) as exc:
            detail = json.dumps(response_data.get("promptFeedback", response_data), ensure_ascii=False)[:500]
            raise CloudError(f"Gemini вернул пустой ответ: {detail}") from exc

        text = "".join(
            part.get("text", "")
            for part in parts
            if isinstance(part, dict) and "text" in part and not part.get("thought")
        ).strip()
        tool_calls = []
        for index, part in enumerate(parts):
            call = part.get("functionCall") if isinstance(part, dict) else None
            if call:
                tool_calls.append({
                    "id": f"gemini_call_{index}",
                    "type": "function",
                    "function": {
                        "name": call.get("name", ""),
                        "arguments": json.dumps(call.get("args") or {}, ensure_ascii=False),
                    },
                })

        self.model = selected_model or self.model
        result = {"role": "assistant", "content": text or None, "_gemini_parts": parts}
        if tool_calls:
            result["tool_calls"] = tool_calls
        return result


cloud = CloudLLM()

# Локальная модель (llama.cpp) — запасной вариант, если облако не отвечает.
local = CloudLLM()


def configure_local(config: Dict[str, Any]) -> None:
    """Настройка локальной модели из AI_LOCAL_* переменных."""
    if not config.get("AI_LOCAL_ENABLED"):
        local.configure({})
        return
    local.configure({
        "AI_PROVIDER": "llamacpp",
        "AI_API_BASE": config.get("AI_LOCAL_BASE"),
        "AI_API_MODEL": config.get("AI_LOCAL_MODEL"),
        "AI_API_TIMEOUT": config.get("AI_LOCAL_TIMEOUT"),
    })
