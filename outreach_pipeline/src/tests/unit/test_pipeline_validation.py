"""
tests/unit/test_pipeline_validation.py
───────────────────────────────────────
Unit tests for Pipeline input validation (no API calls needed).
"""
from __future__ import annotations

import pytest

from src.workflows.pipeline import Pipeline


class TestDomainValidation:
    @pytest.mark.parametrize("raw,expected", [
        ("acme.com",              "acme.com"),
        ("ACME.COM",              "acme.com"),
        ("https://acme.com",      "acme.com"),
        ("http://www.acme.com",   "acme.com"),
        ("www.acme.com/about",    "acme.com"),
        ("  acme.com  ",          "acme.com"),
        ("sub.domain.acme.com",   "sub.domain.acme.com"),
    ])
    def test_valid_domain_normalised(self, raw, expected):
        assert Pipeline._validate_domain(raw) == expected

    @pytest.mark.parametrize("bad_input", [
        "",
        "not-a-domain",
        "acme",           # no TLD
        "acme.",          # trailing dot without TLD
        "192.168.1.1",    # IP address — not a domain for our purposes
    ])
    def test_invalid_domain_raises(self, bad_input):
        with pytest.raises(ValueError):
            Pipeline._validate_domain(bad_input)
