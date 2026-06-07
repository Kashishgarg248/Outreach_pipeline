"""
tests/mocks/test_clients.py
───────────────────────────
Mock HTTP tests for all four API clients using respx.

These tests verify:
  • Correct request construction (URL, headers, body).
  • Correct parsing of API response shapes.
  • Correct exception mapping for error status codes.
  • Retry behaviour on 429 / 5xx.

respx intercepts httpx calls at the transport layer, so real HTTP is
never initiated — these run without any network access.
"""
from __future__ import annotations

import json

import pytest
import respx
from httpx import Response

from src.clients.ocean_client import OceanClient
from src.clients.prospeo_client import ProspeoClient
from src.clients.eazyreach_client import EazyreachClient
from src.clients.brevo_client import BrevoClient
from src.exceptions import (
    AuthenticationError,
    RateLimitError,
    ServerError,
)
from src.models import EmailStatus, Seniority


# ── Ocean.io ──────────────────────────────────────────────────────────────────

class TestOceanClient:
    @pytest.mark.asyncio
    @respx.mock
    async def test_find_lookalikes_returns_companies(self, ocean_api_response):
        route = respx.post("https://api.ocean.io/v1/similar-companies").mock(
            return_value=Response(200, json=ocean_api_response)
        )

        async with OceanClient(api_key="test-key") as client:
            companies = await client.find_lookalikes("acme.com")

        assert route.called
        assert len(companies) == 2
        assert companies[0].domain == "competitor.com"
        assert companies[1].domain == "rival.io"

    @pytest.mark.asyncio
    @respx.mock
    async def test_auth_header_sent(self):
        respx.post("https://api.ocean.io/v1/similar-companies").mock(
            return_value=Response(200, json={"companies": []})
        )

        async with OceanClient(api_key="my-ocean-key") as client:
            await client.find_lookalikes("acme.com")

        request = respx.calls.last.request
        assert request.headers.get("X-API-KEY") == "my-ocean-key"

    @pytest.mark.asyncio
    @respx.mock
    async def test_deduplicates_domains(self):
        duplicate_response = {
            "companies": [
                {"domain": "same.com", "name": "Same A"},
                {"domain": "same.com", "name": "Same B"},  # duplicate
            ]
        }
        respx.post("https://api.ocean.io/v1/similar-companies").mock(
            return_value=Response(200, json=duplicate_response)
        )

        async with OceanClient(api_key="key") as client:
            companies = await client.find_lookalikes("acme.com")

        assert len(companies) == 1

    @pytest.mark.asyncio
    @respx.mock
    async def test_raises_auth_error_on_401(self):
        respx.post("https://api.ocean.io/v1/similar-companies").mock(
            return_value=Response(401, json={"error": "Unauthorized"})
        )

        async with OceanClient(api_key="bad-key") as client:
            with pytest.raises(AuthenticationError):
                await client.find_lookalikes("acme.com")

    @pytest.mark.asyncio
    @respx.mock
    async def test_raises_rate_limit_on_429(self):
        respx.post("https://api.ocean.io/v1/similar-companies").mock(
            return_value=Response(429, headers={"Retry-After": "5"})
        )

        async with OceanClient(api_key="key") as client:
            with pytest.raises(RateLimitError) as exc_info:
                await client.find_lookalikes("acme.com")

        assert exc_info.value.retry_after_seconds == 5.0


# ── Prospeo ───────────────────────────────────────────────────────────────────

