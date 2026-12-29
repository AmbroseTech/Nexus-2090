from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_", env_file=".env", extra="ignore")

    env: Literal["development", "production", "test"] = "development"
    database_url: str = "postgresql+asyncpg://nexus:nexus@localhost:5432/nexus"
    data_dir: Path = Path("data")
    static_dir: Path | None = None
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Auth
    session_hours: int = 72
    cookie_secure: bool = False
    allow_registration: bool = True
    admin_email: str | None = None
    admin_password: SecretStr | None = None
    demo_enabled: bool = False
    demo_email: str = "demo@nexus2090.dev"
    # Google sign-in needs all three. public_url is the address people open, such as https://nexus.example.com.
    public_url: str | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    login_rate_per_minute: int = 10
    api_rate_per_minute: int = 600
    missions_per_hour: int = 20

    # Models
    ollama_url: str = "http://localhost:11434"
    default_model: str = "qwen2.5:3b"
    code_model: str = "qwen2.5-coder:7b"
    lightweight_model: str = "qwen2.5:3b"
    embed_model: str = "nomic-embed-text"
    model_timeout_s: float = 600
    model_concurrency: int = 2
    model_context: int = 8192
    openai_compatible_url: str | None = None
    openai_compatible_key: SecretStr | None = None
    openai_compatible_model: str | None = None

    # Research
    search_providers: list[str] = Field(default_factory=lambda: ["wikipedia", "hackernews", "github"])
    searxng_url: str | None = None
    http_user_agent: str = "NEXUS2090/1.0 (+https://github.com/AmbroseTech/Nexus-2090)"

    # Sandbox runner
    sandbox_url: str = "http://localhost:8090"
    sandbox_token: SecretStr = SecretStr("")

    # Engine limits
    max_parallel_tasks: int = 3
    max_active_missions: int = 2
    max_tasks_per_mission: int = 12
    max_steps_per_task: int = 8
    max_attempts: int = 3
    max_workers_per_agent: int = 2
    max_tokens_per_mission: int = 400_000
    max_mission_seconds: int = 3 * 3600
    backoff_base_s: float = 2.0
    backoff_max_s: float = 60.0
    verify_threshold: float = 0.6

    @property
    def google_enabled(self) -> bool:
        return bool(self.public_url and self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
