"""API schemas for business and assistant configuration. Mirrored in frontend/src/api/types.ts.

PUT bodies are full replacements: every field is required. Strings are trimmed, and empty
list items are dropped.
"""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile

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
