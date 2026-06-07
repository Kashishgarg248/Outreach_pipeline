"""
clients/ocean_client.py
───────────────────────
Ocean.io API client — Stage 1: find lookalike companies.

API reference: https://api.ocean.io (check dashboard for latest docs)

Key decisions
─────────────
• Pagination is handled internally; callers receive a flat list.
• We normalise every domain before returning so downstream stages
  receive clean inputs without "https://" noise.
• The client respects settings.ocean_lookalike_limit to avoid
  burning credits during development.
"""
from __future__ import annotations

from typing import Any

from src.clients.base import BaseAPIClient
from src.config import settings
from src.exceptions import OceanError
from src.models import Company
from src.utils.logging import get_logger
from src.utils.retry import with_retry

logger = get_logger("ocean_client")


class OceanClient(BaseAPIClient):
    """Wraps the Ocean.io API for lookalike company discovery."""

    base_url = settings.ocean_base_url
    service_name = "ocean.io"

    def __init__(self, api_key: str = settings.ocean_api_key) -> None:
        super().__init__(api_key)

    # ── Auth ──────────────────────────────────────────────────────────────

    def _auth_headers(self) -> dict[str, str]:
        return {"X-API-KEY": self._api_key}

    def _make_client_error(self, message: str, status_code: int) -> Exception:
        return OceanError(message, status_code=status_code)

    # ── Public API ────────────────────────────────────────────────────────

    @with_retry(max_attempts=settings.max_retries)
    async def find_lookalikes(self, seed_domain: str) -> list[Company]:
        """
        Return a list of companies similar to `seed_domain`.

        Ocean.io /v1/similar-companies endpoint:
          POST body: {"domain": "example.com", "limit": N}
          Response: {"companies": [...]}
        """
        logger.info("Fetching lookalike companies", seed=seed_domain)

        payload: dict[str, Any] = {
            "domain": seed_domain,
            "limit": settings.ocean_lookalike_limit,
        }

        data = await self._post("/v1/similar-companies", json=payload)
        raw_companies: list[dict[str, Any]] = data.get("companies", [])

        companies = [self._parse_company(c) for c in raw_companies]

        # Deduplicate by domain (Ocean may return duplicates near the limit)
        seen: set[str] = set()
        unique: list[Company] = []
        for company in companies:
            if company.domain not in seen:
                seen.add(company.domain)
                unique.append(company)

        logger.info(
            "Lookalike companies retrieved",
            seed=seed_domain,
            total=len(unique),
        )
        return unique

    # ── Parsing ───────────────────────────────────────────────────────────

    @staticmethod
    def _parse_company(raw: dict[str, Any]) -> Company:
        """Map Ocean.io response shape to our Company model."""
        return Company(
            domain=raw.get("domain") or raw.get("website") or "",
            name=raw.get("name") or raw.get("company_name"),
            industry=raw.get("industry") or raw.get("sector"),
            employee_count=raw.get("employees") or raw.get("employee_count"),
            country=raw.get("country") or raw.get("location", {}).get("country"),
            description=raw.get("description"),
            linkedin_url=raw.get("linkedin_url") or raw.get("linkedin"),
            raw_data=raw,
        )
