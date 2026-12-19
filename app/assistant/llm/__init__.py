"""Model selection: APP_LLM_PROVIDER picks `fake` (default, deterministic, no key) or `gemini`."""

from app.assistant.llm.base import LLMClient
from app.assistant.llm.fake import FakeLLM
from app.assistant.llm.gemini import GeminiLLM
from app.config import Settings


def make_llm(settings: Settings) -> LLMClient:
    if settings.llm_provider == "gemini":
        return GeminiLLM(
            settings.gemini_api_key, settings.gemini_model, settings.assistant_timeout_seconds
        )
    return FakeLLM()
