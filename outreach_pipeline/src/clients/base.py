"""
clients/base.py
───────────────
Abstract base client that all four API clients inherit from.

Responsibilities
────────────────
• One shared httpx.AsyncClient per service instance (connection pooling)
• Centralised response → exception mapping so each subclass never touches
  raw status codes
• Default timeout and retry configuration wired to Settings
• Context-manager support for clean lifecycle management
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx

from src.config import settings
from src.exceptions import (
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    ServerError,
    TimeoutError,
)
from src.utils.logging import get_logger

logger = get_logger("base_client")


class BaseAPIClient(ABC):
    """
    Shared foundation for Ocean.io, Prospeo, Eazyreach, and Brevo clients.

    Subclass contract
    -----------------
    • Set `base_url` and `service_name` as class attributes.
    • Call `super().__init__(api_key)` from your __init__.
    • Use `self._get / self._post` — they handle auth headers,
      timeouts, and map HTTP errors to typed exceptions.
    """

    base_url: str = ""
    service_name: str = "api"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._client: httpx.AsyncClient | None = None

    # ── Lifecycle ─────────────────────────────────────────────────────────

    async def __aenter__(self) -> "BaseAPIClient":
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(settings.request_timeout_seconds),
            headers=self._auth_headers(),
        )
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    # ── Authentication hook (override in subclass if needed) ─────────────

    @abstractmethod
    def _auth_headers(self) -> dict[str, str]:
        """Return the authentication headers for this service."""

    # ── Low-level HTTP helpers ────────────────────────────────────────────

    async def _get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Perform GET request and return parsed JSON."""
        assert self._client, "Client must be used as an async context manager"
        try:
            response = await self._client.get(path, params=params)
            return self._handle_response(response)
        except httpx.TimeoutException as exc:
            raise TimeoutError(
                f"{self.service_name} request timed out: {path}"
            ) from exc

    async def _post(
        self,
        path: str,
        json: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Perform POST request and return parsed JSON."""
        assert self._client, "Client must be used as an async context manager"
        try:
            response = await self._client.post(path, json=json, data=data)
            return self._handle_response(response)
        except httpx.TimeoutException as exc:
            raise TimeoutError(
                f"{self.service_name} request timed out: {path}"
            ) from exc

    def _handle_response(self, response: httpx.Response) -> dict[str, Any]:
        """
        Map HTTP status codes to typed exceptions.

        200–299 → return parsed JSON
        401/403 → AuthenticationError
        404     → NotFoundError
        429     → RateLimitError (with Retry-After if present)
        5xx     → ServerError (retryable)
        other   → generic APIError from the subclass family
        """
        logger.debug(
            "HTTP response",
            service=self.service_name,
            status=response.status_code,
            url=str(response.url),
        )

        if response.is_success:
            try:
                return response.json()
            except Exception:
                # Some endpoints return 200 with empty body
                return {}

        status = response.status_code

        if status in (401, 403):
            raise AuthenticationError(
                f"{self.service_name}: invalid API key or forbidden",
                status_code=status,
            )

        if status == 404:
            raise NotFoundError(
                f"{self.service_name}: resource not found — {response.url}",
                status_code=404,
            )

        if status == 429:
            retry_after = response.headers.get("Retry-After")
            raise RateLimitError(
                f"{self.service_name}: rate limit exceeded",
                retry_after_seconds=float(retry_after) if retry_after else None,
            )

        if status >= 500:
            raise ServerError(
                f"{self.service_name}: server error {status} — {response.text[:200]}",
                status_code=status,
            )

        # Catch-all for unexpected 4xx
        raise self._make_client_error(
            f"{self.service_name}: unexpected status {status} — {response.text[:200]}",
            status_code=status,
        )

    @abstractmethod
    def _make_client_error(self, message: str, status_code: int) -> Exception:
        """Return the service-specific exception class for unexpected errors."""
