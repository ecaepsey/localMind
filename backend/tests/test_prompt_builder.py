import pytest

from localmind.core.errors import AppError
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.modules.chat.prompt import PromptBuilder, PromptSection, estimate_tokens
from localmind.providers.base import ChatMessage

BASE = "You are LocalMind."
EMPTY_PROFILE = BusinessProfile()
EMPTY_ASSISTANT = AssistantConfiguration()
PROFILE = BusinessProfile(
    company_name="Acme Dental",
    industry="Healthcare",
    description="A family dental clinic.",
    preferred_language="Russian",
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
        "Always reply in Russian, even when the user writes in another language. "
        "Switch languages only if the user explicitly asks you to.\n\n"
        "## Additional instructions\n"
        "Be warm."
    )


def test_partial_configuration_omits_empty_sections() -> None:
    prompt = builder().system_prompt(
        BusinessProfile(industry="Logistics"), AssistantConfiguration(response_rules=("Be brief",))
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
        ChatMessage(role="user" if i % 2 == 0 else "assistant", content=f"{i}" * 800)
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
