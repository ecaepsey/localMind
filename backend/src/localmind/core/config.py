import os
import sys
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SYSTEM_PROMPT = (
    "You are LocalMind, a helpful AI assistant running privately on this company's own "
    "infrastructure. Answer clearly and concisely. If you are not sure about something, say so."
)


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

    default_model: str = "qwen3:1.7b"
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    # Total tokens passed to the model (prompt + response); sent to Ollama as num_ctx.
    context_window: int = Field(default=4096, ge=512)
    max_response_tokens: int = Field(default=1024, ge=16)
    enable_thinking: bool = False

    # Directory with the compiled frontend. Defaults to the package's bundled `static/`.
    static_dir: Path | None = None
    # Directory for the database and other persistent data. Defaults to the OS user data folder.
    data_dir: Path | None = None

    def resolved_data_dir(self) -> Path:
        return self.data_dir or default_data_dir()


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
