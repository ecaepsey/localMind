"""Builds the messages sent to the model from configuration and the conversation.

System message layout, in order; empty sections are left out, so an unconfigured install sends
only the built-in instructions:

1. Built-in instructions (`LOCALMIND_SYSTEM_PROMPT`)
2. Identity (assistant name)
3. Business (company name, industry, description)
4. Responsibilities
5. Response rules
6. Language
7. Additional instructions (the custom system prompt)
8. Context sections: the extension point for retrieved documents and tool descriptions
   (always empty in Phase 2)

The wording is generic; nothing here is specific to an industry.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from localmind.core.config import Settings
from localmind.core.errors import AppError
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.providers.base import ChatMessage

# Per-message overhead for role markers and separators in chat templates.
_MESSAGE_OVERHEAD_TOKENS = 4


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 characters per token) used until a real tokenizer is wired in."""
    return len(text) // 4 + _MESSAGE_OVERHEAD_TOKENS


@dataclass(frozen=True, slots=True)
class PromptSection:
    title: str
    body: str


class PromptBuilder:
    def __init__(
        self, base_instructions: str, *, context_window: int, max_response_tokens: int
    ) -> None:
        self._base_instructions = base_instructions
        # Tokens available for the system message, history and current message.
        self.input_budget = context_window - max_response_tokens

    @classmethod
    def from_settings(cls, settings: Settings) -> "PromptBuilder":
        return cls(
            settings.system_prompt,
            context_window=settings.context_window,
            max_response_tokens=settings.max_response_tokens,
        )

    @property
    def max_system_prompt_tokens(self) -> int:
        """Largest system message allowed at save time, so history keeps at least half."""
        return self.input_budget // 2

    def system_prompt(
        self,
        profile: BusinessProfile,
        assistant: AssistantConfiguration,
        context: Sequence[PromptSection] = (),
    ) -> str:
        sections = [
            self._base_instructions.strip(),
            _identity(assistant),
            _business(profile),
            _bullets("Your responsibilities", assistant.responsibilities),
            _bullets("Response rules (always follow them)", assistant.response_rules),
            _language(profile),
            _section("Additional instructions", assistant.system_prompt),
            *(_section(s.title, s.body) for s in context),
        ]
        return "\n\n".join(s for s in sections if s)

    def build(
        self,
        history: Sequence[ChatMessage],
        message: ChatMessage,
        profile: BusinessProfile,
        assistant: AssistantConfiguration,
        context: Sequence[PromptSection] = (),
    ) -> list[ChatMessage]:
        """System message, the most recent history that fits the budget, then `message`.

        `message` is the current user message and is never dropped; if it cannot fit together
        with the system message, the request is rejected.
        """
        system = ChatMessage(role="system", content=self.system_prompt(profile, assistant, context))
        budget = (
            self.input_budget - estimate_tokens(system.content) - estimate_tokens(message.content)
        )
        if budget < 0:
            raise AppError(
                "message_too_long",
                "The message is too long for the configured context window.",
                status_code=422,
            )
        kept: list[ChatMessage] = []
        for item in reversed(history):
            cost = estimate_tokens(item.content)
            if cost > budget:
                break
            kept.append(item)
            budget -= cost
        kept.reverse()
        return [system, *kept, message]


def _section(title: str, body: str) -> str:
    body = body.strip()
    return f"## {title}\n{body}" if body else ""


def _bullets(title: str, items: Sequence[str]) -> str:
    return _section(title, "\n".join(f"- {item}" for item in items if item.strip()))


def _identity(assistant: AssistantConfiguration) -> str:
    if not assistant.name:
        return ""
    return _section(
        "Identity",
        f"Your name is {assistant.name}. When asked who you are, introduce yourself as "
        f"{assistant.name}. LocalMind is only the platform you run on.",
    )


def _business(profile: BusinessProfile) -> str:
    lines = []
    if profile.company_name:
        lines.append(f"You are the assistant of {profile.company_name}.")
    if profile.industry:
        lines.append(f"Industry: {profile.industry}")
    if profile.description:
        lines.append(f"About the company:\n{profile.description.strip()}")
    return _section("Business", "\n".join(lines))


def _language(profile: BusinessProfile) -> str:
    if not profile.preferred_language:
        return ""
    return _section(
        "Language",
        f"Always reply in {profile.preferred_language}, even when the user writes in another "
        "language. Switch languages only if the user explicitly asks you to.",
    )
