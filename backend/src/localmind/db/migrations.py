"""Schema migrations, applied in version order at startup (see ADR 0005).

Never edit a migration that has shipped; add a new one with the next version number.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    sql: str


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        1,
        "business_profile_and_assistant_config",
        """
        CREATE TABLE business_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            company_name TEXT NOT NULL,
            industry TEXT NOT NULL,
            description TEXT NOT NULL,
            preferred_language TEXT NOT NULL
        );
        -- One row per assistant; Phase 2 uses only id 1. Lists are JSON arrays of strings.
        CREATE TABLE assistant_config (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            system_prompt TEXT NOT NULL,
            responsibilities TEXT NOT NULL,
            response_rules TEXT NOT NULL
        );
        """,
    ),
    Migration(
        2,
        "documents_and_chunks",
        """
        -- The status column doubles as the processing queue: 'uploaded' means waiting.
        -- `generation` increases on every reprocess or retry, so a job that finishes after its
        -- document was reset or deleted cannot save its result (see ADR 0006).
        CREATE TABLE documents (
            id TEXT PRIMARY KEY,
            original_filename TEXT NOT NULL,
            storage_path TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            checksum TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL
                CHECK (status IN ('uploaded', 'processing', 'processed', 'failed')),
            page_count INTEGER,
            chunk_count INTEGER NOT NULL DEFAULT 0,
            error_code TEXT,
            error_message TEXT,
            text_preview TEXT NOT NULL DEFAULT '',
            chunking_config TEXT,
            generation INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            processed_at TEXT
        );
        CREATE INDEX documents_status ON documents (status, created_at);
        CREATE INDEX documents_created_at ON documents (created_at);

        -- Future embedding rows reference chunks with ON DELETE CASCADE, so deleting or
        -- reprocessing a document also invalidates its embeddings.
        CREATE TABLE document_chunks (
            id INTEGER PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            token_count INTEGER NOT NULL,
            page_start INTEGER,
            page_end INTEGER,
            section_title TEXT,
            section_path TEXT NOT NULL,
            content_checksum TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (document_id, chunk_index)
        );
        """,
    ),
)
