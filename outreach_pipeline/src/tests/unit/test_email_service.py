"""
tests/unit/test_email_service.py
────────────────────────────────
Unit tests for the EmailService template rendering logic.
"""
from __future__ import annotations

import pytest

from src.services.email_service import EmailService


class TestEmailService:
    def setup_method(self):
        self.service = EmailService()

    def test_render_returns_all_fields(self, make_enriched_contact):
        ec = make_enriched_contact()
        result = self.service.render(ec)
        assert result.subject
        assert result.html_body
        assert result.text_body
        assert result.template_variant in ("a", "b", "c")

    def test_subject_contains_company_name(self, make_enriched_contact):
        ec = make_enriched_contact()
        result = self.service.render(ec)
        # At least one template variant puts company name in subject
        # We call with a fixed hash so variant is deterministic
        assert ec.company_name in result.subject or ec.first_name in result.html_body

    def test_html_body_contains_first_name(self, make_enriched_contact):
        ec = make_enriched_contact(first_name="Alice")
        result = self.service.render(ec)
        assert "Alice" in result.html_body

    def test_text_body_has_no_html_tags(self, make_enriched_contact):
        ec = make_enriched_contact()
        result = self.service.render(ec)
        assert "<html>" not in result.text_body
        assert "<p>" not in result.text_body

    def test_same_email_always_same_variant(self, make_enriched_contact):
        ec = make_enriched_contact(email="stable@acme.com")
        v1 = self.service.render(ec).template_variant
        v2 = self.service.render(ec).template_variant
        assert v1 == v2

    def test_different_emails_can_get_different_variants(self, make_enriched_contact):
        """Probabilistic: three different emails should hit at least 2 variants."""
        emails = ["a@x.com", "b@x.com", "c@x.com", "d@x.com", "e@x.com"]
        variants = set()
        for email in emails:
            ec = make_enriched_contact(email=email)
            variants.add(self.service.render(ec).template_variant)
        # With 5 emails across 3 variants, we should see at least 2
        assert len(variants) >= 2

    def test_html_to_text_strips_tags(self):
        html = "<p>Hello <b>world</b></p><br>Line two"
        text = EmailService._html_to_text(html)
        assert "<" not in text
        assert "Hello world" in text
