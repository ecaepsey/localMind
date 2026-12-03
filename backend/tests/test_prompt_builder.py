import pytest

from localmind.core.errors import AppError
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.modules.chat.prompt import (
    PromptBuilder,
    PromptSection,
    estimate_tokens,
    prompt_language,
)
from localmind.providers.base import ChatMessage

BASE = "You are LocalMind."
# No preferred language at all; the default profile is Russian (see the test below).
EMPTY_PROFILE = BusinessProfile(preferred_language="")
# No duties or rules at all; the default assistant has generic Russian ones.
EMPTY_ASSISTANT = AssistantConfiguration(responsibilities=(), response_rules=())
PROFILE = BusinessProfile(
    company_name="Acme Dental",
    industry="Healthcare",
    description="A family dental clinic.",
    preferred_language="English",
)
ASSISTANT = AssistantConfiguration(
    name="Aida",
    system_prompt="Be warm.",
    responsibilities=("Answer questions about opening hours",),
    response_rules=("Never give a medical diagnosis", "Keep answers short"),
)


def builder(context_window: int = 4096, max_response_tokens: int = 1024) -> PromptBuilder:
    return PromptBuilder(
        BASE, context_window=context_window, max_response_tokens=max_response_tokens
    )


def user(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=text)


def test_unconfigured_system_prompt_is_only_the_built_in_instructions() -> None:
    assert builder().system_prompt(EMPTY_PROFILE, EMPTY_ASSISTANT) == BASE


def test_full_system_prompt_layout() -> None:
    assert builder().system_prompt(PROFILE, ASSISTANT) == (
        "You are LocalMind.\n\n"
        "## Identity\n"
        "Your name is Aida. When asked who you are, introduce yourself as Aida. "
        "LocalMind is only the platform you run on.\n\n"
        "## Business\n"
        "You are the assistant of Acme Dental.\n"
        "Industry: Healthcare\n"
        "About the company:\n"
        "A family dental clinic.\n\n"
        "## Your responsibilities\n"
        "- Answer questions about opening hours\n\n"
        "## Response rules (always follow them)\n"
        "- Never give a medical diagnosis\n"
        "- Keep answers short\n\n"
        "## Language\n"
        "Always reply in English, even when the user writes in another language. "
        "Switch languages only if the user explicitly asks you to.\n\n"
        "## Additional instructions\n"
        "Be warm."
    )


def test_partial_configuration_omits_empty_sections() -> None:
    prompt = builder().system_prompt(
        BusinessProfile(industry="Logistics", preferred_language=""),
        AssistantConfiguration(responsibilities=(), response_rules=("Be brief",)),
    )
    assert prompt == (
        "You are LocalMind.\n\n"
        "## Business\nIndustry: Logistics\n\n"
        "## Response rules (always follow them)\n- Be brief"
    )


def test_custom_system_prompt_extends_built_in_instructions() -> None:
    prompt = builder().system_prompt(EMPTY_PROFILE, AssistantConfiguration(system_prompt="X"))
    assert prompt.startswith(BASE)
    assert prompt.endswith("## Additional instructions\nX")


def test_context_sections_come_last() -> None:
    context = [PromptSection("Relevant documents", "Opening hours: 9-18.")]
    prompt = builder().system_prompt(PROFILE, ASSISTANT, context)
    assert prompt.endswith(
        "## Additional instructions\nBe warm.\n\n## Relevant documents\nOpening hours: 9-18."
    )


def test_build_orders_system_history_and_current_message() -> None:
    history = [user("Hi"), ChatMessage(role="assistant", content="Hello!")]
    messages = builder().build(history, user("Hours?"), PROFILE, ASSISTANT)
    assert messages[0].role == "system"
    assert messages[0].content == builder().system_prompt(PROFILE, ASSISTANT)
    assert messages[1:] == [*history, user("Hours?")]


def test_history_trimmed_to_budget_but_current_message_kept() -> None:
    b = builder(context_window=1024, max_response_tokens=256)
    current = user("c" * 800)
    history = [
        ChatMessage(role="user" if i % 2 == 0 else "assistant", content=chr(ord("a") + i) * 800)
        for i in range(9)
    ]
    messages = b.build(history, current, EMPTY_PROFILE, EMPTY_ASSISTANT)
    # Budget: 768 - estimate(system) - estimate(current) = 768 - 8 - 204 = 556; each costs 204.
    assert messages[1:] == [*history[-2:], current]
    assert sum(estimate_tokens(m.content) for m in messages) <= b.input_budget


def test_configuration_reduces_history_budget() -> None:
    b = builder(context_window=1024, max_response_tokens=256)
    history = [user(f"{i}" * 400) for i in range(6)]
    unconfigured = b.build(history, user("q"), EMPTY_PROFILE, EMPTY_ASSISTANT)
    configured = b.build(
        history, user("q"), BusinessProfile(description="d" * 1200), EMPTY_ASSISTANT
    )
    assert len(configured) < len(unconfigured)


