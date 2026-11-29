"""Builds the messages sent to the model from configuration and the conversation.

System message layout, in order; empty sections are left out, so an unconfigured install sends
only the built-in instructions:

1. Built-in instructions (`LOCALMIND_SYSTEM_PROMPT`, or the default for the prompt language)
2. Identity (assistant name)
3. Business (company name, industry, description)
4. Responsibilities
5. Response rules
6. Language
7. Additional instructions (the custom system prompt)
8. Context sections: the extension point for retrieved documents and tool descriptions
   (always empty in Phase 2)

The scaffolding is written in the business's preferred language when a template exists for it
(English and Russian), because small models follow a language far more reliably when the whole
prompt is in that language. The wording is generic; nothing here is specific to an industry.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from localmind.core.config import Settings
from localmind.core.errors import AppError
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.providers.base import ChatMessage

PromptLanguage = Literal["en", "ru"]

# Per-message overhead for role markers and separators in chat templates.
_MESSAGE_OVERHEAD_TOKENS = 4


def estimate_tokens(text: str) -> int:
    """Rough token estimate used until a real tokenizer is wired in.

    Measured on Qwen3: English averages ~4.6 characters per token and Russian ~2.8. ASCII is
    counted at 4 characters per token, Cyrillic at 2.5, and anything else at 1, so the estimate
    errs on the high side and trimming never overflows the context.
    """
    ascii_chars = cyrillic_chars = other_chars = 0
    for char in text:
        if char.isascii():
            ascii_chars += 1
        elif "Ѐ" <= char <= "ӿ":
            cyrillic_chars += 1
        else:
            other_chars += 1
    return ascii_chars // 4 + (cyrillic_chars * 2) // 5 + other_chars + _MESSAGE_OVERHEAD_TOKENS


def prompt_language(preferred_language: str) -> PromptLanguage:
    """Template language for a free-text preferred language; English when there is no template."""
    value = preferred_language.strip().lower()
    if value in {"ru", "rus"} or value.startswith(("рус", "russ")):
        return "ru"
    return "en"


@dataclass(frozen=True, slots=True)
class _Templates:
    instructions: str
    identity_title: str
    identity: str
    business_title: str
    company: str
    industry: str
    about: str
    responsibilities_title: str
    rules_title: str
    language_title: str
    language: str
    additional_title: str


_TEMPLATES: dict[PromptLanguage, _Templates] = {
    "en": _Templates(
        instructions=(
            "You are LocalMind, a helpful AI assistant running privately on this company's own "
            "infrastructure. Answer clearly and concisely. If you are not sure about something, "
            "say so."
        ),
        identity_title="Identity",
        identity=(
            "Your name is {name}. When asked who you are, introduce yourself as {name}. "
            "LocalMind is only the platform you run on."
        ),
        business_title="Business",
        company="You are the assistant of {company}.",
        industry="Industry: {industry}",
        about="About the company:\n{description}",
        responsibilities_title="Your responsibilities",
        rules_title="Response rules (always follow them)",
        language_title="Language",
        language=(
            "Always reply in {language}, even when the user writes in another language. "
            "Switch languages only if the user explicitly asks you to."
        ),
        additional_title="Additional instructions",
    ),
    "ru": _Templates(
        instructions=(
            "Ты — LocalMind, полезный ИИ-ассистент, который работает приватно на собственной "
            "инфраструктуре компании. Отвечай ясно и кратко. Если в чём-то не уверен, так и скажи."
        ),
        identity_title="Кто ты",
        identity=(
            "Тебя зовут {name}. Когда тебя спрашивают, кто ты, представляйся как {name}. "
            "LocalMind — это только платформа, на которой ты работаешь."
        ),
        business_title="Компания",
        company="Ты — ассистент компании {company}.",
        industry="Сфера деятельности: {industry}",
        about="О компании:\n{description}",
        responsibilities_title="Твои обязанности",
        rules_title="Правила ответов (соблюдай их всегда)",
        language_title="Язык",
        language=(
            "Всегда отвечай на русском языке, даже если пользователь пишет на другом языке. "
            "Переходи на другой язык, только если пользователь явно об этом попросит."
        ),
        additional_title="Дополнительные инструкции",
    ),
}


@dataclass(frozen=True, slots=True)
class PromptSection:
    title: str
    body: str


class PromptBuilder:
    def __init__(
        self, base_instructions: str | None, *, context_window: int, max_response_tokens: int
    ) -> None:
        # None: use the default built-in instructions for the prompt language.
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
        t = _TEMPLATES[prompt_language(profile.preferred_language)]
        base = t.instructions if self._base_instructions is None else self._base_instructions
        sections = [
            base.strip(),
            _identity(t, assistant),
            _business(t, profile),
            _bullets(t.responsibilities_title, assistant.responsibilities),
            _bullets(t.rules_title, assistant.response_rules),
            _language(t, profile),
            _section(t.additional_title, assistant.system_prompt),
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


def _identity(t: _Templates, assistant: AssistantConfiguration) -> str:
    if not assistant.name:
        return ""
    return _section(t.identity_title, t.identity.format(name=assistant.name))


def _business(t: _Templates, profile: BusinessProfile) -> str:
    lines = []
    if profile.company_name:
        lines.append(t.company.format(company=profile.company_name))
    if profile.industry:
        lines.append(t.industry.format(industry=profile.industry))
    if profile.description:
        lines.append(t.about.format(description=profile.description.strip()))
    return _section(t.business_title, "\n".join(lines))


def _language(t: _Templates, profile: BusinessProfile) -> str:
    if not profile.preferred_language:
        return ""
    return _section(t.language_title, t.language.format(language=profile.preferred_language))
