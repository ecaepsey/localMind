"""Business and assistant configuration. Independent of the AI provider and the model in use."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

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
    "Говоря о компании, используй только сведения из её профиля и базы знаний; если нужной "
    "информации нет, честно скажи об этом",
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


# general: no documents; assisted: documents first, general knowledge allowed and marked as
# such; knowledge_only: company answers only from documents (Phase 5).
KnowledgeMode = Literal["general", "assisted", "knowledge_only"]
RetrievalMode = Literal["hybrid", "semantic", "keyword"]
MAX_KNOWLEDGE_TOP_K = 10


@dataclass(frozen=True, slots=True)
class KnowledgeSettings:
    mode: KnowledgeMode = "knowledge_only"
    # Most sources given to the model per answer (fewer if they do not fit the context).
    top_k: int = 5
    retrieval_mode: RetrievalMode = "hybrid"
    # Drop semantic matches below this cosine similarity; None keeps all (see Phase 4).
    min_similarity: float | None = None
    # Tokens for retrieved knowledge; None divides the context automatically.
    knowledge_budget_tokens: int | None = None
    # Knowledge only: replace answers without a valid source citation with the
    # insufficient-knowledge message instead of only flagging them.
    strict_citations: bool = False


@dataclass(frozen=True, slots=True)
class Assistant:
    """One configured assistant (Phase 6): instructions, knowledge settings and the
    collections it may retrieve from. Exactly one assistant is the default."""

    id: int
    configuration: AssistantConfiguration = field(default_factory=AssistantConfiguration)
    knowledge: KnowledgeSettings = field(default_factory=KnowledgeSettings)
    # None: every enabled document; otherwise only documents in these collections.
    collection_ids: tuple[str, ...] | None = None
    is_default: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None