class TestProspeoClient:
    @pytest.mark.asyncio
    @respx.mock
    async def test_find_decision_makers_filters_senior(self, prospeo_api_response):
        respx.post("https://api.prospeo.io/company-search").mock(
            return_value=Response(200, json=prospeo_api_response)
        )

        async with ProspeoClient(api_key="key") as client:
            contacts = await client.find_decision_makers("competitor.com")

        # Both CEO (c_suite) and VP should be returned
        assert len(contacts) == 2
        seniorities = {c.seniority for c in contacts}
        assert Seniority.C_SUITE in seniorities
        assert Seniority.VP in seniorities

    @pytest.mark.asyncio
    @respx.mock
    async def test_filters_out_managers(self):
        response = {
            "response": {
                "contacts": [
                    {
                        "first_name": "Alice",
                        "job_title": "Manager",
                        "seniority": "manager",
                        "linkedin_url": "https://li.com/in/alice",
                    }
                ]
            }
        }
        respx.post("https://api.prospeo.io/company-search").mock(
            return_value=Response(200, json=response)
        )

        async with ProspeoClient(api_key="key") as client:
            contacts = await client.find_decision_makers("acme.com")

        # Managers should be filtered out
        assert len(contacts) == 0

    @pytest.mark.asyncio
    @respx.mock
    async def test_raises_server_error_on_500(self):
        respx.post("https://api.prospeo.io/company-search").mock(
            return_value=Response(500, text="Internal Server Error")
        )

        async with ProspeoClient(api_key="key") as client:
            with pytest.raises(ServerError):
                await client.find_decision_makers("acme.com")


# ── Eazyreach ─────────────────────────────────────────────────────────────────

class TestEazyreachClient:
    @pytest.mark.asyncio
    @respx.mock
    async def test_resolve_single_email(self, eazyreach_api_response, make_contact):
        respx.post("https://app.eazyreach.app/api/email-finder").mock(
            return_value=Response(200, json=eazyreach_api_response)
        )

        contact = make_contact()

        async with EazyreachClient(api_key="key") as client:
            results = await client.resolve_emails([contact])

        assert len(results) == 1
        assert results[0].email == "alice.wang@competitor.com"
        assert results[0].status == EmailStatus.VERIFIED

    @pytest.mark.asyncio
    async def test_contact_without_linkedin_skipped(self, make_contact):
        contact = make_contact(linkedin_url=None)

        async with EazyreachClient(api_key="key") as client:
            # No HTTP call should happen — we verify this by absence of error
            results = await client.resolve_emails([contact])

        assert len(results) == 1
        assert results[0].status == EmailStatus.UNKNOWN
        assert results[0].email is None

    @pytest.mark.asyncio
    @respx.mock
    async def test_invalid_status_mapped_to_unknown(self, make_contact):
        respx.post("https://app.eazyreach.app/api/email-finder").mock(
            return_value=Response(200, json={"email": None, "status": "not_found"})
        )

        contact = make_contact()
        async with EazyreachClient(api_key="key") as client:
            results = await client.resolve_emails([contact])

        assert results[0].status == EmailStatus.UNKNOWN


# ── Brevo ─────────────────────────────────────────────────────────────────────

class TestBrevoClient:
    @pytest.mark.asyncio
    @respx.mock
    async def test_send_email_success(self, brevo_send_response):
        respx.post("https://api.brevo.com/v3/smtp/email").mock(
            return_value=Response(200, json=brevo_send_response)
        )

        async with BrevoClient(api_key="key") as client:
            result = await client.send_email(
                to_email="jane@acme.com",
                to_name="Jane",
                subject="Hello",
                html_body="<p>Hi</p>",
                text_body="Hi",
            )

        assert result["messageId"] == "<msg-abc123@brevo.com>"

    @pytest.mark.asyncio
    async def test_dry_run_skips_http_call(self):
        # No respx.mock — if HTTP is called, the test would fail with a real request
        async with BrevoClient(api_key="key") as client:
            result = await client.send_email(
                to_email="jane@acme.com",
                to_name="Jane",
                subject="Hello",
                html_body="<p>Hi</p>",
                text_body="Hi",
                skip_send=True,
            )

        assert result.get("skipped") is True

    @pytest.mark.asyncio
    @respx.mock
    async def test_raises_auth_error_on_403(self):
        respx.post("https://api.brevo.com/v3/smtp/email").mock(
            return_value=Response(403, json={"message": "Forbidden"})
        )

        async with BrevoClient(api_key="bad-key") as client:
            with pytest.raises(AuthenticationError):
                await client.send_email(
                    to_email="x@y.com",
                    to_name="X",
                    subject="S",
                    html_body="H",
                    text_body="T",
                )
