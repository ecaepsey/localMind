from fastapi import APIRouter

from localmind.api.deps import ConfigRepositoryDep, PromptBuilderDep, SettingsDep
from localmind.core.errors import AppError
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.modules.assistant.schemas import (
    AssistantConfigSchema,
    BusinessProfileSchema,
    KnowledgeSettingsSchema,
)
from localmind.modules.chat.prompt import PromptBuilder, estimate_tokens

router = APIRouter(tags=["configuration"])

# Plain `def` endpoints: FastAPI runs them in a thread pool, so blocking SQLite calls are fine.


@router.get("/business-profile")
def get_business_profile(repo: ConfigRepositoryDep) -> BusinessProfileSchema:
    return BusinessProfileSchema.from_domain(repo.get_business_profile())


@router.put("/business-profile")
def put_business_profile(
    body: BusinessProfileSchema, repo: ConfigRepositoryDep, builder: PromptBuilderDep
) -> BusinessProfileSchema:
    profile = body.to_domain()
    _ensure_prompt_fits(builder, profile, repo.get_assistant())
    repo.save_business_profile(profile)
    return BusinessProfileSchema.from_domain(repo.get_business_profile())


@router.get("/assistant")
def get_assistant(repo: ConfigRepositoryDep) -> AssistantConfigSchema:
    return AssistantConfigSchema.from_domain(repo.get_assistant())


@router.put("/assistant")
def put_assistant(
    body: AssistantConfigSchema, repo: ConfigRepositoryDep, builder: PromptBuilderDep
) -> AssistantConfigSchema:
    config = body.to_domain()
    _ensure_prompt_fits(builder, repo.get_business_profile(), config)
    repo.save_assistant(config)
    return AssistantConfigSchema.from_domain(repo.get_assistant())


@router.get("/assistant/knowledge")
def get_knowledge_settings(repo: ConfigRepositoryDep) -> KnowledgeSettingsSchema:
    return KnowledgeSettingsSchema.from_domain(repo.get_knowledge_settings())


@router.put("/assistant/knowledge")
def put_knowledge_settings(
    body: KnowledgeSettingsSchema, repo: ConfigRepositoryDep, settings: SettingsDep
) -> KnowledgeSettingsSchema:
    knowledge = body.to_domain()
    budget = knowledge.knowledge_budget_tokens
    available = settings.context_window - settings.max_response_tokens
    if budget is not None and budget > available // 2:
        raise AppError(
            "knowledge_budget_too_large",
            f"The knowledge budget may use at most {available // 2} tokens (half of the "
            "context left after the response).",
            status_code=422,
        )
    repo.save_knowledge_settings(knowledge)
    return KnowledgeSettingsSchema.from_domain(repo.get_knowledge_settings())


def _ensure_prompt_fits(
    builder: PromptBuilder, profile: BusinessProfile, assistant: AssistantConfiguration
) -> None:
    """Reject configuration whose system message would leave too little room for the chat."""
    tokens = estimate_tokens(builder.system_prompt(profile, assistant))
    limit = builder.max_system_prompt_tokens
    if tokens > limit:
        raise AppError(
            "configuration_too_long",
            f"The configuration is too long: together with the built-in instructions it would "
            f"use about {tokens} tokens, and the limit is {limit} (half of the context left "
            "after the response). Shorten the description, responsibilities, rules or custom "
            "prompt, or ask your administrator to increase LOCALMIND_CONTEXT_WINDOW.",
            status_code=422,
        )
