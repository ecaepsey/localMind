"""Deterministic in-memory AIProvider for tests and UI development without a model."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field

from localmind.providers.base import (
    ChatChunk,
    ChatMessage,
    ChatResult,
    ChatStream,
    GenerationOptions,
    ModelInfo,
    ModelNotFound,
    ProviderHealth,
    ProviderResponseError,
    ProviderUnavailable,
)


@dataclass
class FakeCall:
    messages: list[ChatMessage]
    model: str
    options: GenerationOptions


@dataclass
class FakeProvider:
    tokens: Sequence[str] = ("Hello", ", ", "world", "!")
    # Reasoning chunks yielded before `tokens`, as a thinking model would.
    thinking_tokens: Sequence[str] = ()
    models: Sequence[str] = ("fake-model:latest",)
    available: bool = True
    # Raise ProviderResponseError before yielding the token at this index.
    fail_at_token: int | None = None
    token_delay_seconds: float = 0.0
    # Scripted replies: each call takes the next list of tokens instead of `tokens`.
    replies: list[Sequence[str]] = field(default_factory=list)

    calls: list[FakeCall] = field(default_factory=list)
    completed_streams: int = 0
    cancelled_streams: int = 0

    async def chat(
        self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions
    ) -> ChatResult:
        result: ChatResult | None = None
        async for item in self.stream_chat(messages, model, options):
            if isinstance(item, ChatResult):
                result = item
        assert result is not None
        return result

    async def stream_chat(
        self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions
    ) -> ChatStream:
        self.calls.append(FakeCall(list(messages), model, options))
        self._check(model)
        tokens = self.replies.pop(0) if self.replies else self.tokens
        completed = False
        try:
            for thought in self.thinking_tokens:
                await asyncio.sleep(self.token_delay_seconds)
                yield ChatChunk("", thought)
            for index, token in enumerate(tokens):
                if self.fail_at_token == index:
                    raise ProviderResponseError("simulated failure")
                await asyncio.sleep(self.token_delay_seconds)
                yield ChatChunk(token)
            completed = True
            yield ChatResult(
                content="".join(tokens),
                finish_reason="stop",
                prompt_tokens=sum(len(m.content) for m in messages),
                completion_tokens=len(tokens),
                thinking="".join(self.thinking_tokens),
            )
        finally:
            if completed:
                self.completed_streams += 1
            else:
                self.cancelled_streams += 1

    async def list_models(self) -> list[ModelInfo]:
        if not self.available:
            raise ProviderUnavailable("fake provider offline")
        return [ModelInfo(id=m) for m in self.models]

    async def health_check(self) -> ProviderHealth:
        if not self.available:
            return ProviderHealth(available=False, detail="fake provider offline")
        return ProviderHealth(available=True, version="fake")

    async def aclose(self) -> None:
        return None

    def _check(self, model: str) -> None:
        if not self.available:
            raise ProviderUnavailable("fake provider offline")
        if model not in self.models:
            raise ModelNotFound(model)
