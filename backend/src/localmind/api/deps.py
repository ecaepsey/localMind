from typing import Annotated

from fastapi import Depends, Request

from localmind.core.config import Settings
from localmind.db import Database
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.chat.prompt import PromptBuilder
from localmind.modules.chat.service import ChatService
from localmind.modules.documents.service import DocumentService
from localmind.providers.base import AIProvider


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_provider(request: Request) -> AIProvider:
    provider: AIProvider = request.app.state.provider
    return provider


def get_config_repository(request: Request) -> ConfigRepository:
    database: Database = request.app.state.database
    return ConfigRepository(database)


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ProviderDep = Annotated[AIProvider, Depends(get_provider)]
ConfigRepositoryDep = Annotated[ConfigRepository, Depends(get_config_repository)]


def get_prompt_builder(settings: SettingsDep) -> PromptBuilder:
    return PromptBuilder.from_settings(settings)


PromptBuilderDep = Annotated[PromptBuilder, Depends(get_prompt_builder)]


def get_chat_service(
    settings: SettingsDep, provider: ProviderDep, config: ConfigRepositoryDep
) -> ChatService:
    return ChatService(provider, settings, config)


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]


def get_document_service(request: Request) -> DocumentService:
    service: DocumentService = request.app.state.documents
    return service


DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]
