import asyncio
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
from localmind.core.activity import ActivityTracker
from localmind.core.config import Settings, get_settings
from localmind.core.errors import register_error_handlers
from localmind.core.maintenance import Maintenance, MaintenanceMiddleware
from localmind.core.security import SameOriginMiddleware
from localmind.db import Database, DatabaseError
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.backup.service import BackupService
from localmind.modules.backup.swap import recover_interrupted_restore
from localmind.modules.conversations.repository import ConversationRepository
from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.documents.service import DocumentService
from localmind.modules.documents.storage import DocumentStorage
from localmind.modules.documents.worker import DocumentProcessor
from localmind.modules.jobs.control import ProcessingControl
from localmind.modules.jobs.service import JobsService
from localmind.modules.knowledge.download import ModelDownloader
from localmind.modules.knowledge.indexer import KnowledgeIndexer
from localmind.modules.knowledge.retrieval import RetrievalConfig, RetrievalService
from localmind.modules.knowledge.service import KnowledgeService
from localmind.modules.knowledge.store import IndexStore
from localmind.modules.setup.service import SetupService, apply_setup_choices
from localmind.modules.updates.service import UpdateService
from localmind.providers.base import AIProvider
from localmind.providers.embeddings import EmbeddingProvider
from localmind.providers.ollama import OllamaProvider
from localmind.providers.ollama_embeddings import OllamaEmbeddingProvider
from localmind.providers.ollama_runtime import OllamaRuntime

BUNDLED_STATIC_DIR = Path(__file__).parent / "static"
DATABASE_FILENAME = "localmind.db"
BACKUPS_DIRNAME = "backups"

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    provider: AIProvider | None = None,
    embedding_provider: EmbeddingProvider | None = None,
) -> FastAPI:
    """Build the application. `provider` and `embedding_provider` override the configured
    runtime (used by tests)."""
    settings = settings or get_settings()
    # Installed app: an already running Ollama, or LocalMind's private one (ADR 0010).
    runtime = OllamaRuntime(
        settings.resolved_data_dir(),
        settings.ollama_base_url,
        settings.private_ollama_port,
        managed=settings.managed_runtime,
    )
    ollama_url = runtime.base_url
    database = Database(settings.resolved_data_dir() / DATABASE_FILENAME)
    control = ProcessingControl(database)
    documents = _document_service(settings, database, control)
    activity = ActivityTracker()
    embeddings = embedding_provider or OllamaEmbeddingProvider(
        ollama_url,
        timeout_seconds=settings.embedding_timeout_seconds,
        keep_alive=settings.embedding_keep_alive,
    )
    knowledge = _knowledge_service(settings, database, embeddings, activity, control)
    jobs = JobsService(documents, knowledge, control)
    setup = SetupService(database, runtime, embeddings, knowledge, settings)
    maintenance = Maintenance()
    backups = BackupService(
        db=database,
        documents=documents,
        knowledge=knowledge,
        control=control,
        activity=activity,
        maintenance=maintenance,
        backups_dir=settings.resolved_data_dir() / BACKUPS_DIRNAME,
        data_dir=settings.resolved_data_dir(),
        max_upload_bytes=settings.backup_max_upload_gb * 1024**3,
    )
    updates = UpdateService(settings.update_url, settings.resolved_data_dir(), backups)
    # Document files must not change while a backup copies them.
    documents.before_file_change = backups.refuse_file_changes
    # Processed documents are indexed; deleted or reprocessed ones are pruned from the index.
    documents.processor.on_processed = knowledge.changed
    documents.on_removed = knowledge.changed

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if await asyncio.to_thread(recover_interrupted_restore, settings.resolved_data_dir()):
            logger.warning("An interrupted restore was rolled back at startup")
        try:
            applied = database.initialize()
        except (DatabaseError, sqlite3.Error, OSError) as exc:
            logger.error("Cannot open the database at %s: %s", database.path, exc)
            raise
        if applied:
            logger.info("Applied database migrations %s to %s", applied, database.path)
        await asyncio.to_thread(ConfigRepository(database).ensure_default_assistant)
        # The chat model chosen in the setup wizard replaces the configured default.
        app.state.settings = await asyncio.to_thread(apply_setup_choices, settings, database)
        await runtime.start()
        await asyncio.to_thread(updates.prune_installers)
        await control.load()
        try:
            await documents.processor.start()
        except OSError as exc:
            logger.error("Cannot open the documents folder %s: %s", documents.storage.root, exc)
            raise
        await knowledge.start()
        interrupted = await asyncio.to_thread(ConversationRepository(database).mark_interrupted)
        if interrupted:
            logger.info("Marked %d interrupted chat replies", interrupted)
        owned = provider is None
        app.state.provider = provider or OllamaProvider(
            ollama_url, timeout_seconds=settings.ollama_timeout_seconds
        )
        try:
            yield
        finally:
            # Running jobs are stopped; they are queued again at the next start.
            await knowledge.stop()
            await documents.processor.stop()
            if owned:
                await app.state.provider.aclose()
            if embedding_provider is None:
                await embeddings.aclose()
            await setup.stop()
            # Last: stops LocalMind's private Ollama (never one it did not start).
            await runtime.stop()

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
    app.state.knowledge = knowledge
    app.state.activity = activity
    app.state.jobs = jobs
    app.state.backups_dir = settings.resolved_data_dir() / BACKUPS_DIRNAME
    app.state.backups = backups
    app.state.runtime = runtime
    app.state.setup = setup
    app.state.updates = updates
    # The last middleware added runs first: foreign Host headers are rejected before Origin.
    app.add_middleware(MaintenanceMiddleware, maintenance=maintenance)
    app.add_middleware(SameOriginMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    register_error_handlers(app)
    app.include_router(api_router)

    static_dir = settings.static_dir or BUNDLED_STATIC_DIR
    if (static_dir / "index.html").is_file():
        _mount_frontend(app, static_dir.resolve())
    return app


def _document_service(
    settings: Settings, database: Database, control: ProcessingControl
) -> DocumentService:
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
        control=control,
    )
    return DocumentService(
        repository, storage, processor, max_upload_bytes=settings.max_upload_bytes
    )


def _knowledge_service(
    settings: Settings,
    database: Database,
    embeddings: EmbeddingProvider,
    activity: ActivityTracker,
    control: ProcessingControl,
) -> KnowledgeService:
    store = IndexStore(database)
    indexer = KnowledgeIndexer(
        store,
        embeddings,
        settings.embedding_model,
        batch_size=settings.embedding_batch_size,
        activity=activity,
        control=control,
    )
    retrieval = RetrievalService(
        database,
        store,
        embeddings,
        RetrievalConfig(
            semantic_candidates=settings.search_semantic_candidates,
            keyword_candidates=settings.search_keyword_candidates,
            rrf_k=settings.search_rrf_k,
            hybrid_keyword_scope=settings.search_hybrid_keyword_scope,
            min_similarity=settings.search_min_similarity,
            max_query_chars=settings.search_max_query_chars,
            max_top_k=settings.search_max_results,
        ),
        index_complete=lambda: indexer.state.caught_up,
    )
    downloader = ModelDownloader(embeddings, indexer.notify)
    return KnowledgeService(database, store, indexer, retrieval, downloader)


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
