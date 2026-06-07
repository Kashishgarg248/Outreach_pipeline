"""
models/__init__.py
──────────────────
Typed domain models for the entire pipeline.

Design decisions
────────────────
• Pydantic v2 models are used for: validation on construction, JSON
  serialisation/deserialisation, and IDE autocomplete.
• Fields carry descriptions so auto-generated JSON-schema is self-documenting.
• Optional fields default to None rather than "" to distinguish "not found" from
  "empty string" — important when deciding whether to skip a contact.
• Enums for seniority/status prevent typo-driven bugs across stage boundaries.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


# ─────────────────────────────────────────────────────────────────────────────
# Enumerations
# ─────────────────────────────────────────────────────────────────────────────

class Seniority(str, Enum):
    C_SUITE = "c_suite"
    VP = "vp"
    DIRECTOR = "director"
    MANAGER = "manager"
    OTHER = "other"


class EmailStatus(str, Enum):
    VERIFIED = "verified"
    RISKY = "risky"
    INVALID = "invalid"
    UNKNOWN = "unknown"


class SendStatus(str, Enum):
    SENT = "sent"
    SKIPPED = "skipped"
    FAILED = "failed"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


# ─────────────────────────────────────────────────────────────────────────────
# Stage 1 — Company
# ─────────────────────────────────────────────────────────────────────────────

class Company(BaseModel):
    """A lookalike company returned by Ocean.io."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    domain: str = Field(..., description="Primary web domain, e.g. acme.com")
    name: str | None = Field(default=None, description="Company display name")
    industry: str | None = Field(default=None)
    employee_count: int | None = Field(default=None, ge=1)
    country: str | None = Field(default=None)
    description: str | None = Field(default=None)
    linkedin_url: str | None = Field(default=None)
    raw_data: dict[str, Any] = Field(
        default_factory=dict,
        description="Original API payload — kept for debugging",
        exclude=True,
    )

    @field_validator("domain")
    @classmethod
    def normalise_domain(cls, v: str) -> str:
        """Strip protocol/path, lowercase — Ocean may return full URLs."""
        v = v.lower().strip()
        for prefix in ("https://", "http://", "www."):
            if v.startswith(prefix):
                v = v[len(prefix):]
        return v.split("/")[0]  # drop any trailing path


# ─────────────────────────────────────────────────────────────────────────────
# Stage 2 — Contact
# ─────────────────────────────────────────────────────────────────────────────

class Contact(BaseModel):
    """A decision-maker surfaced by Prospeo."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    company_domain: str = Field(..., description="Parent company domain")
    company_name: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    full_name: str | None = None
    title: str | None = Field(default=None, description="Job title, e.g. 'VP of Engineering'")
    seniority: Seniority = Field(default=Seniority.OTHER)
    linkedin_url: str | None = Field(default=None, description="LinkedIn profile URL")
    raw_data: dict[str, Any] = Field(default_factory=dict, exclude=True)

    @model_validator(mode="after")
    def derive_full_name(self) -> "Contact":
        if not self.full_name and (self.first_name or self.last_name):
            parts = filter(None, [self.first_name, self.last_name])
            self.full_name = " ".join(parts)
        return self

    @property
    def display_name(self) -> str:
        return self.full_name or self.title or "there"


# ─────────────────────────────────────────────────────────────────────────────
# Stage 3 — Email result
# ─────────────────────────────────────────────────────────────────────────────

class EmailResult(BaseModel):
    """A verified work email resolved by Eazyreach."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    contact_id: str
    linkedin_url: str
    email: EmailStr | None = Field(default=None, description="Resolved work email address")
    status: EmailStatus = Field(default=EmailStatus.UNKNOWN)
    confidence_score: float | None = Field(default=None, ge=0.0, le=1.0)
    raw_data: dict[str, Any] = Field(default_factory=dict, exclude=True)

    @property
    def is_usable(self) -> bool:
        """Only VERIFIED (and high-confidence RISKY) emails should be sent."""
        return self.status == EmailStatus.VERIFIED and self.email is not None


# ─────────────────────────────────────────────────────────────────────────────
# Composite — enriched contact (stages 2+3 merged)
# ─────────────────────────────────────────────────────────────────────────────

class EnrichedContact(BaseModel):
    """Contact merged with its resolved email — the unit that reaches Brevo."""

    contact: Contact
    email_result: EmailResult

    @property
    def email(self) -> str:
        assert self.email_result.email is not None
        return str(self.email_result.email)

    @property
    def first_name(self) -> str:
        return self.contact.first_name or self.contact.display_name

    @property
    def company_name(self) -> str:
        return self.contact.company_name or self.contact.company_domain

    @property
    def title(self) -> str:
        return self.contact.title or ""


# ─────────────────────────────────────────────────────────────────────────────
# Stage 4 — Send record
# ─────────────────────────────────────────────────────────────────────────────

class SendRecord(BaseModel):
    """One email send attempt logged by the Brevo stage."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    enriched_contact_id: str
    recipient_email: str
    recipient_name: str
    subject: str
    status: SendStatus
    brevo_message_id: str | None = None
    error_message: str | None = None
    sent_at: datetime = Field(default_factory=datetime.utcnow)


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline summary
# ─────────────────────────────────────────────────────────────────────────────

class StageResult(BaseModel):
    """Execution metadata for a single pipeline stage."""

    stage_name: str
    status: StageStatus = StageStatus.PENDING
    items_in: int = 0
    items_out: int = 0
    errors: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_detail: str | None = None

    @property
    def duration_seconds(self) -> float | None:
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None


class CampaignSummary(BaseModel):
    """Top-level execution report written to disk after every run."""

    run_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    seed_domain: str
    started_at: datetime = Field(default_factory=datetime.utcnow)
    finished_at: datetime | None = None

    stage_results: list[StageResult] = Field(default_factory=list)

    companies_found: int = 0
    contacts_found: int = 0
    emails_resolved: int = 0
    emails_sent: int = 0
    emails_skipped: int = 0
    emails_failed: int = 0

    @property
    def success_rate(self) -> float:
        total = self.emails_sent + self.emails_failed
        return self.emails_sent / total if total else 0.0

    def model_dump_report(self) -> dict[str, Any]:
        """Human-readable dict for the terminal summary table."""
        return {
            "Run ID": self.run_id,
            "Seed Domain": self.seed_domain,
            "Companies Found": self.companies_found,
            "Contacts Found": self.contacts_found,
            "Emails Resolved": self.emails_resolved,
            "Emails Sent": self.emails_sent,
            "Emails Skipped": self.emails_skipped,
            "Emails Failed": self.emails_failed,
            "Success Rate": f"{self.success_rate:.0%}",
        }
