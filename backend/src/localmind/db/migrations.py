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
    Migration(
        3,
        "keyword_search_and_embeddings",
        """
        -- Keyword search over chunk text and section headings, kept in sync by triggers
        -- (FK cascades fire them too, so deleting a document removes its entries).
        CREATE VIRTUAL TABLE chunk_search USING fts5(
            content, section, tokenize = 'unicode61 remove_diacritics 2'
        );
        CREATE TRIGGER document_chunks_search_insert AFTER INSERT ON document_chunks BEGIN
            INSERT INTO chunk_search (rowid, content, section)
            VALUES (
                new.id,
                new.content,
                (SELECT COALESCE(group_concat(value, ' / '), '') FROM json_each(new.section_path))
            );
        END;
        CREATE TRIGGER document_chunks_search_delete AFTER DELETE ON document_chunks BEGIN
            DELETE FROM chunk_search WHERE rowid = old.id;
        END;
        INSERT INTO chunk_search (rowid, content, section)
        SELECT id, content,
               (SELECT COALESCE(group_concat(value, ' / '), '') FROM json_each(section_path))
        FROM document_chunks;

        CREATE INDEX document_chunks_checksum ON document_chunks (content_checksum);

        -- One vector index per embedding model version. Searches use only the active index;
        -- a model change builds a new one and switches when it is complete (ADR 0007).
        CREATE TABLE embedding_indexes (
            id INTEGER PRIMARY KEY,
            model_name TEXT NOT NULL,
            model_digest TEXT NOT NULL,
            dimension INTEGER NOT NULL CHECK (dimension > 0),
            status TEXT NOT NULL CHECK (status IN ('building', 'active', 'retired')),
            created_at TEXT NOT NULL,
            activated_at TEXT
        );
        CREATE UNIQUE INDEX embedding_indexes_one_active
            ON embedding_indexes (status) WHERE status = 'active';
        CREATE UNIQUE INDEX embedding_indexes_one_building
            ON embedding_indexes (status) WHERE status = 'building';

        -- One embedding per index and distinct chunk text. A chunk is indexed when its
        -- content_checksum has a row here, so reprocessed text that did not change keeps its
        -- embedding. `vector` (float32) is the source of truth; the sqlite-vec table
        -- vec_<index id>, created at runtime, holds the same vectors under the same id.
        CREATE TABLE chunk_embeddings (
            id INTEGER PRIMARY KEY,
            index_id INTEGER NOT NULL REFERENCES embedding_indexes (id) ON DELETE CASCADE,
            content_checksum TEXT NOT NULL,
            vector BLOB NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (index_id, content_checksum)
        );

        -- Only failures are stored; indexing progress is computed from the tables above.
        CREATE TABLE indexing_failures (
            document_id TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
            index_id INTEGER NOT NULL REFERENCES embedding_indexes (id) ON DELETE CASCADE,
            error_code TEXT NOT NULL,
            error_message TEXT NOT NULL,
            attempts INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (document_id, index_id)
        );
        """,
    ),
    Migration(
        4,
        "conversations_and_knowledge_settings",
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX conversations_updated_at ON conversations (updated_at);

        -- `client_message_id` (user messages) makes sending idempotent. An assistant message
        -- left 'streaming' by a crash is marked 'interrupted' at startup.
        CREATE TABLE chat_messages (
            id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            status TEXT NOT NULL
                CHECK (status IN ('streaming', 'complete', 'stopped', 'failed', 'interrupted')),
            client_message_id TEXT,
            reply_to TEXT REFERENCES chat_messages (id) ON DELETE CASCADE,
            model TEXT,
            knowledge_mode TEXT,
            retrieval_status TEXT,
            validation_status TEXT,
            finish_reason TEXT,
            error_code TEXT,
            diagnostics TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE (conversation_id, client_message_id)
        );
        CREATE INDEX chat_messages_conversation ON chat_messages (conversation_id, created_at);

        -- Sources given to the model for an assistant message, with a snapshot of their
        -- metadata. `cited` marks the ones the answer referenced. When a document is deleted,
        -- the excerpt is erased (deletion policy) and the citation says it is unavailable;
        -- when it is reprocessed, `chunk_id` becomes NULL and the snapshot is kept, never
        -- re-linked to new text.
        CREATE TABLE message_citations (
            id INTEGER PRIMARY KEY,
            message_id TEXT NOT NULL REFERENCES chat_messages (id) ON DELETE CASCADE,
            source_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            cited INTEGER NOT NULL DEFAULT 0,
            document_id TEXT REFERENCES documents (id) ON DELETE SET NULL,
            chunk_id INTEGER REFERENCES document_chunks (id) ON DELETE SET NULL,
            document_deleted INTEGER NOT NULL DEFAULT 0,
            document_name TEXT NOT NULL,
            page_start INTEGER,
            page_end INTEGER,
            section_title TEXT,
            section_path TEXT NOT NULL,
            excerpt TEXT,
            content_checksum TEXT,
            UNIQUE (message_id, source_id)
        );
        CREATE INDEX message_citations_document ON message_citations (document_id);
        CREATE INDEX message_citations_chunk ON message_citations (chunk_id);
        CREATE TRIGGER documents_delete_citations BEFORE DELETE ON documents BEGIN
            UPDATE message_citations SET excerpt = NULL, document_deleted = 1
            WHERE document_id = old.id;
        END;

        -- Knowledge settings of the assistant (Phase 5).
        ALTER TABLE assistant_config ADD COLUMN knowledge_mode TEXT;
        ALTER TABLE assistant_config ADD COLUMN knowledge_settings TEXT;
        """,
    ),
    Migration(
        5,
        "administration",
        """
        -- Disabled documents stay stored and indexed but are never retrieved.
        ALTER TABLE documents ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1;

        -- Collections group documents; a document may belong to several.
        CREATE TABLE collections (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE document_collections (
            collection_id TEXT NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
            document_id TEXT NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
            PRIMARY KEY (collection_id, document_id)
        );
        CREATE INDEX document_collections_document ON document_collections (document_id);

        -- Several assistants. The Phase 2 assistant (id 1) becomes the default one. An
        -- assistant with all_collections = 0 retrieves only from its assistant_collections.
        ALTER TABLE assistant_config ADD COLUMN all_collections INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE assistant_config ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE assistant_config ADD COLUMN created_at TEXT;
        ALTER TABLE assistant_config ADD COLUMN updated_at TEXT;
        UPDATE assistant_config SET is_default = 1 WHERE id = 1;
        CREATE UNIQUE INDEX assistant_config_one_default
            ON assistant_config (is_default) WHERE is_default = 1;
        CREATE TABLE assistant_collections (
            assistant_id INTEGER NOT NULL REFERENCES assistant_config (id) ON DELETE CASCADE,
            collection_id TEXT NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
            PRIMARY KEY (assistant_id, collection_id)
        );

        -- The assistant a conversation talks to; NULL means the default assistant (also
        -- after its assistant is deleted).
        ALTER TABLE conversations ADD COLUMN assistant_id INTEGER
            REFERENCES assistant_config (id) ON DELETE SET NULL;

        -- Small persistent application flags, such as paused background processing.
        CREATE TABLE app_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """,
    ),
)
