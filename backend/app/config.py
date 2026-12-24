"""Environment-driven application configuration with fail-fast secret validation."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_DATA_DIR = _REPO_ROOT / "data"

_DISALLOWED_JWT_SECRETS = frozenset(
    {
        "",
        "change-me",
        "changeme",
        "secret",
        "local-dev-only-change-me",
        "replace-with-a-long-random-secret",
        "your-secret-key",
    }
)
_MIN_JWT_SECRET_BYTES = 32


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "production"] = "development"

    database_url: str = Field(
        default="postgresql+psycopg://twiggy:twiggy_local_dev@localhost:5432/twiggy",
        min_length=1,
    )
    test_database_url: str = Field(
        default="postgresql+psycopg://twiggy:twiggy_local_dev@localhost:5432/twiggy_test",
        min_length=1,
    )

    jwt_secret: str | None = Field(default=None)
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_expire_minutes: int = Field(default=60, ge=5, le=1440)

    enable_eval_token: bool = True

    confirmation_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    high_value_threshold_paise: int = Field(default=200_000, gt=0)

    # Approved Phase 1 decision: default ₹0 tax and ₹0 delivery fee, configurable via env.
    tax_rate_bps: int = Field(default=0, ge=0, le=5000)
    delivery_fee_paise: int = Field(default=0, ge=0, le=100_000)

    cors_origins: str = "http://localhost:5173"
    mcp_http_path: str = "/mcp"
    data_dir: Path = _DEFAULT_DATA_DIR

    # Server-side agent proxy (OpenAI). The API key never leaves the backend.
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_timeout_seconds: float = 60.0
    agent_mcp_url: str = "http://127.0.0.1:8001/mcp"
    agent_max_tool_rounds: int = Field(default=8, ge=1, le=20)
    agent_history_limit: int = Field(default=30, ge=4, le=100)

    @field_validator("mcp_http_path")
    @classmethod
    def _validate_mcp_path(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith("/"):
            raise ValueError("MCP_HTTP_PATH must start with '/'.")
        return cleaned

    @model_validator(mode="after")
    def _validate_secrets_and_env(self) -> Settings:
        raw_secret = (self.jwt_secret or "").strip()

        if self.app_env == "test":
            # Tests may omit JWT_SECRET and receive a strong ephemeral per-process secret.
            if not raw_secret:
                self.jwt_secret = secrets.token_urlsafe(48)
            elif raw_secret.lower() in _DISALLOWED_JWT_SECRETS or len(raw_secret.encode("utf-8")) < _MIN_JWT_SECRET_BYTES:
                raise ValueError(
                    f"JWT_SECRET must be at least {_MIN_JWT_SECRET_BYTES} bytes and not a placeholder value."
                )
            return self

        # Non-test environments (development & production) MUST provide a strong secret explicitly.
        if not raw_secret:
            raise ValueError(
                "JWT_SECRET environment variable is required outside APP_ENV=test. "
                "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        if raw_secret.lower() in _DISALLOWED_JWT_SECRETS:
            raise ValueError("JWT_SECRET must not use a placeholder or default value.")
        if len(raw_secret.encode("utf-8")) < _MIN_JWT_SECRET_BYTES:
            raise ValueError(f"JWT_SECRET must be at least {_MIN_JWT_SECRET_BYTES} bytes long.")

        if self.app_env == "production" and self.enable_eval_token:
            raise ValueError("ENABLE_EVAL_TOKEN must be false when APP_ENV=production.")

        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def compute_tax_paise(self, subtotal_paise: int) -> int:
        if subtotal_paise < 0:
            raise ValueError("subtotal_paise must be non-negative.")
        return (subtotal_paise * self.tax_rate_bps + 5000) // 10_000

    def compute_order_totals(self, subtotal_paise: int) -> tuple[int, int, int]:
        """Returns (tax_paise, delivery_fee_paise, total_paise) using integer paise math."""
        tax_paise = self.compute_tax_paise(subtotal_paise)
        delivery_fee_paise = self.delivery_fee_paise if subtotal_paise > 0 else 0
        total_paise = subtotal_paise + tax_paise + delivery_fee_paise
        return tax_paise, delivery_fee_paise, total_paise

    def requires_high_value_confirm(self, total_paise: int) -> bool:
        """True strictly when total exceeds threshold (default ₹2,000.00 = 200,000 paise)."""
        return total_paise > self.high_value_threshold_paise


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
