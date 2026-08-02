from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from permissions.enums import PermissionLevel


class LLMProvider(str, Enum):
    OPENAI = "openai"
    AZURE_OPENAI = "azure_openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    OPENROUTER = "openrouter"


class Settings(BaseSettings):
    """Centralized, typed configuration. Never hardcode values elsewhere -
    add a field here and read it from `settings` instead."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "Eva"
    environment: str = "development"
    debug: bool = True

    # LLM providers
    llm_provider: LLMProvider = LLMProvider.ANTHROPIC
    llm_model: str = "claude-sonnet-5"
    openai_api_key: str | None = None
    azure_openai_api_key: str | None = None
    azure_openai_endpoint: str | None = None
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    openrouter_api_key: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # Search tool provider (Tavily - real web search, unlike DuckDuckGo's keyless
    # Instant Answer API, which only covers encyclopedic/factual lookups)
    tavily_api_key: str | None = None

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/eva.db"
    db_echo: bool = False

    # Logging
    log_level: str = "INFO"
    log_dir: Path = Path("logs")
    log_json: bool = False
    log_max_bytes: int = 10_000_000
    log_backup_count: int = 5

    # Paths
    data_dir: Path = Path("data")

    # Permissions
    default_permission_level: PermissionLevel = PermissionLevel.ASK_BEFORE_WRITE

    # Feature flags
    enable_voice: bool = False
    enable_vision: bool = False


settings = Settings()
