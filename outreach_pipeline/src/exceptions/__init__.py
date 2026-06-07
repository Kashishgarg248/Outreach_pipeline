"""
exceptions/__init__.py
──────────────────────
Structured exception hierarchy for the outreach pipeline.

Design rationale
────────────────
• Every stage raises a *specific* exception rather than a bare RuntimeError so
  the orchestrator can decide whether to abort, skip, or retry per stage.
• All pipeline exceptions inherit from PipelineError so callers can catch the
  entire family with one clause when needed.
• HTTP / auth exceptions carry the HTTP status code for structured logging.
"""
from __future__ import annotations


# ── Root ──────────────────────────────────────────────────────────────────────

class PipelineError(Exception):
    """Base class for all outreach-pipeline errors."""


# ── Configuration ─────────────────────────────────────────────────────────────

class ConfigurationError(PipelineError):
    """Raised when required configuration (API keys, env vars) is missing or invalid."""


# ── API / HTTP layer ───────────────────────────────────────────────────────────

class APIError(PipelineError):
    """Base class for external-API errors."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    def __str__(self) -> str:
        suffix = f" (HTTP {self.status_code})" if self.status_code else ""
        return f"{super().__str__()}{suffix}"


class AuthenticationError(APIError):
    """Raised when an API key is rejected (HTTP 401 / 403)."""


class RateLimitError(APIError):
    """Raised when the service returns HTTP 429; the retry handler inspects this."""

    def __init__(
        self,
        message: str,
        retry_after_seconds: float | None = None,
        status_code: int = 429,
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.retry_after_seconds = retry_after_seconds


class NotFoundError(APIError):
    """Raised when a resource is not found (HTTP 404)."""


class ServerError(APIError):
    """Raised on 5xx responses; these are retried."""


class TimeoutError(APIError):  # noqa: A001  (shadows built-in, acceptable here)
    """Raised when an API call exceeds the configured timeout."""


# ── Stage-specific ────────────────────────────────────────────────────────────

class OceanError(APIError):
    """Errors originating from the Ocean.io client."""


class ProspeoError(APIError):
    """Errors originating from the Prospeo client."""


class EazyreachError(APIError):
    """Errors originating from the Eazyreach client."""


class BrevoError(APIError):
    """Errors originating from the Brevo client."""


# ── Workflow ──────────────────────────────────────────────────────────────────

class StageError(PipelineError):
    """Wraps an APIError with stage context so the orchestrator can log it cleanly."""

    def __init__(self, stage_name: str, cause: Exception) -> None:
        super().__init__(f"Stage '{stage_name}' failed: {cause}")
        self.stage_name = stage_name
        self.cause = cause


class ValidationError(PipelineError):
    """Raised when a data model fails validation (e.g. malformed email address)."""


class AbortedByUser(PipelineError):
    """Raised when the user declines the safety checkpoint confirmation."""
