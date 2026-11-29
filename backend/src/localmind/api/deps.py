from typing import Annotated

from fastapi import Depends, Request

from localmind.core.config import Settings
from localmind.modules.chat.service import ChatService
from localmind.providers.base import AIProvider


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_provider(request: Request) -> AIProvider:
    provider: AIProvider = request.app.state.provider
    return provider


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ProviderDep = Annotated[AIProvider, Depends(get_provider)]


def get_chat_service(settings: SettingsDep, provider: ProviderDep) -> ChatService:
    return ChatService(provider, settings)


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]
