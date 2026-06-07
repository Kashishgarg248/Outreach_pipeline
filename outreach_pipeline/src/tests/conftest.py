"""
tests/conftest.py
─────────────────
Shared pytest fixtures used across unit, integration, and mock tests.

Fixtures use factory functions (not module-level constants) so each test
gets a fresh, independent object — mutations in one test don't bleed into
another.
"""
from __future__ import annotations

import pytest

from src.models import (
    Company,
    Contact,
    EmailResult,
    EmailStatus,
    EnrichedContact,
    Seniority,
)


# ── Model factories ───────────────────────────────────────────────────────────

@pytest.fixture
def make_company():
    def _factory(
        domain: str = "acme.com",
        name: str = "Acme Corp",
        industry: str = "SaaS",
        employee_count: int = 200,
    ) -> Company:
        return Company(
            domain=domain,
            name=name,
            industry=industry,
            employee_count=employee_count,
            country="US",
        )
    return _factory


@pytest.fixture
def make_contact():
    def _factory(
        domain: str = "acme.com",
        first_name: str = "Jane",
        last_name: str = "Smith",
        title: str = "VP of Sales",
        seniority: Seniority = Seniority.VP,
        linkedin_url: str | None = "https://linkedin.com/in/janesmith",
    ) -> Contact:
        return Contact(
            company_domain=domain,
            company_name="Acme Corp",
            first_name=first_name,
            last_name=last_name,
            title=title,
            seniority=seniority,
            linkedin_url=linkedin_url,
        )
    return _factory


@pytest.fixture
def make_email_result():
    def _factory(
        contact_id: str = "test-id",
        email: str = "jane.smith@acme.com",
        status: EmailStatus = EmailStatus.VERIFIED,
        linkedin_url: str = "https://linkedin.com/in/janesmith",
    ) -> EmailResult:
        return EmailResult(
            contact_id=contact_id,
            linkedin_url=linkedin_url,
            email=email,
            status=status,
            confidence_score=0.95,
        )
    return _factory


@pytest.fixture
def make_enriched_contact(make_contact, make_email_result):
    def _factory(
        first_name: str = "Jane",
        email: str = "jane.smith@acme.com",
    ) -> EnrichedContact:
        contact = make_contact(first_name=first_name)
        result = make_email_result(
            contact_id=contact.id,
            email=email,
        )
        return EnrichedContact(contact=contact, email_result=result)
    return _factory


# ── Sample API response payloads ──────────────────────────────────────────────

@pytest.fixture
def ocean_api_response():
    return {
        "companies": [
            {
                "domain": "competitor.com",
                "name": "Competitor Inc",
                "industry": "SaaS",
                "employees": 150,
                "country": "US",
                "description": "A competitor company.",
                "linkedin_url": "https://linkedin.com/company/competitor",
            },
            {
                "domain": "rival.io",
                "name": "Rival Startup",
                "industry": "SaaS",
                "employees": 80,
                "country": "UK",
            },
        ]
    }


@pytest.fixture
def prospeo_api_response():
    return {
        "response": {
            "contacts": [
                {
                    "first_name": "Alice",
                    "last_name": "Wang",
                    "job_title": "CEO",
                    "seniority": "c_suite",
                    "linkedin_url": "https://linkedin.com/in/alicewang",
                    "company_name": "Competitor Inc",
                },
                {
                    "first_name": "Bob",
                    "last_name": "Jones",
                    "job_title": "VP Engineering",
                    "seniority": "vp",
                    "linkedin_url": "https://linkedin.com/in/bobjones",
                },
            ]
        }
    }


@pytest.fixture
def eazyreach_api_response():
    return {
        "email": "alice.wang@competitor.com",
        "status": "valid",
        "confidence": 0.97,
    }


@pytest.fixture
def brevo_send_response():
    return {"messageId": "<msg-abc123@brevo.com>"}
