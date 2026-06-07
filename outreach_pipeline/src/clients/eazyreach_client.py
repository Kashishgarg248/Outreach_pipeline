"""
clients/eazyreach_client.py
───────────────────────────
Eazyreach API client — Stage 3: resolve LinkedIn URLs → verified work emails.

API reference: https://eazyreach.app (check dashboard for current docs)

Key decisions
─────────────
• Eazyreach is credit-based; we never call it for contacts without a
  LinkedIn URL (free check before spending credits).
• We treat "risky" emails as unusable by default; only "verified" status
  proceeds to Brevo.  Change EmailResult.is_usable() to relax this.
• Batch endpoint used where available to minimise HTTP round-trips.
"""
from __future__ import annotations

import asyncio
from typing import Any

from src.clients.base import BaseAPIClient
from src.config import settings
from src.exceptions import EazyreachError
from src.models import Contact, EmailResult, EmailStatus
from src.utils.logging import get_logger
from src.utils.retry import with_retry

logger = get_logger("eazyreach_client")

# Map Eazyreach status strings → our enum
_STATUS_MAP: dict[str, EmailStatus] = {
    "valid": EmailStatus.VERIFIED,
    "verified": EmailStatus.VERIFIED,
    "risky": EmailStatus.RISKY,
    "invalid": EmailStatus.INVALID,
    "unknown": EmailStatus.UNKNOWN,
    "not_found": EmailStatus.UNKNOWN,
}

# Concurrency cap — respect Eazyreach's per-second rate limit
_MAX_CONCURRENT = 3


class EazyreachClient(BaseAPIClient):
    """Resolves LinkedIn profile URLs into verified work email addresses."""

    base_url = settings.eazyreach_base_url
    service_name = "eazyreach"

    def __init__(self, api_key: str = settings.eazyreach_api_key) -> None:
        super().__init__(api_key)

    # ── Auth ──────────────────────────────────────────────────────────────

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    def _make_client_error(self, message: str, status_code: int) -> Exception:
        return EazyreachError(message, status_code=status_code)

    # ── Public API ────────────────────────────────────────────────────────

    async def resolve_emails(self, contacts: list[Contact]) -> list[EmailResult]:
        """
        Resolve emails for all contacts that have a LinkedIn URL.

        Contacts without a LinkedIn URL produce an UNKNOWN result without
        spending any credits.
        """
        results: list[EmailResult] = []
        sem = asyncio.Semaphore(_MAX_CONCURRENT)

        async def resolve_one(contact: Contact) -> EmailResult:
            if not contact.linkedin_url:
                logger.debug(
                    "Skipping contact — no LinkedIn URL",
                    contact_id=contact.id,
                )
                return EmailResult(
                    contact_id=contact.id,
                    linkedin_url="",
                    status=EmailStatus.UNKNOWN,
                )
            async with sem:
                return await self._resolve_single(contact)

        tasks = [resolve_one(c) for c in contacts]
        results = await asyncio.gather(*tasks, return_exceptions=False)
        return list(results)

    @with_retry(max_attempts=settings.max_retries)
    async def _resolve_single(self, contact: Contact) -> EmailResult:
        """
        Call Eazyreach for one LinkedIn URL.

        Eazyreach /email-finder endpoint:
          POST body: {"linkedin_url": "https://linkedin.com/in/..."}
          Response: {"email": "...", "status": "valid", "confidence": 0.95}
        """
        logger.debug("Resolving email", linkedin_url=contact.linkedin_url)

        payload = {"linkedin_url": contact.linkedin_url}
        data = await self._post("/email-finder", json=payload)

        return self._parse_result(contact.id, contact.linkedin_url or "", data)

    # ── Parsing ───────────────────────────────────────────────────────────

    @staticmethod
    def _parse_result(
        contact_id: str,
        linkedin_url: str,
        raw: dict[str, Any],
    ) -> EmailResult:
        status_raw = (raw.get("status") or raw.get("email_status") or "unknown").lower()
        status = _STATUS_MAP.get(status_raw, EmailStatus.UNKNOWN)

        email = raw.get("email") or raw.get("email_address")
        confidence = raw.get("confidence") or raw.get("confidence_score")

        return EmailResult(
            contact_id=contact_id,
            linkedin_url=linkedin_url,
            email=email,
            status=status,
            confidence_score=float(confidence) if confidence is not None else None,
            raw_data=raw,
        )
