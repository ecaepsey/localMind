from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_MESSAGE_CHARS = 32_000


class ChatTurnRequest(BaseModel):
    """One user message. The server keeps the conversation; the client sends only the new
    message. Sending the same `client_message_id` again retries an unanswered message
    instead of storing it twice."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")] | None = None
    client_message_id: Annotated[
        str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    ]
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)
    ]
    model: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    # Only for a new conversation; omitted means the default assistant. An existing
    # conversation keeps its assistant.
    assistant_id: Annotated[int, Field(ge=1)] | None = None
