from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator


class Settings(BaseSettings):
    APP_NAME: str = "FactoryFlow ERP"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = Field(default="development", description="development | staging | production")
    DEBUG: bool = True

    @field_validator("DEBUG", mode="before")
    @classmethod
    def normalize_debug_value(cls, value: object) -> object:
        """Accept common deployment labels while retaining strict boolean settings."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"development", "dev", "debug"}:
                return True
            if normalized in {"production", "prod", "release", "staging"}:
                return False
        return value

    # Database Configuration (PostgreSQL 16 / Supabase Session Pooler / local fallback)
    DATABASE_URL: str = Field(
        default="postgresql+psycopg2://postgres:postgres@localhost:5432/factoryflow",
        description="PostgreSQL connection string. Supports Supabase Session Pooler IPv4 port 5432."
    )
    DB_ECHO_SQL: bool = False
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_PRE_PING: bool = True

    # Security
    SECRET_KEY: str = Field(
        default="factoryflow_cdi_winter_internship_secret_key_change_in_production_32bytes_min",
        description="Secret key for JWT generation"
    )
    JWT_SECRET_KEY: str = Field(
        default="factoryflow_cdi_winter_internship_secret_key_change_in_production_32bytes_min",
        description="Secret key for JWT generation (legacy alias)"
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 12  # 12 hours

    # Firebase Authentication
    FIREBASE_PROJECT_ID: str | None = Field(
        default=None,
        description="Firebase project ID from Firebase Console"
    )
    FIREBASE_SERVICE_ACCOUNT_JSON: str | None = Field(
        default=None,
        description="File path or raw JSON string of Firebase service account credentials"
    )

    # CORS
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "https://*.vercel.app",
        "*"
    ]

    # Tamil Nadu Factory Configuration
    COMPANY_NAME: str = "FactoryFlow Snacks Private Limited"
    COMPANY_STATE_CODE: str = "TN"
    COMPANY_GSTIN: str = "33AAAAA0000A1Z5"
    BOM_VARIANCE_TOLERANCE_PCT: float = 3.00

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
