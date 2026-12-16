"""Application Configuration Module.

Uses Pydantic Settings for strongly-typed, environment-driven configuration.
"""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Core application settings validated at runtime."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application details
    PROJECT_NAME: str = "Cortexa API"
    PROJECT_VERSION: str = "0.1.0"
    ENVIRONMENT: str = Field(
        default="development",
        description="Current environment: development, staging, production, testing",
    )
    DEBUG: bool = Field(default=False, description="Enable debug mode")
    LOG_LEVEL: str = Field(
        default="INFO", description="Log level: DEBUG, INFO, WARNING, ERROR, CRITICAL"
    )

    # API Server configuration
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    API_V1_PREFIX: str = "/api/v1"

    # Security & JWT configuration
    JWT_SECRET_KEY: str = Field(
        default="cortexa_dev_super_secret_jwt_key_change_in_production_32bytes",
        description="Secret key for signing JWT tokens",
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours

    # CORS configuration
    ALLOWED_ORIGINS: list[str] | str = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # PostgreSQL Database configuration
    POSTGRES_USER: str = "cortexa"
    POSTGRES_PASSWORD: str = "cortexa_secret_dev"
    POSTGRES_DB: str = "cortexa_db"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://cortexa:cortexa_secret_dev@localhost:5432/cortexa_db",
        description="Async SQLAlchemy database connection URI",
    )
    DATABASE_SYNC_URL: str = Field(
        default="postgresql+psycopg2://cortexa:cortexa_secret_dev@localhost:5432/cortexa_db",
        description="Synchronous database connection URI for migrations and sync utilities",
    )

    # Redis configuration
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_PASSWORD: str = ""
    REDIS_URL: str = Field(
        default="redis://localhost:6379/0",
        description="Redis connection URI",
    )

    # Agent runtime (Iteration 4)
    TASK_EXECUTION_MODE: str = Field(
        default="inline",
        description="'inline' runs agent tasks in the API process after the request; "
        "'worker' leaves them for the dedicated worker process (python -m app.worker); "
        "'manual' never dispatches (tests drive a TaskRunner directly)",
    )
    TASK_DEFAULT_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=10)
    TASK_TIMEOUT_SECONDS: float = Field(default=120.0, gt=0)
    TASK_RETRY_BASE_SECONDS: float = Field(default=5.0, ge=0)
    TASK_STALE_AFTER_SECONDS: float = Field(
        default=600.0,
        gt=0,
        description="RUNNING tasks without a heartbeat for this long are requeued",
    )
    WORKER_POLL_SECONDS: float = Field(default=2.0, gt=0)

    # Language model (Iteration 5)
    LLM_PROVIDER: str = Field(
        default="auto",
        description="'anthropic', 'groq', 'heuristic', or 'auto' (Anthropic credentials, "
        "then a Groq key, else heuristics)",
    )
    LLM_MODEL: str = Field(default="claude-opus-5-5", description="Claude model ID")
    LLM_EFFORT: str = Field(default="medium", description="low | medium | high | xhigh | max")
    LLM_MAX_TOKENS: int = Field(default=16000, ge=256)
    ANTHROPIC_API_KEY: str = Field(default="", description="Optional; the SDK also reads profiles")
    GROQ_API_KEY: str = Field(default="", description="Enables the Groq provider")
    GROQ_MODEL: str = Field(default="openai/gpt-oss-120b", description="Groq model ID")

    # Knowledge / RAG (Iteration 6)
    EMBEDDING_DIM: int = Field(default=384, description="Must match the knowledge_chunks column")
    RAG_TOP_K: int = Field(default=5, ge=1, le=20)
    RAG_MIN_SCORE: float = Field(default=0.08, ge=0, le=1)

    # Integrations (Iteration 7)
    PUBLIC_API_URL: str = Field(
        default="http://localhost:8000", description="Base URL shown for inbound webhooks"
    )
    # MCP server (Iteration 8)
    MCP_ENABLED: bool = Field(default=True, description="Serve the MCP endpoint at /mcp")
    INBOUND_SIGNATURE_TOLERANCE_SECONDS: int = Field(default=300, ge=30)
    OUTBOUND_HTTP_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0)

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_allowed_origins(cls, value: str | list[str]) -> list[str]:
        """Convert comma-separated origin strings into a list if necessary."""
        if isinstance(value, str):
            # Check if it is a JSON array or comma-delimited string
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                import json

                try:
                    parsed = json.loads(value)
                    if isinstance(parsed, list):
                        return [str(item) for item in parsed]
                except Exception:
                    pass
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return list(value)

    @property
    def is_production(self) -> bool:
        """Check if application is running in production mode."""
        return self.ENVIRONMENT.lower() == "production"

    @property
    def is_testing(self) -> bool:
        """Check if application is running in test mode."""
        return self.ENVIRONMENT.lower() == "testing"


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance to prevent redundant environment parsing."""
    return Settings()
