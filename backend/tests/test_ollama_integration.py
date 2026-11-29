"""Opt-in tests against a real Ollama instance: `uv run pytest -m integration`.

Uses LOCALMIND_OLLAMA_BASE_URL and LOCALMIND_TEST_MODEL (default qwen3:0.6b).
"""

import os

import pytest

from localmind.providers.base import ChatChunk, ChatMessage, ChatResult, GenerationOptions
from localmind.providers.ollama import OllamaProvider

pytestmark = pytest.mark.integration

BASE_URL = os.environ.get("LOCALMIND_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("LOCALMIND_TEST_MODEL", "qwen3:0.6b")


async def test_real_ollama_streams_a_reply() -> None:
    provider = OllamaProvider(BASE_URL)
    try:
        assert (await provider.health_check()).available
        assert MODEL in {m.id for m in await provider.list_models()}
        messages = [ChatMessage(role="user", content="Reply with the single word: pong")]
        options = GenerationOptions(num_ctx=2048, max_tokens=32, think=False)
        items = [i async for i in provider.stream_chat(messages, MODEL, options)]
        assert any(isinstance(i, ChatChunk) for i in items)
        assert isinstance(items[-1], ChatResult)
        assert items[-1].content.strip()
    finally:
        await provider.aclose()


async def test_real_ollama_returns_thinking_separately() -> None:
    provider = OllamaProvider(BASE_URL)
    try:
        messages = [ChatMessage(role="user", content="What is 17*3? Answer briefly.")]
        options = GenerationOptions(num_ctx=2048, max_tokens=512, think=True)
        items = [i async for i in provider.stream_chat(messages, MODEL, options)]
        result = items[-1]
        assert isinstance(result, ChatResult)
        assert result.thinking.strip()
        assert "<think>" not in result.content
    finally:
        await provider.aclose()
