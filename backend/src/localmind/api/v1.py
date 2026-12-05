from fastapi import APIRouter

from localmind.modules.admin.router import router as admin_router
from localmind.modules.assistant.router import router as assistant_router
from localmind.modules.backup.router import router as backup_router
from localmind.modules.chat.router import router as chat_router
from localmind.modules.collections.router import router as collections_router
from localmind.modules.conversations.router import router as conversations_router
from localmind.modules.documents.router import router as documents_router
from localmind.modules.jobs.router import router as jobs_router
from localmind.modules.knowledge.router import router as knowledge_router
from localmind.modules.setup.router import router as setup_router
from localmind.modules.system.router import router as system_router
from localmind.modules.updates.router import router as updates_router

router = APIRouter(prefix="/api/v1")
router.include_router(system_router)
router.include_router(chat_router)
router.include_router(assistant_router)
router.include_router(documents_router)
router.include_router(knowledge_router)
router.include_router(conversations_router)
router.include_router(collections_router)
router.include_router(jobs_router)
router.include_router(admin_router)
router.include_router(backup_router)
router.include_router(setup_router)
router.include_router(updates_router)
