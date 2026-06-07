"""
clients/brevo_client.py
───────────────────────
Brevo (formerly Sendinblue) API client — Stage 4: send personalized outreach.

API reference: https://developers.brevo.com/reference

Key decisions
─────────────
• We send transactional emails one-at-a-time (not campaigns) so each message
  is fully personalised and we get per-message delivery receipts.
• The client never decides *what* to send — that responsibility lives in
  services/email_service.py (template rendering).
• Dry-run mode (skip_send=True) lets us validate without firing real emails —
  used by the safety checkpoint preview.
"""
from __future__ import annotations

from typing import Any

from src.clients.base import BaseAPIClient
from src.config import settings
from src.exceptions import BrevoError
from src.utils.logging import get_logger
from src.utils.retry import with_retry

logger = get_logger("brevo_client")


class BrevoClient(BaseAPIClient):
    """Sends personalised outreach emails via the Brevo transactional API."""

    base_url = settings.brevo_base_url
    service_name = "brevo"

    def __init__(self, api_key: str = settings.brevo_api_key) -> None:
        super().__init__(api_key)

    # ── Auth ──────────────────────────────────────────────────────────────

    def _auth_headers(self) -> dict[str, str]:
        return {"api-key": self._api_key}

    def _make_client_error(self, message: str, status_code: int) -> Exception:
        return BrevoError(message, status_code=status_code)

    # ── Public API ────────────────────────────────────────────────────────

    @with_retry(max_attempts=settings.max_retries)
    async def send_email(
        self,
        *,
        to_email: str,
        to_name: str,
        subject: str,
        html_body: str,
        text_body: str,
        skip_send: bool = False,
    ) -> dict[str, Any]:
        """
        Send a single transactional email via Brevo.

        Parameters
        ----------
        to_email:   Recipient email address.
        to_name:    Recipient display name.
        subject:    Email subject line.
        html_body:  Full HTML email body.
        text_body:  Plain-text fallback.
        skip_send:  If True, log the payload but do NOT call the API.
                    Used for the safety checkpoint preview.

        Returns
        -------
        dict with at least {"messageId": "..."} on success, or
        {"skipped": True} in dry-run mode.
        """
        payload: dict[str, Any] = {
            "sender": {
                "name": settings.brevo_sender_name,
                "email": settings.brevo_sender_email,
            },
            "to": [{"email": to_email, "name": to_name}],
            "subject": subject,
            "htmlContent": html_body,
            "textContent": text_body,
        }

        if skip_send:
            logger.info(
                "[DRY-RUN] Email would be sent",
                to=to_email,
                subject=subject,
            )
            return {"skipped": True, "to": to_email}

        logger.info("Sending email", to=to_email, subject=subject)
        response = await self._post("/smtp/email", json=payload)

        message_id = response.get("messageId", "")
        logger.info("Email sent", to=to_email, message_id=message_id)

        return response

    @with_retry(max_attempts=settings.max_retries)
    async def get_account_info(self) -> dict[str, Any]:
        """Verify API key is valid and return account details."""
        return await self._get("/account")
