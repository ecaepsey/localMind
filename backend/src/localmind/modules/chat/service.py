import asyncio
from collections.abc import Sequence

from localmind.core.config import Settings
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.chat.prompt import PromptBuilder
from localmind.providers.base import AIProvider, ChatMessage, ChatStream, GenerationOptions


class ChatService:
    def __init__(self, provider: AIProvider, settings: Settings, config: ConfigRepository) -> None:
        self._provider = provider
        self._settings = settings
        self._config = config
        self._builder = PromptBuilder.from_settings(settings)

    def resolve_model(self, requested: str | None) -> str:
        return requested or self._settings.default_model

    async def build_prompt(self, messages: Sequence[ChatMessage]) -> list[ChatMessage]:
        """Prompt for `messages`, whose last item is the current user message.

        Configuration is read on every request, so saved changes apply without a restart.
        """
        profile, assistant = await asyncio.to_thread(self._load_config)
        *history, message = messages
        return self._builder.build(history, message, profile, assistant)

    def generation_options(self) -> GenerationOptions:
        return GenerationOptions(
            num_ctx=self._settings.context_window,
            max_tokens=self._settings.max_response_tokens,
            think=self._settings.enable_thinking,
        )

    async def stream(self, messages: Sequence[ChatMessage], model: str) -> ChatStream:
        prompt = await self.build_prompt(messages)
        return self._provider.stream_chat(prompt, model, self.generation_options())

    def _load_config(self) -> tuple[BusinessProfile, AssistantConfiguration]:
        return self._config.get_business_profile(), self._config.get_assistant()
