"""Application settings powered by pydantic-settings."""
from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    app_name: str = "OpenPipe"
    debug: bool = False
    openpipe_data_dir: str = "./data"

    # Default SQLite database; set to postgresql://... for Postgres
    database_url: str = "sqlite:///./data/openpipe.db"
    database_async_url: str = ""

    cors_origins: List[str] = []  # Studio is same-origin behind Nginx; add origins only for custom setups

    # Fail-closed by default: /v1/* requires a valid Bearer API key even when 0 keys exist.
    allow_open_api_without_keys: bool = False

    # Admin Studio authentication & encryption secrets
    # Set OPENPIPE_ADMIN_PASSWORD in env for headless/repeatable deploys,
    # or leave empty to create the admin password on first visit in the UI.
    openpipe_admin_password: str = ""
    openpipe_admin_token: str = ""
    openpipe_secret_key: str = ""
    openpipe_encryption_key: str = ""
    admin_session_ttl_hours: int = 24

    # SSRF protection: block private/loopback/metadata IPs on outbound requests by default.
    # Set OPENPIPE_ALLOW_PRIVATE_URLS=true only if connecting to local Ollama/vLLM on LAN/host.
    openpipe_allow_private_urls: bool = False

    # Persisted Studio chat history bound per session (oldest messages are trimmed on save).
    max_messages_per_session: int = 2000

    # Reverse proxies whose X-Real-IP / X-Forwarded-Proto headers are trusted (comma-separated IPs/CIDRs).
    # Backend port 8000 is internal-only in Docker, so the bundled Nginx peer is a private Docker IP.
    # Narrow this list to your actual proxy address(es) when deploying outside the bundled compose stack.
    trusted_proxies: str = Field(
        default="127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,testclient",
        validation_alias=AliasChoices("TRUSTED_PROXIES", "OPENPIPE_TRUSTED_PROXIES"),
    )

    # Rate limits (requests per minute)
    rate_limit_chat_per_min: int = 60
    rate_limit_models_per_min: int = 120
    rate_limit_auth_per_min: int = 10

    # Input / upload caps
    max_upload_bytes: int = 25 * 1024 * 1024  # 25 MB (documents & audio uploads)
    max_chat_body_bytes: int = 15 * 1024 * 1024  # 15 MB (supports base64 input_audio in /v1/chat/completions)
    max_chat_messages: int = 200

    # Keep only the most recent N persisted pipeline run traces (prevents unbounded DB growth)
    max_stored_runs: int = 5000

    # Max concurrent pipeline runs & trace buffer size
    max_concurrent_pipelines: int = 32
    trace_ring_buffer_size: int = 200

    def resolved_async_database_url(self) -> str:
        if self.database_async_url:
            return self.database_async_url
        url = self.database_url
        if url.startswith("sqlite:///"):
            return url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
        if url.startswith("sqlite://"):
            return url.replace("sqlite://", "sqlite+aiosqlite://", 1)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+asyncpg://", 1)
        return url

    def ensure_data_dir(self) -> Path:
        p = Path(self.openpipe_data_dir)
        p.mkdir(parents=True, exist_ok=True)
        # Ensure parent directory of sqlite file exists too
        if self.database_url.startswith("sqlite:///"):
            raw_path = self.database_url[len("sqlite:///"):]
            if raw_path and raw_path != ":memory:":
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
