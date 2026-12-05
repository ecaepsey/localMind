import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, resolved from LOCALMIND_* environment variables, then `.env`."""

    model_config = SettingsConfigDict(env_prefix="LOCALMIND_", env_file=".env", extra="ignore")

    # Localhost-only by default. Network access is an explicit opt-in (Phase 3).
    host: str = "127.0.0.1"
    port: int = Field(default=8080, ge=1, le=65535)
    # Host header allow-list; protects the localhost API from DNS-rebinding attacks.
    allowed_hosts: list[str] = ["127.0.0.1", "localhost"]
    log_level: str = "INFO"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_timeout_seconds: float = Field(default=300.0, gt=0)
    # Installed app (Phase 7): LocalMind finds Ollama, or downloads and runs its own private
    # instance on `private_ollama_port`. Off in development, where Ollama runs separately.
    managed_runtime: bool = False
    private_ollama_port: int = Field(default=11435, ge=1, le=65535)
    # Where the installed app writes its log (it has no console); None logs to the console.
    log_file: Path | None = None
    # Release information checked for updates (Phase 7); empty disables update checks.
    update_url: str = "https://github.com/ecaepsey/localmind-releases/releases/latest/download/latest.json"

    default_model: str = "qwen3:1.7b"
    # Built-in instructions sent first in every system message. None: LocalMind's default,
    # written in the business's preferred language (English or Russian).
    system_prompt: str | None = None
    # Total tokens passed to the model (prompt + response); sent to Ollama as num_ctx.
    context_window: int = Field(default=4096, ge=512)
    max_response_tokens: int = Field(default=1024, ge=16)
    enable_thinking: bool = False

    # Directory with the compiled frontend. Defaults to the package's bundled `static/`.
    static_dir: Path | None = None
    # Directory for the database and other persistent data. Defaults to the OS user data folder.
    data_dir: Path | None = None
    # Uploaded documents. Defaults to `documents/` inside the data directory.
    documents_dir: Path | None = None

    max_upload_mb: int = Field(default=50, ge=1, le=1024)
    # Chunking, in estimated tokens (see core/tokens.py).
    chunk_target_tokens: int = Field(default=400, ge=50)
    chunk_overlap_tokens: int = Field(default=50, ge=0)
    chunk_max_tokens: int = Field(default=512, ge=50)
    # Documents processed at the same time, and the time allowed for one document.
    processing_concurrency: int = Field(default=1, ge=1, le=8)
    processing_timeout_seconds: float = Field(default=300.0, gt=0)
    # Largest backup file accepted for restoring (Phase 6).
    backup_max_upload_gb: int = Field(default=100, ge=1)

    # Embeddings and search (Phase 4). The embedding model runs in the same Ollama instance.
    embedding_model: str = "bge-m3"
    embedding_batch_size: int = Field(default=8, ge=1, le=128)
    embedding_timeout_seconds: float = Field(default=120.0, gt=0)
    # How long Ollama keeps the embedding model loaded after use (Ollama duration syntax).
    embedding_keep_alive: str = "1m"
    search_semantic_candidates: int = Field(default=20, ge=1, le=200)
    search_keyword_candidates: int = Field(default=20, ge=1, le=200)
    search_rrf_k: int = Field(default=60, ge=1)
    # Keyword matches used in hybrid search: every query word ("all"), any word, or only
    # technical identifiers. See docs/progress.md (Phase 4 evaluation).
    search_hybrid_keyword_scope: Literal["all", "any", "identifiers"] = "all"
    # Semantic results below this cosine similarity are dropped; unset keeps all.
    search_min_similarity: float | None = Field(default=None, ge=-1, le=1)
    search_max_query_chars: int = Field(default=1000, ge=10, le=10000)
    search_max_results: int = Field(default=50, ge=1, le=200)

    @model_validator(mode="after")
    def _check_chunk_sizes(self) -> Self:
        if not self.chunk_overlap_tokens < self.chunk_target_tokens <= self.chunk_max_tokens:
            raise ValueError(
                "Chunk sizes must satisfy chunk_overlap_tokens < chunk_target_tokens "
                "<= chunk_max_tokens"
            )
        return self

    def resolved_data_dir(self) -> Path:
        return self.data_dir or default_data_dir()

    def resolved_documents_dir(self) -> Path:
        return self.documents_dir or self.resolved_data_dir() / "documents"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


def default_data_dir() -> Path:
    """Per-user application data folder for the current OS."""
    home = Path.home()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        return Path(base) / "LocalMind" if base else home / "AppData" / "Local" / "LocalMind"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "LocalMind"
    base = os.environ.get("XDG_DATA_HOME")
    return Path(base) / "localmind" if base else home / ".local" / "share" / "localmind"


@lru_cache
def get_settings() -> Settings:
    return Settings()
