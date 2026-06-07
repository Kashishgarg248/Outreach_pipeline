"""
config/settings.py
──────────────────
Single source of truth for all runtime configuration.
Uses pydantic-settings to:
  • Load values from the .env file
  • Type-coerce and validate on startup (fail fast before any API call)
  • Provide IDE-friendly autocomplete via typed fields
"""
from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application-wide settings loaded from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Stage 1: Ocean.io ──────────────────────────────────────────────
    ocean_api_key: str = Field(..., description="Ocean.io API key")
    ocean_base_url: str = Field(
        default="https://api.ocean.io",
        description="Ocean.io base URL",
    )
    ocean_lookalike_limit: Annotated[int, Field(ge=1, le=100)] = Field(
        default=20,
        description="Max lookalike companies to retrieve per seed",
    )

    # ── Stage 2: Prospeo ──────────────────────────────────────────────
    prospeo_api_key: str = Field(..., description="Prospeo API key")
    prospeo_base_url: str = Field(
        default="https://api.prospeo.io",
        description="Prospeo base URL",
    )
    prospeo_contacts_per_company: Annotated[int, Field(ge=1, le=20)] = Field(
        default=5,
        description="Max contacts to surface per company",
    )

    # ── Stage 3: Eazyreach ────────────────────────────────────────────
    eazyreach_api_key: str = Field(..., description="Eazyreach API key")
    eazyreach_base_url: str = Field(
        default="https://app.eazyreach.app/api",
        description="Eazyreach base URL",
    )

    # ── Stage 4: Brevo ────────────────────────────────────────────────
    brevo_api_key: str = Field(..., description="Brevo API key")
    brevo_base_url: str = Field(
        default="https://api.brevo.com/v3",
        description="Brevo API base URL",
    )
    brevo_sender_email: str = Field(..., description="From-address for outreach emails")
    brevo_sender_name: str = Field(..., description="From-name for outreach emails")

    # ── Pipeline behaviour ────────────────────────────────────────────
    log_level: str = Field(default="INFO")
    log_file: Path = Field(default=Path("logs/pipeline.log"))
    max_retries: Annotated[int, Field(ge=0, le=10)] = Field(default=3)
    retry_backoff_multiplier: float = Field(default=2.0)
    request_timeout_seconds: Annotated[int, Field(ge=5, le=120)] = Field(default=30)
    pipeline_results_dir: Path = Field(default=Path("results"))

    # ── Validators ────────────────────────────────────────────────────
    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = v.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {allowed}")
        return upper

    @field_validator("brevo_sender_email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError(f"brevo_sender_email does not look like a valid address: {v}")
        return v

    def ensure_dirs(self) -> None:
        """Create log and results directories if they don't exist yet."""
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        self.pipeline_results_dir.mkdir(parents=True, exist_ok=True)


# ── Module-level singleton ─────────────────────────────────────────────────
# Import this object everywhere; never instantiate Settings() directly.
settings = Settings()  # type: ignore[call-arg]