def test_message_that_cannot_fit_is_rejected() -> None:
    with pytest.raises(AppError) as exc_info:
        builder(context_window=1024, max_response_tokens=256).build(
            [], user("x" * 4000), EMPTY_PROFILE, EMPTY_ASSISTANT
        )
    assert exc_info.value.code == "message_too_long"


def test_max_system_prompt_tokens_is_half_the_input_budget() -> None:
    assert builder(context_window=4096, max_response_tokens=1024).max_system_prompt_tokens == 1536


RU_PROFILE = BusinessProfile(
    company_name="Alatau Coffee",
    industry="Кофейни",
    description="Обжариваем кофе в Алматы.",
    preferred_language="Русский",
)
RU_ASSISTANT = AssistantConfiguration(
    name="Бин",
    system_prompt="Будь дружелюбным.",
    responsibilities=("Отвечать о кофе",),
    response_rules=("Не придумывай цены",),
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Русский", "ru"),
        ("русский язык", "ru"),
        ("Russian", "ru"),
        (" ru ", "ru"),
        ("English", "en"),
        ("Kazakh", "en"),
        ("", "en"),
    ],
)
def test_prompt_language(value: str, expected: str) -> None:
    assert prompt_language(value) == expected


def test_russian_preferred_language_uses_russian_scaffolding() -> None:
    assert builder().system_prompt(RU_PROFILE, RU_ASSISTANT) == (
        "You are LocalMind.\n\n"
        "## Кто ты\n"
        "Тебя зовут Бин. Когда тебя спрашивают, кто ты, представляйся как Бин. "
        "LocalMind — это только платформа, на которой ты работаешь.\n\n"
        "## Компания\n"
        "Ты — ассистент компании Alatau Coffee.\n"
        "Сфера деятельности: Кофейни\n"
        "О компании:\n"
        "Обжариваем кофе в Алматы.\n\n"
        "## Твои обязанности\n"
        "- Отвечать о кофе\n\n"
        "## Правила ответов (соблюдай их всегда)\n"
        "- Не придумывай цены\n\n"
        "## Язык\n"
        "Всегда отвечай на русском языке, даже если пользователь пишет на другом языке. "
        "Переходи на другой язык, только если пользователь явно об этом попросит.\n\n"
        "## Дополнительные инструкции\n"
        "Будь дружелюбным."
    )


def test_default_built_in_instructions_follow_prompt_language() -> None:
    default = PromptBuilder(None, context_window=4096, max_response_tokens=1024)
    assert default.system_prompt(EMPTY_PROFILE, EMPTY_ASSISTANT).startswith("You are LocalMind,")
    russian = default.system_prompt(BusinessProfile(preferred_language="Русский"), EMPTY_ASSISTANT)
    assert russian.startswith("Ты — LocalMind,")


def test_configured_built_in_instructions_are_used_in_every_language() -> None:
    assert builder().system_prompt(RU_PROFILE, EMPTY_ASSISTANT).startswith(BASE)


def test_braces_in_configuration_are_kept_literally() -> None:
    profile = BusinessProfile(company_name="{name} Inc", preferred_language="")
    prompt = builder().system_prompt(profile, EMPTY_ASSISTANT)
    assert "You are the assistant of {name} Inc." in prompt


def test_token_estimate_counts_cyrillic_more_densely_than_ascii() -> None:
    # Measured on Qwen3: ~4.6 chars/token for English, ~2.8 for Russian.
    assert estimate_tokens("a" * 400) == 100 + 4
    assert estimate_tokens("я" * 400) == 160 + 4
    assert estimate_tokens("学" * 10) == 10 + 4


def test_default_profile_makes_a_russian_assistant() -> None:
    default = PromptBuilder(None, context_window=4096, max_response_tokens=1024)
    prompt = default.system_prompt(BusinessProfile(), EMPTY_ASSISTANT)
    assert prompt.startswith("Ты — LocalMind,")
    assert prompt.endswith(
        "## Язык\nВсегда отвечай на русском языке, даже если пользователь пишет на другом языке. "
        "Переходи на другой язык, только если пользователь явно об этом попросит."
    )


def test_default_assistant_brings_generic_duties_and_rules() -> None:
    prompt = builder().system_prompt(BusinessProfile(), AssistantConfiguration())
    assert "## Твои обязанности\n- Отвечать на вопросы клиентов и сотрудников о компании" in prompt
    assert "- Никогда не придумывай цены, сроки, адреса и условия" in prompt
    assert "## Кто ты" not in prompt  # no default name; the built-in instructions name LocalMind
