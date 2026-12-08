from functools import lru_cache
import json
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = Field(min_length=1)
    DATABASE_URL: str = Field(min_length=1)
    ENVIRONMENT: Literal["development", "staging", "production", "test"]
    DEBUG: bool
    EMBEDDING_DIMENSIONS: int = Field(gt=0)

    DB_POOL_SIZE: int = Field(default=10, ge=1)
    DB_MAX_OVERFLOW: int = Field(default=20, ge=0)
    DB_POOL_TIMEOUT: int = Field(default=30, ge=1)
    DB_POOL_RECYCLE: int = Field(default=1800, ge=60)
    DB_ECHO: bool = False

    JWT_SECRET_KEY: str = Field(
        default="dev-only-insecure-jwt-secret-change-me",
        min_length=16,
    )
    JWT_REFRESH_SECRET_KEY: str = Field(
        default="dev-only-insecure-refresh-secret-change-me",
        min_length=16,
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, ge=1)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, ge=1)
    PASSWORD_RESET_EXPIRE_MINUTES: int = Field(default=15, ge=1)

    SMTP_HOST: str = ""
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_USE_TLS: bool = True

    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""
    CLOUDINARY_UPLOAD_FOLDER: str = "marketplace/products"

    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    AI_PROVIDER: Literal["gemini", "ollama"] = "gemini"
    AI_TIMEOUT_SECONDS: float = Field(default=15.0, gt=0)
    PRODUCT_EMBEDDING_DIMENSIONS: int = Field(default=768, gt=0)

    GEMINI_API_KEY: str = ""
    GEMINI_CHAT_MODEL: str = "gemini-2.5-flash"
    GEMINI_EMBEDDING_MODEL: str = "models/text-embedding-004"

    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_CHAT_MODEL: str = "llama3.2"
    OLLAMA_EMBEDDING_MODEL: str = "nomic-embed-text"

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Parse CORS_ORIGINS from a comma-separated string, JSON array, or list."""
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in stripped.split(",") if item.strip()]
        raise ValueError("CORS_ORIGINS must be a comma-separated string or JSON list.")

    @property
    def is_cloudinary_configured(self) -> bool:
        """Return True when all required Cloudinary credentials are present."""
        return bool(
            self.CLOUDINARY_CLOUD_NAME
            and self.CLOUDINARY_API_KEY
            and self.CLOUDINARY_API_SECRET
        )

    @property
    def is_smtp_configured(self) -> bool:
        """Return True when minimum required SMTP settings are present."""
        return bool(self.SMTP_HOST and self.SMTP_FROM_EMAIL)

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_async_postgres_url(cls, value: str) -> str:
        """Ensure DATABASE_URL uses asyncpg and normalize libpq sslmode to asyncpg ssl."""
        if value.startswith("postgres://"):
            value = value.replace("postgres://", "postgresql+asyncpg://", 1)
        elif value.startswith("postgresql://"):
            value = value.replace("postgresql://", "postgresql+asyncpg://", 1)
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use the asyncpg driver (postgresql+asyncpg://...)"
            )
        if "sslmode=" in value:
            value = value.replace("sslmode=", "ssl=")
        return value

    @field_validator("JWT_SECRET_KEY", "JWT_REFRESH_SECRET_KEY")
    @classmethod
    def validate_jwt_secret_in_production(cls, value: str, info: object) -> str:
        """Reject development fallback JWT secrets when running in production."""
        data = getattr(info, "data", {})
        if data.get("ENVIRONMENT") == "production" and value in {
            "dev-only-insecure-jwt-secret-change-me",
            "dev-only-insecure-refresh-secret-change-me",
        }:
            raise ValueError(
                "JWT_SECRET_KEY and JWT_REFRESH_SECRET_KEY must be set explicitly in production."
            )
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()  # type: ignore[call-arg]


settings = get_settings()

