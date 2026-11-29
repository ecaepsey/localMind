from typing import Literal

from pydantic import BaseModel, Field, field_validator

MAX_MESSAGES = 200
MAX_MESSAGE_CHARS = 32_000


class ChatMessageIn(BaseModel):
    # System messages are injected server-side only.
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ChatStreamRequest(BaseModel):
    messages: list[ChatMessageIn] = Field(min_length=1, max_length=MAX_MESSAGES)
    model: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("messages")
    @classmethod
    def _last_message_is_user(cls, messages: list[ChatMessageIn]) -> list[ChatMessageIn]:
        if messages[-1].role != "user":
            raise ValueError("the last message must have role 'user'")
        return messages
