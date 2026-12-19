from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", Path(".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "Autonomous Business Decision Agent"
    mock_llm: bool = False
    data_dir: Path = ROOT_DIR / "data"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"

    llm_provider: str = "azure"
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_api_version: str = "2025-04-01-preview"
    azure_openai_deployment_name: str = ""
    azure_openai_model: str = ""
    azure_openai_api_style: Literal["completions", "responses"] = "responses"
    azure_openai_temperature: float | None = 1.0
    azure_openai_max_completion_tokens: int = 4000
    azure_openai_timeout_seconds: float = 120.0
    azure_openai_tool_deployment_name: str = ""

    llm_deployment: str = ""
    llm_api_style: str = ""
    llm_max_retries: int = 2
    llm_retry_backoff_seconds: float = 0.4
    azure_openai_input_usd_per_1m_tokens: float | None = None
    azure_openai_output_usd_per_1m_tokens: float | None = None
    llm_chunk_chars: int = 3500
    llm_chunk_overlap_chars: int = 250
    extraction_mode: Literal["auto", "llm", "deterministic"] = "auto"
    extraction_timeout_seconds: int = 180
    analysis_mode: Literal["auto", "llm", "deterministic"] = "auto"
    analysis_timeout_seconds: int = 180

    crewai_verbose: bool = True
    crewai_max_iter: int = 12
    crewai_max_execution_seconds: int = 300
    tool_timeout_seconds: int = 45
    max_tool_calls: int = 24

    max_upload_mb: int = 15
    allowed_extensions: str = ".pdf,.docx,.xlsx"

    admin_username: str = ""
    admin_password: str = ""
    auth_secret_key: str = ""
    session_ttl_seconds: int = 28800
    login_max_attempts: int = 5
    login_lockout_seconds: int = 900

    @field_validator("data_dir", mode="before")
    @classmethod
    def _parse_data_dir(cls, value: object) -> Path:
        if value in (None, ""):
            return ROOT_DIR / "data"
        path = Path(str(value))
        if not path.is_absolute():
            path = ROOT_DIR / path
        return path

    @field_validator("azure_openai_deployment_name", mode="before")
    @classmethod
    def _deployment_alias(cls, value: object, info) -> object:
        return value

    @property
    def cookie_secure(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def allowed_extension_list(self) -> list[str]:
        return [item.strip().lower() for item in self.allowed_extensions.split(",") if item.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def deployment_name(self) -> str:
        return self.azure_openai_deployment_name or self.llm_deployment

    @property
    def tool_deployment_name(self) -> str:
        return self.azure_openai_tool_deployment_name or self.deployment_name

    @property
    def api_style(self) -> str:
        return self.azure_openai_api_style or self.llm_api_style or "responses"

    def missing_azure_fields(self) -> list[str]:
        missing: list[str] = []
        if not self.azure_openai_endpoint:
            missing.append("AZURE_OPENAI_ENDPOINT")
        if not self.azure_openai_api_key:
            missing.append("AZURE_OPENAI_API_KEY")
        if not self.deployment_name:
            missing.append("AZURE_OPENAI_DEPLOYMENT_NAME")
        if not self.azure_openai_api_version:
            missing.append("AZURE_OPENAI_API_VERSION")
        return missing


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if not settings.azure_openai_deployment_name and settings.llm_deployment:
        settings.azure_openai_deployment_name = settings.llm_deployment
    if settings.llm_api_style in {"completions", "responses"} and not settings.azure_openai_api_style:
        settings.azure_openai_api_style = settings.llm_api_style  # type: ignore[assignment]
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "evaluations").mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "task_definitions").mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "task_executions").mkdir(parents=True, exist_ok=True)
    return settings
