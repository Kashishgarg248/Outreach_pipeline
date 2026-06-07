"""
tests/unit/test_models.py
─────────────────────────
Unit tests for Pydantic models — validation, field defaults, computed properties.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.models import (
    CampaignSummary,
    Company,
    Contact,
    EmailResult,
    EmailStatus,
    EnrichedContact,
    Seniority,
    StageResult,
    StageStatus,
)


class TestCompany:
    def test_domain_normalised_from_url(self):
        c = Company(domain="https://www.acme.com/about")
        assert c.domain == "acme.com"

    def test_domain_lowercased(self):
        c = Company(domain="ACME.COM")
        assert c.domain == "acme.com"

    def test_optional_fields_default_none(self):
        c = Company(domain="acme.com")
        assert c.name is None
        assert c.industry is None

    def test_unique_id_generated(self):
        a = Company(domain="a.com")
        b = Company(domain="b.com")
        assert a.id != b.id


class TestContact:
    def test_full_name_derived_from_parts(self):
        c = Contact(
            company_domain="acme.com",
            first_name="Jane",
            last_name="Smith",
        )
        assert c.full_name == "Jane Smith"

    def test_full_name_not_overwritten_if_provided(self):
        c = Contact(
            company_domain="acme.com",
            first_name="Jane",
            last_name="Smith",
            full_name="Dr Jane Smith",
        )
        assert c.full_name == "Dr Jane Smith"

    def test_display_name_falls_back_to_title(self):
        c = Contact(
            company_domain="acme.com",
            title="VP Engineering",
        )
        assert c.display_name == "VP Engineering"

    def test_display_name_falls_back_to_there(self):
        c = Contact(company_domain="acme.com")
        assert c.display_name == "there"

    def test_default_seniority_other(self):
        c = Contact(company_domain="acme.com")
        assert c.seniority == Seniority.OTHER


class TestEmailResult:
    def test_verified_with_email_is_usable(self):
        r = EmailResult(
            contact_id="x",
            linkedin_url="https://li.com/in/x",
            email="x@acme.com",
            status=EmailStatus.VERIFIED,
        )
        assert r.is_usable is True

    def test_risky_not_usable(self):
        r = EmailResult(
            contact_id="x",
            linkedin_url="https://li.com/in/x",
            email="x@acme.com",
            status=EmailStatus.RISKY,
        )
        assert r.is_usable is False

    def test_verified_without_email_not_usable(self):
        r = EmailResult(
            contact_id="x",
            linkedin_url="https://li.com/in/x",
            status=EmailStatus.VERIFIED,
        )
        assert r.is_usable is False

    def test_confidence_score_bounded(self):
        with pytest.raises(ValidationError):
            EmailResult(
                contact_id="x",
                linkedin_url="",
                confidence_score=1.5,  # > 1.0 — invalid
            )


class TestEnrichedContact:
    def test_email_property(self, make_enriched_contact):
        ec = make_enriched_contact(email="jane@acme.com")
        assert ec.email == "jane@acme.com"

    def test_first_name_property(self, make_enriched_contact):
        ec = make_enriched_contact(first_name="Jane")
        assert ec.first_name == "Jane"

    def test_company_name_property(self, make_contact, make_email_result):
        contact = make_contact(domain="acme.com")
        contact.company_name = "Acme Corp"
        result = make_email_result(contact_id=contact.id)
        ec = EnrichedContact(contact=contact, email_result=result)
        assert ec.company_name == "Acme Corp"


class TestCampaignSummary:
    def test_success_rate_zero_when_no_sends(self):
        s = CampaignSummary(seed_domain="acme.com")
        assert s.success_rate == 0.0

    def test_success_rate_calculation(self):
        s = CampaignSummary(seed_domain="acme.com", emails_sent=8, emails_failed=2)
        assert s.success_rate == pytest.approx(0.8)

    def test_report_dict_contains_expected_keys(self):
        s = CampaignSummary(seed_domain="acme.com")
        report = s.model_dump_report()
        assert "Companies Found" in report
        assert "Emails Sent" in report
        assert "Success Rate" in report


class TestStageResult:
    def test_duration_none_if_not_finished(self):
        s = StageResult(stage_name="test")
        assert s.duration_seconds is None

    def test_duration_calculated(self):
        from datetime import datetime, timedelta
        s = StageResult(stage_name="test")
        s.started_at = datetime(2024, 1, 1, 12, 0, 0)
        s.finished_at = datetime(2024, 1, 1, 12, 0, 5)
        assert s.duration_seconds == 5.0
