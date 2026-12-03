from fastapi import APIRouter

from localmind.modules.assistant.router import router as assistant_router
from localmind.modules.chat.router import router as chat_router
from localmind.modules.conversations.router import router as conversations_router
from localmind.modules.documents.router import router as documents_router
from localmind.modules.knowledge.router import router as knowledge_router
from localmind.modules.system.router import router as system_router

router = APIRouter(prefix="/api/v1")
router.include_router(system_router)
router.include_router(chat_router)
router.include_router(assistant_router)
router.include_router(documents_router)
router.include_router(knowledge_router)
router.include_router(conversations_router)
