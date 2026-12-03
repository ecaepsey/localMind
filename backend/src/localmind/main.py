import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from localmind import __version__
from localmind.api.v1 import router as api_router
from localmind.core.config import Settings, get_settings
from localmind.core.errors import register_error_handlers
from localmind.core.security import SameOriginMiddleware
from localmind.db import Database, DatabaseError
from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.documents.service import DocumentService
from localmind.modules.documents.storage import DocumentStorage
from localmind.modules.documents.worker import DocumentProcessor
from localmind.providers.base import AIProvider
from localmind.providers.ollama import OllamaProvider

BUNDLED_STATIC_DIR = Path(__file__).parent / "static"
DATABASE_FILENAME = "localmind.db"

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, provider: AIProvider | None = None) -> FastAPI:
    """Build the application. `provider` overrides the configured runtime (used by tests)."""
    settings = settings or get_settings()
    database = Database(settings.resolved_data_dir() / DATABASE_FILENAME)
    documents = _document_service(settings, database)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            applied = database.initialize()
        except (DatabaseError, sqlite3.Error, OSError) as exc:
            logger.error("Cannot open the database at %s: %s", database.path, exc)
            raise
        if applied:
            logger.info("Applied database migrations %s to %s", applied, database.path)
        try:
            await documents.processor.start()
        except OSError as exc:
            logger.error("Cannot open the documents folder %s: %s", documents.storage.root, exc)
            raise
        owned = provider is None
        app.state.provider = provider or OllamaProvider(
            settings.ollama_base_url, timeout_seconds=settings.ollama_timeout_seconds
        )
        try:
            yield
        finally:
            # Running jobs are stopped; they are queued again at the next start.
            await documents.processor.stop()
            if owned:
                await app.state.provider.aclose()

    app = FastAPI(
        title="LocalMind",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.database = database
    app.state.documents = documents
    # The last middleware added runs first: foreign Host headers are rejected before Origin.
    app.add_middleware(SameOriginMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    register_error_handlers(app)
    app.include_router(api_router)

    static_dir = settings.static_dir or BUNDLED_STATIC_DIR
    if (static_dir / "index.html").is_file():
        _mount_frontend(app, static_dir.resolve())
    return app


def _document_service(settings: Settings, database: Database) -> DocumentService:
    repository = DocumentRepository(database)
    storage = DocumentStorage(settings.resolved_documents_dir())
    processor = DocumentProcessor(
        repository,
        storage,
        ChunkingConfig(
            target_tokens=settings.chunk_target_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
            max_tokens=settings.chunk_max_tokens,
        ),
        concurrency=settings.processing_concurrency,
        time_limit=settings.processing_timeout_seconds,
    )
    return DocumentService(
        repository, storage, processor, max_upload_bytes=settings.max_upload_bytes
    )


def _mount_frontend(app: FastAPI, static_dir: Path) -> None:
    """Serve the compiled single-page app, falling back to index.html for client routes."""
    index = static_dir / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    async def frontend(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(status_code=404)
        candidate = (static_dir / path).resolve()
        if path and candidate.is_relative_to(static_dir) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)
