"""API schemas for business and assistant configuration. Mirrored in frontend/src/api/types.ts.

PUT bodies are full replacements: every field is required. Strings are trimmed, and empty
list items are dropped.
"""

from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from localmind.modules.assistant.models import (
    MAX_KNOWLEDGE_TOP_K,
    Assistant,
    AssistantConfiguration,
    BusinessProfile,
    KnowledgeMode,
    KnowledgeSettings,
    RetrievalMode,
)

# Keep in sync with frontend/src/features/settings/limits.ts.
COMPANY_NAME_MAX = 200
INDUSTRY_MAX = 200
DESCRIPTION_MAX = 2000
LANGUAGE_MAX = 50
ASSISTANT_NAME_MAX = 100
SYSTEM_PROMPT_MAX = 4000
LIST_ITEMS_MAX = 20
LIST_ITEM_MAX = 300


def _text(max_length: int) -> object:
    return StringConstraints(strip_whitespace=True, max_length=max_length)


ListItem = Annotated[str, _text(LIST_ITEM_MAX)]


class BusinessProfileSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_name: Annotated[str, _text(COMPANY_NAME_MAX)]
    industry: Annotated[str, _text(INDUSTRY_MAX)]
    description: Annotated[str, _text(DESCRIPTION_MAX)]
    preferred_language: Annotated[str, _text(LANGUAGE_MAX)]

    @classmethod
    def from_domain(cls, profile: BusinessProfile) -> Self:
        return cls(
            company_name=profile.company_name,
            industry=profile.industry,
            description=profile.description,
            preferred_language=profile.preferred_language,
        )

    def to_domain(self) -> BusinessProfile:
        return BusinessProfile(
            company_name=self.company_name,
            industry=self.industry,
            description=self.description,
            preferred_language=self.preferred_language,
        )


class AssistantConfigSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, _text(ASSISTANT_NAME_MAX)]
    system_prompt: Annotated[str, _text(SYSTEM_PROMPT_MAX)]
    responsibilities: list[ListItem] = Field(max_length=LIST_ITEMS_MAX)
    response_rules: list[ListItem] = Field(max_length=LIST_ITEMS_MAX)

    @field_validator("responsibilities", "response_rules")
    @classmethod
    def _drop_empty_items(cls, items: list[str]) -> list[str]:
        return [item for item in items if item]

    @classmethod
    def from_domain(cls, config: AssistantConfiguration) -> Self:
        return cls(
            name=config.name,
            system_prompt=config.system_prompt,
            responsibilities=list(config.responsibilities),
            response_rules=list(config.response_rules),
        )

    def to_domain(self) -> AssistantConfiguration:
        return AssistantConfiguration(
            name=self.name,
            system_prompt=self.system_prompt,
            responsibilities=tuple(self.responsibilities),
            response_rules=tuple(self.response_rules),
        )


class KnowledgeSettingsSchema(BaseModel):
    """How the assistant uses the knowledge base. PUT is a full replacement."""

    model_config = ConfigDict(extra="forbid")

    mode: KnowledgeMode
    top_k: Annotated[int, Field(ge=1, le=MAX_KNOWLEDGE_TOP_K)]
    retrieval_mode: RetrievalMode
    min_similarity: Annotated[float, Field(ge=-1, le=1)] | None
    knowledge_budget_tokens: Annotated[int, Field(ge=200, le=100_000)] | None
    strict_citations: bool

    @classmethod
    def from_domain(cls, s: KnowledgeSettings) -> Self:
        return cls(
            mode=s.mode,
            top_k=s.top_k,
            retrieval_mode=s.retrieval_mode,
            min_similarity=s.min_similarity,
            knowledge_budget_tokens=s.knowledge_budget_tokens,
            strict_citations=s.strict_citations,
        )

    def to_domain(self) -> KnowledgeSettings:
        return KnowledgeSettings(
            mode=self.mode,
            top_k=self.top_k,
            retrieval_mode=self.retrieval_mode,
            min_similarity=self.min_similarity,
            knowledge_budget_tokens=self.knowledge_budget_tokens,
            strict_citations=self.strict_citations,
        )


CollectionIdField = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class AssistantInputSchema(AssistantConfigSchema):
    """Create or replace an assistant. `collection_ids` None: every enabled document;
    a list: only documents in those collections (an empty list: no documents)."""

    knowledge: KnowledgeSettingsSchema
    collection_ids: Annotated[list[CollectionIdField], Field(max_length=200)] | None


class AssistantSchema(AssistantInputSchema):
    id: int
    is_default: bool
    created_at: datetime | None
    updated_at: datetime | None

    @classmethod
    def from_assistant(cls, a: Assistant) -> Self:
        return cls(
            **AssistantConfigSchema.from_domain(a.configuration).model_dump(),
            knowledge=KnowledgeSettingsSchema.from_domain(a.knowledge),
            collection_ids=list(a.collection_ids) if a.collection_ids is not None else None,
            id=a.id,
            is_default=a.is_default,
            created_at=a.created_at,
            updated_at=a.updated_at,
        )


class AssistantListSchema(BaseModel):
    items: list[AssistantSchema]
