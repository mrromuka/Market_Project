"""Заглушка вместо старой модели airllm/transformers (удалена).

ИИ теперь работает через ai/cloud.py: облако -> локальная llama.cpp -> правила в assistant.py.
Интерфейс сохранён, чтобы assistant.py и routes/ai.py не пришлось менять.
"""


class LLMService:
    enabled = False
    ready = False
    last_seconds = None

    def configure(self, config):
        pass

    def status(self):
        return {"enabled": False, "ready": False, "loading": False, "busy": False,
                "error": False, "backend": None, "last_seconds": None}

    def preload_async(self):
        pass

    def ensure_loaded(self, wait=False):
        return False

    def generate(self, messages, max_new_tokens=None):
        return None


llm = LLMService()
