from collections.abc import Sequence

from localmind.core.config import Settings
from localmind.providers.base import AIProvider, ChatMessage, ChatStream, GenerationOptions


class ChatService:
    """Generation with the configured chat model; prompts are built by rag/service.py."""

    def __init__(self, provider: AIProvider, settings: Settings) -> None:
        self._provider = provider
        self._settings = settings

    def resolve_model(self, requested: str | None) -> str:
        return requested or self._settings.default_model

    def generation_options(self) -> GenerationOptions:
        return GenerationOptions(
            num_ctx=self._settings.context_window,
            max_tokens=self._settings.max_response_tokens,
            think=self._settings.enable_thinking,
        )

    def stream(self, prompt: Sequence[ChatMessage], model: str) -> ChatStream:
        """Generate a reply to a fully built `prompt`."""
        return self._provider.stream_chat(prompt, model, self.generation_options())
