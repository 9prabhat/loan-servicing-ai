"""Settings from the environment. API keys live only here, never in the database or the browser."""

from __future__ import annotations

from datetime import date
from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./core.db"
    mock_enterprise_url: str = "http://localhost:8100"
    app_today: date | None = None
    secret_key: str = "dev-only-secret-change-me"
    admin_username: str = "admin"
    admin_password: str = "admin123"
    public_base_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:5173,http://localhost:5174"

    # LLM: the admin chooses per channel among providers whose credentials are present.
    llm_provider: str | None = None          # default when admin has not chosen; falls back to stub without keys
    llm_model: str | None = None
    anthropic_api_key: str | None = None
    anthropic_models: str = "claude-opus-5-5,claude-sonnet-5-5,claude-haiku-5-5"
    openai_api_key: str | None = None
    openai_models: str = "gpt-4o-mini"        # conversation turns: gpt-4o-mini only
    gemini_api_key: str | None = Field(default=None, validation_alias=AliasChoices("gemini_api_key", "google_api_key"))
    gemini_models: str = "gemini-2.5-flash"
    # Reasoning tasks (insights over a finished conversation) run on DeepSeek.
    deepseek_api_key: str | None = None
    deepseek_models: str = "deepseek-flash"
    reasoning_provider: str = "deepseek"
    reasoning_model: str = "deepseek-flash"
    reasoning_effort: str = "high"
    aws_region: str | None = None
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    bedrock_models: str = "anthropic.claude-opus-5-5,anthropic.claude-sonnet-5-5"
    llm_first_token_timeout_s: float = 4.0

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = False
    smtp_from: str = "Loan Services <no-reply@lender.example>"

    voice_agent_url: str | None = None

    telemetry_enabled: bool = True
    jobs_enabled: bool = True
    insights_quiet_minutes: int = 10
    integration_timeout_s: float = 2.0

    def origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
