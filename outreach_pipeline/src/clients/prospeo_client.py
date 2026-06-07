"""
clients/prospeo_client.py
─────────────────────────
Prospeo API client — Stage 2: find decision-makers per domain.

API reference: https://app.prospeo.io/api

Key decisions
─────────────
• We filter for C-suite / VP seniority on our side after fetching — even if
  the API supports server-side filtering — so the mapping logic lives in one
  place and can be unit-tested without live calls.
• Each domain is queried independently; callers handle concurrency at the
  workflow level (not here) to keep this client stateless.
"""
from __future__ import annotations

from typing import Any

from src.clients.base import BaseAPIClient
from src.config import settings
from src.exceptions import ProspeoError
from src.models import Contact, Seniority
from src.utils.logging import get_logger
from src.utils.retry import with_retry

logger = get_logger("prospeo_client")

# Map Prospeo seniority strings → our enum
_SENIORITY_MAP: dict[str, Seniority] = {
    "c_suite": Seniority.C_SUITE,
    "c-suite": Seniority.C_SUITE,
    "ceo": Seniority.C_SUITE,
    "cto": Seniority.C_SUITE,
    "cfo": Seniority.C_SUITE,
    "coo": Seniority.C_SUITE,
    "cmo": Seniority.C_SUITE,
    "founder": Seniority.C_SUITE,
    "co-founder": Seniority.C_SUITE,
    "vp": Seniority.VP,
    "vice president": Seniority.VP,
    "director": Seniority.DIRECTOR,
    "manager": Seniority.MANAGER,
}

_SENIOR_LEVELS = {Seniority.C_SUITE, Seniority.VP}


class ProspeoClient(BaseAPIClient):
    """Wraps the Prospeo API to surface decision-makers by company domain."""

    base_url = settings.prospeo_base_url
    service_name = "prospeo"

    def __init__(self, api_key: str = settings.prospeo_api_key) -> None:
        super().__init__(api_key)

    # ── Auth ──────────────────────────────────────────────────────────────

    def _auth_headers(self) -> dict[str, str]:
        return {"X-KEY": self._api_key}

    def _make_client_error(self, message: str, status_code: int) -> Exception:
        return ProspeoError(message, status_code=status_code)

    # ── Public API ────────────────────────────────────────────────────────

    @with_retry(max_attempts=settings.max_retries)
    async def find_decision_makers(self, domain: str) -> list[Contact]:
        """
        Return senior contacts (C-suite + VP) for a company domain.

        Prospeo /company-search endpoint:
          POST body: {"domain": "acme.com", "limit": N}
          Response: {"response": {"contacts": [...]}}
        """
        logger.info("Searching for decision-makers", domain=domain)

        payload: dict[str, Any] = {
            "domain": domain,
            "limit": settings.prospeo_contacts_per_company,
            "seniority": ["c_suite", "vp"],  # server-side filter where supported
        }

        data = await self._post("/company-search", json=payload)

        # Prospeo nests results under "response"
        inner = data.get("response", data)
        raw_contacts: list[dict[str, Any]] = inner.get("contacts", [])

        contacts = [self._parse_contact(c, domain) for c in raw_contacts]

        # Client-side seniority filter as a safety net
        senior = [c for c in contacts if c.seniority in _SENIOR_LEVELS]

        logger.info(
            "Decision-makers found",
            domain=domain,
            total=len(contacts),
            senior=len(senior),
        )
        return senior

    # ── Parsing ───────────────────────────────────────────────────────────

    @staticmethod
    def _parse_contact(raw: dict[str, Any], domain: str) -> Contact:
        title: str = raw.get("job_title") or raw.get("title") or ""
        seniority_raw: str = (
            raw.get("seniority") or raw.get("level") or ""
        ).lower()

        # Resolve seniority: try direct key first, then infer from title
        seniority = _SENIORITY_MAP.get(seniority_raw, Seniority.OTHER)
        if seniority == Seniority.OTHER:
            for keyword, level in _SENIORITY_MAP.items():
                if keyword in title.lower():
                    seniority = level
                    break

        linkedin = (
            raw.get("linkedin_url")
            or raw.get("linkedin")
            or raw.get("profile_url")
        )

        return Contact(
            company_domain=domain,
            company_name=raw.get("company_name") or raw.get("company"),
            first_name=raw.get("first_name"),
            last_name=raw.get("last_name"),
            full_name=raw.get("full_name") or raw.get("name"),
            title=title,
            seniority=seniority,
            linkedin_url=linkedin,
            raw_data=raw,
        )
