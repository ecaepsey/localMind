"""Provider-independent AI runtime interface.

Business logic depends only on this module. Concrete runtimes (Ollama today; llama.cpp,
vLLM, etc. later) implement `AIProvider`.
"""

from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

Role = Literal["system", "user", "assistant"]
FinishReason = Literal["stop", "length"]


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class GenerationOptions:
    temperature: float | None = None
    # Total context size (prompt + response) the runtime should allocate.
    num_ctx: int | None = None
    max_tokens: int | None = None
    # None = runtime default; False disables reasoning output on models that support it.
    think: bool | None = None


@dataclass(frozen=True, slots=True)
class ChatChunk:
    content: str
    # Reasoning output, kept separate from `content`; empty unless thinking is enabled.
    thinking: str = ""


@dataclass(frozen=True, slots=True)
class ChatResult:
    content: str
    finish_reason: FinishReason
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    thinking: str = ""


@dataclass(frozen=True, slots=True)
class ModelInfo:
    id: str
    size_bytes: int | None = None
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    available: bool
    version: str | None = None
    detail: str | None = None


class ProviderError(Exception):
    """Base class for all AI provider failures."""


class ProviderUnavailable(ProviderError):
    """The runtime cannot be reached (not running, wrong address, connection refused)."""


class ModelNotFound(ProviderError):
    def __init__(self, model: str) -> None:
        super().__init__(f"model not found: {model}")
        self.model = model


class ProviderResponseError(ProviderError):
    """The runtime was reachable but returned an error or malformed response."""


ChatStream = AsyncGenerator[ChatChunk | ChatResult, None]


class AIProvider(Protocol):
    async def chat(
        self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions
    ) -> ChatResult: ...

    def stream_chat(
        self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions
    ) -> ChatStream:
        """Yield zero or more `ChatChunk`s followed by exactly one final `ChatResult`.

        Raises `ProviderError` subclasses. Closing the generator (`aclose()`) must cancel
        the underlying generation request.
        """
        ...

    async def list_models(self) -> list[ModelInfo]: ...

    async def health_check(self) -> ProviderHealth: ...

    async def aclose(self) -> None: ...
