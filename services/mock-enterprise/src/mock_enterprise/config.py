from datetime import date

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment: MOCK_DATABASE_URL, APP_TODAY, MOCK_LATENCY_MS_MIN/MAX, MOCK_FAULT_RATE, MOCK_PUBLIC_URL."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    mock_database_url: str = "sqlite+aiosqlite:///./mock_enterprise.db"
    app_today: date | None = None
    mock_latency_ms_min: int = 50
    mock_latency_ms_max: int = 120
    mock_fault_rate: float = 0.0
    mock_public_url: str = "http://localhost:8100"
