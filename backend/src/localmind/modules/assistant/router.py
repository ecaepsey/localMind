from typing import Annotated

from fastapi import APIRouter, Path, Response

from localmind.api.deps import (
    CollectionRepositoryDep,
    ConfigRepositoryDep,
    PromptBuilderDep,
    SettingsDep,
)
from localmind.core.config import Settings
from localmind.core.errors import AppError
from localmind.modules.assistant.models import (
    AssistantConfiguration,
    BusinessProfile,
    KnowledgeSettings,
)
from localmind.modules.assistant.schemas import (
    AssistantConfigSchema,
    AssistantInputSchema,
    AssistantListSchema,
    AssistantSchema,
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
    for assistant in repo.list_assistants() or [repo.default_assistant()]:
        _ensure_prompt_fits(builder, profile, assistant.configuration)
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
    _ensure_budget_fits(settings, knowledge)
    repo.save_knowledge_settings(knowledge)
    return KnowledgeSettingsSchema.from_domain(repo.get_knowledge_settings())


# Assistants (Phase 6). The endpoints above edit the default assistant.

AssistantId = Annotated[int, Path(ge=1)]


@router.get("/assistants")
def list_assistants(repo: ConfigRepositoryDep) -> AssistantListSchema:
    assistants = repo.list_assistants() or [repo.ensure_default_assistant()]
    return AssistantListSchema(items=[AssistantSchema.from_assistant(a) for a in assistants])


@router.post("/assistants", status_code=201)
def create_assistant(
    body: AssistantInputSchema,
    repo: ConfigRepositoryDep,
    collections: CollectionRepositoryDep,
    builder: PromptBuilderDep,
    settings: SettingsDep,
) -> AssistantSchema:
    config, knowledge = _validated(body, repo, collections, builder, settings)
    assistant = repo.create_assistant(config, knowledge, body.collection_ids)
    return AssistantSchema.from_assistant(assistant)


@router.get("/assistants/{assistant_id}")
def get_assistant_by_id(assistant_id: AssistantId, repo: ConfigRepositoryDep) -> AssistantSchema:
    assistant = repo.get_assistant_by_id(assistant_id)
    if assistant is None:
        raise _assistant_not_found()
    return AssistantSchema.from_assistant(assistant)


@router.put("/assistants/{assistant_id}")
def update_assistant(
    assistant_id: AssistantId,
    body: AssistantInputSchema,
    repo: ConfigRepositoryDep,
    collections: CollectionRepositoryDep,
    builder: PromptBuilderDep,
    settings: SettingsDep,
) -> AssistantSchema:
    config, knowledge = _validated(body, repo, collections, builder, settings)
    assistant = repo.update_assistant(assistant_id, config, knowledge, body.collection_ids)
    if assistant is None:
        raise _assistant_not_found()
    return AssistantSchema.from_assistant(assistant)


@router.delete("/assistants/{assistant_id}", status_code=204)
def delete_assistant(assistant_id: AssistantId, repo: ConfigRepositoryDep) -> Response:
    """Conversations with this assistant continue with the default assistant."""
    deleted = repo.delete_assistant(assistant_id)
    if deleted is None:
        raise _assistant_not_found()
    if not deleted:
        raise AppError(
            "assistant_is_default",
            "The default assistant cannot be deleted. Make another assistant the default first.",
            status_code=409,
        )
    return Response(status_code=204)


@router.post("/assistants/{assistant_id}/default")
def make_default_assistant(assistant_id: AssistantId, repo: ConfigRepositoryDep) -> AssistantSchema:
    if not repo.set_default_assistant(assistant_id):
        raise _assistant_not_found()
    assistant = repo.get_assistant_by_id(assistant_id)
    assert assistant is not None
    return AssistantSchema.from_assistant(assistant)


def _validated(
    body: AssistantInputSchema,
    repo: ConfigRepositoryDep,
    collections: CollectionRepositoryDep,
    builder: PromptBuilder,
    settings: Settings,
) -> tuple[AssistantConfiguration, KnowledgeSettings]:
    config, knowledge = body.to_domain(), body.knowledge.to_domain()
    _ensure_prompt_fits(builder, repo.get_business_profile(), config)
    _ensure_budget_fits(settings, knowledge)
    if body.collection_ids:
        wanted = set(body.collection_ids)
        if collections.existing_ids(list(wanted)) != wanted:
            raise AppError(
                "collection_not_found", "One of the collections does not exist.", status_code=422
            )
    return config, knowledge


def _assistant_not_found() -> AppError:
    return AppError("assistant_not_found", "The assistant does not exist.", status_code=404)


def _ensure_budget_fits(settings: Settings, knowledge: KnowledgeSettings) -> None:
    budget = knowledge.knowledge_budget_tokens
    available = settings.context_window - settings.max_response_tokens
    if budget is not None and budget > available // 2:
        raise AppError(
            "knowledge_budget_too_large",
            f"The knowledge budget may use at most {available // 2} tokens (half of the "
            "context left after the response).",
            status_code=422,
        )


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
