from typing import Annotated

from fastapi import Depends, Request

from localmind.core.activity import ActivityTracker
from localmind.core.config import Settings
from localmind.db import Database
from localmind.modules.admin.service import AdminService
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.backup.service import BackupService
from localmind.modules.chat.prompt import PromptBuilder
from localmind.modules.chat.service import ChatService
from localmind.modules.collections.repository import CollectionRepository
from localmind.modules.conversations.repository import ConversationRepository
from localmind.modules.documents.service import DocumentService
from localmind.modules.jobs.service import JobsService
from localmind.modules.knowledge.service import KnowledgeService
from localmind.modules.rag.service import RAGService
from localmind.modules.setup.service import SetupService
from localmind.modules.updates.service import UpdateService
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


def get_collection_repository(request: Request) -> CollectionRepository:
    database: Database = request.app.state.database
    return CollectionRepository(database)


CollectionRepositoryDep = Annotated[CollectionRepository, Depends(get_collection_repository)]


def get_prompt_builder(settings: SettingsDep) -> PromptBuilder:
    return PromptBuilder.from_settings(settings)


PromptBuilderDep = Annotated[PromptBuilder, Depends(get_prompt_builder)]


def get_chat_service(settings: SettingsDep, provider: ProviderDep) -> ChatService:
    return ChatService(provider, settings)


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]


def get_document_service(request: Request) -> DocumentService:
    service: DocumentService = request.app.state.documents
    return service


DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]


def get_activity(request: Request) -> ActivityTracker:
    activity: ActivityTracker = request.app.state.activity
    return activity


ActivityDep = Annotated[ActivityTracker, Depends(get_activity)]


def get_knowledge_service(request: Request) -> KnowledgeService:
    service: KnowledgeService = request.app.state.knowledge
    return service


KnowledgeServiceDep = Annotated[KnowledgeService, Depends(get_knowledge_service)]


def get_conversation_repository(request: Request) -> ConversationRepository:
    database: Database = request.app.state.database
    return ConversationRepository(database)


ConversationRepositoryDep = Annotated[ConversationRepository, Depends(get_conversation_repository)]


def get_rag_service(request: Request, settings: SettingsDep, chat: ChatServiceDep) -> RAGService:
    knowledge: KnowledgeService = request.app.state.knowledge
    return RAGService(
        request.app.state.database,
        chat,
        PromptBuilder.from_settings(settings),
        knowledge.retrieval,
        context_window=settings.context_window,
        max_response_tokens=settings.max_response_tokens,
    )


RAGServiceDep = Annotated[RAGService, Depends(get_rag_service)]


def get_jobs_service(request: Request) -> JobsService:
    service: JobsService = request.app.state.jobs
    return service


JobsServiceDep = Annotated[JobsService, Depends(get_jobs_service)]


def get_admin_service(request: Request) -> AdminService:
    state = request.app.state
    return AdminService(
        state.settings,
        state.database,
        state.provider,
        state.documents,
        state.knowledge,
        state.jobs,
        state.backups_dir,
    )


AdminServiceDep = Annotated[AdminService, Depends(get_admin_service)]


def get_backup_service(request: Request) -> BackupService:
    service: BackupService = request.app.state.backups
    return service


BackupServiceDep = Annotated[BackupService, Depends(get_backup_service)]


def get_setup_service(request: Request) -> SetupService:
    service: SetupService = request.app.state.setup
    return service


SetupServiceDep = Annotated[SetupService, Depends(get_setup_service)]


def get_update_service(request: Request) -> UpdateService:
    service: UpdateService = request.app.state.updates
    return service


UpdateServiceDep = Annotated[UpdateService, Depends(get_update_service)]
