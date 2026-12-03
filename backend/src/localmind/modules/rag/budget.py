"""Token budget for a knowledge-backed request.

Everything must fit the generation model's context (`LOCALMIND_CONTEXT_WINDOW`), which also
holds the answer (`LOCALMIND_MAX_RESPONSE_TOKENS`). Priority: the system message and the
current question are never cut (an oversized question is rejected); retrieved knowledge gets
its budget next; conversation history gets what is left, newest first (PromptBuilder trims
it). Counts use the conservative estimate in core/tokens.py; a margin covers chat-template
tokens the estimate does not see.
"""

from dataclasses import dataclass

from localmind.core.errors import AppError
from localmind.modules.chat.prompt import estimate_tokens

# Share of the room left after the system message and question that knowledge may use,
# when no explicit knowledge budget is configured.
KNOWLEDGE_SHARE = 0.65
# Chat-template tokens around the messages that the estimate does not count.
TEMPLATE_MARGIN_TOKENS = 64


@dataclass(frozen=True, slots=True)
class KnowledgeBudget:
    input_tokens: int
    system_tokens: int
    question_tokens: int
    knowledge_tokens: int


def plan_budget(
    *,
    context_window: int,
    max_response_tokens: int,
    system_prompt: str,
    question: str,
    configured_knowledge_tokens: int | None = None,
) -> KnowledgeBudget:
    input_tokens = context_window - max_response_tokens - TEMPLATE_MARGIN_TOKENS
    system = estimate_tokens(system_prompt)
    question_tokens = estimate_tokens(question)
    remaining = input_tokens - system - question_tokens
    if remaining < 0:
        raise AppError(
            "message_too_long",
            "The message is too long for the configured context window.",
            status_code=422,
        )
    automatic = int(remaining * KNOWLEDGE_SHARE)
    knowledge = (
        automatic
        if configured_knowledge_tokens is None
        else min(configured_knowledge_tokens, remaining)
    )
    return KnowledgeBudget(input_tokens, system, question_tokens, knowledge)
