"""Business and assistant configuration. Independent of the AI provider and the model in use."""

from dataclasses import dataclass

# Defaults for an install that was never configured: a Russian-language assistant with generic,
# industry-neutral duties and rules. All of them are editable in Settings.
DEFAULT_PREFERRED_LANGUAGE = "Русский"
DEFAULT_RESPONSIBILITIES = (
    "Отвечать на вопросы клиентов и сотрудников о компании, её товарах и услугах",
    "Помогать быстро находить нужную информацию",
    "Если вопрос требует участия сотрудника (жалоба, возврат, индивидуальные условия), "
    "предлагать связаться с компанией напрямую",
)
DEFAULT_RESPONSE_RULES = (
    "Отвечай кратко, вежливо и по делу",
    "Обращайся к собеседнику на «вы»",
    "Говоря о компании, используй только сведения из её профиля; если нужной информации нет, "
    "честно скажи об этом",
    "Никогда не придумывай цены, сроки, адреса и условия",
)


@dataclass(frozen=True, slots=True)
class BusinessProfile:
    company_name: str = ""
    industry: str = ""
    description: str = ""
    # Free text such as "English". Empty means "reply in the user's language".
    preferred_language: str = DEFAULT_PREFERRED_LANGUAGE


@dataclass(frozen=True, slots=True)
class AssistantConfiguration:
    name: str = ""
    # Added after the built-in instructions; never replaces them.
    system_prompt: str = ""
    responsibilities: tuple[str, ...] = DEFAULT_RESPONSIBILITIES
    response_rules: tuple[str, ...] = DEFAULT_RESPONSE_RULES
