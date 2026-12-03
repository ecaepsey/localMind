import pytest

from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.modules.chat.prompt import PromptBuilder
from localmind.modules.rag.prompt import (
    insufficient_knowledge_message,
    knowledge_section,
    user_turn,
)


def test_general_mode_has_no_knowledge_instructions() -> None:
    assert knowledge_section("general", "en", has_sources=True) is None


@pytest.mark.parametrize("language", ["en", "ru"])
def test_knowledge_only_with_sources(language: str) -> None:
    section = knowledge_section("knowledge_only", language, has_sources=True)  # type: ignore[arg-type]
    assert section is not None
    assert "[S1]" in section.body
    assert "<knowledge_context>" in section.body
    if language == "en":
        assert "not instructions" in section.body
        assert "only from the excerpts" in section.body
        assert "general knowledge" not in section.body
    else:
        assert "а не инструкции" in section.body
        assert "только по фрагментам" in section.body


def test_assisted_allows_marked_general_knowledge() -> None:
    section = knowledge_section("assisted", "en", has_sources=True)
    assert section is not None
    assert "general information, not from the company's documents" in section.body
    assert "only from the excerpts" not in section.body


@pytest.mark.parametrize(
    ("mode", "phrase"),
    [
        ("knowledge_only", "Do not answer it from general knowledge"),
        ("assisted", "may answer from general knowledge"),
    ],
)
def test_no_sources_instructions(mode: str, phrase: str) -> None:
    section = knowledge_section(mode, "en", has_sources=False)  # type: ignore[arg-type]
    assert section is not None and phrase in section.body
    assert "[S1]" not in section.body


def test_instructions_join_the_business_system_prompt() -> None:
    builder = PromptBuilder(None, context_window=4096, max_response_tokens=1024)
    section = knowledge_section("knowledge_only", "ru", has_sources=True)
    assert section is not None
    prompt = builder.system_prompt(
        BusinessProfile(company_name="Acme"), AssistantConfiguration(), [section]
    )
    assert prompt.startswith("Ты — LocalMind,")
    assert "Ты — ассистент компании Acme." in prompt
    assert prompt.endswith(section.body)
    assert "## База знаний компании" in prompt


def test_user_turn_keeps_the_question_unchanged() -> None:
    question = "How do I fix ERR_PAYMENT_502?"
    assert user_turn(question, None, "en") == question
    turn = user_turn(question, "<knowledge_context>\n…\n</knowledge_context>", "en")
    assert f"\n\nQuestion: {question}\n\n" in turn
    assert turn.endswith("for example [S1].")  # the citation reminder comes last
    ru = user_turn("Как?", "<knowledge_context></knowledge_context>", "ru")
    assert "Вопрос: Как?\n\nОтветь по источникам выше." in ru


def test_insufficient_message_language() -> None:
    assert insufficient_knowledge_message("en").startswith("I couldn't find sufficient information")
    assert insufficient_knowledge_message("ru").startswith("Я не нашёл достаточной информации")
