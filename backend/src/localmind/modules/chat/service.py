from collections.abc import Sequence

from localmind.core.config import Settings
from localmind.core.errors import AppError
from localmind.providers.base import AIProvider, ChatMessage, ChatStream, GenerationOptions

# Per-message overhead for role markers and separators in chat templates.
_MESSAGE_OVERHEAD_TOKENS = 4


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 characters per token) used until a real tokenizer is wired in."""
    return len(text) // 4 + _MESSAGE_OVERHEAD_TOKENS


class ChatService:
    def __init__(self, provider: AIProvider, settings: Settings) -> None:
        self._provider = provider
        self._settings = settings

    def resolve_model(self, requested: str | None) -> str:
        return requested or self._settings.default_model

    def build_prompt(self, history: Sequence[ChatMessage]) -> list[ChatMessage]:
        """Prepend the system prompt and keep the most recent messages that fit the context."""
        system = ChatMessage(role="system", content=self._settings.system_prompt)
        budget = (
            self._settings.context_window
            - self._settings.max_response_tokens
            - estimate_tokens(system.content)
        )
        kept: list[ChatMessage] = []
        for message in reversed(history):
            cost = estimate_tokens(message.content)
            if cost > budget:
                break
            kept.append(message)
            budget -= cost
        if not kept:
            raise AppError(
                "message_too_long",
                "The message is too long for the configured context window.",
                status_code=422,
            )
        kept.reverse()
        return [system, *kept]

    def generation_options(self) -> GenerationOptions:
        return GenerationOptions(
            num_ctx=self._settings.context_window,
            max_tokens=self._settings.max_response_tokens,
            think=self._settings.enable_thinking,
        )

    def stream(self, history: Sequence[ChatMessage], model: str) -> ChatStream:
        return self._provider.stream_chat(
            self.build_prompt(history), model, self.generation_options()
        )
