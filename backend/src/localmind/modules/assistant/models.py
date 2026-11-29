"""Business and assistant configuration. Independent of the AI provider and the model in use."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BusinessProfile:
    company_name: str = ""
    industry: str = ""
    description: str = ""
    # Free text such as "English". Empty means "reply in the user's language".
    preferred_language: str = ""


@dataclass(frozen=True, slots=True)
class AssistantConfiguration:
    name: str = ""
    # Added after the built-in instructions; never replaces them.
    system_prompt: str = ""
    responsibilities: tuple[str, ...] = ()
    response_rules: tuple[str, ...] = ()
