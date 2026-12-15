from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Runtime configuration, read from environment variables or backend/.env."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # OpenAI-compatible model endpoint
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.2
    llm_timeout_seconds: float = 90.0
    llm_max_steps: int = 10

    # Application
    data_path: Path = PROJECT_ROOT / "bonheur-mondial-2019-2025_clean.csv"
    artifacts_dir: Path = BACKEND_DIR / "artifacts"
    database_path: Path | None = None
    max_history_messages: int = 12
    chart_timeout_seconds: float = 20.0
    # Interval between SSE keep-alive comments (": ping") while the model is thinking.
    # Must stay well below the 30 s idle timeout of the Next.js rewrite proxy.
    sse_heartbeat_seconds: float = 10.0
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def db_path(self) -> Path:
        return self.database_path or (self.artifacts_dir / "app.sqlite3")

    @property
    def datasets_dir(self) -> Path:
        return self.artifacts_dir / "datasets"

    @property
    def model_configured(self) -> bool:
        return bool(self.openai_api_key.strip() and self.openai_model.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def ensure_directories(self) -> None:
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.datasets_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)


settings = Settings()
