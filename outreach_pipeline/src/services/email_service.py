"""
services/email_service.py
─────────────────────────
Renders personalised email content from Jinja2 templates.

Design decisions
────────────────
• Template rotation: contacts are assigned templates round-robin so we A/B
  test variations automatically across every campaign run.
• Both HTML and plain-text bodies are always generated — Brevo uses HTML as
  primary, plain-text as fallback for clients that don't render HTML.
• All template variables are explicit parameters (no **kwargs) so missing data
  surfaces as a type error, not a silent blank in the email.
• Subject lines are also templated so we can A/B test those too.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from src.config import settings
from src.models import EnrichedContact
from src.utils.logging import get_logger

logger = get_logger("email_service")

TEMPLATES_DIR = Path(__file__).parent.parent / "prompts"

# Subject line variants matched to HTML template variants (a/b/c)
_SUBJECTS: dict[str, str] = {
    "a": "Quick idea for {{ company_name }}",
    "b": "How much time does {{ company_name }} spend on outreach?",
    "c": "15 min — automating outreach for {{ company_name }}?",
}

_TEMPLATE_NAMES = ["a", "b", "c"]


@dataclass
class RenderedEmail:
    subject: str
    html_body: str
    text_body: str
    template_variant: str


class EmailService:
    """Renders personalised email copy for each enriched contact."""

    def __init__(self) -> None:
        self._env = Environment(
            loader=FileSystemLoader(str(TEMPLATES_DIR)),
            undefined=StrictUndefined,
            autoescape=True,
        )

    def render(self, contact: EnrichedContact) -> RenderedEmail:
        """
        Render subject + HTML + plain-text body for one contact.

        Template variant is deterministically chosen from the contact's email
        so the same contact always gets the same template (idempotent re-runs).
        """
        variant = self._pick_variant(contact.email)
        template_file = f"outreach_template_{variant}.html"

        ctx = {
            "first_name": contact.first_name,
            "company_name": contact.company_name,
            "title": contact.title or "leader",
            "industry": contact.contact.industry if hasattr(contact.contact, "industry") else None,
            "sender_name": settings.brevo_sender_name,
            "sender_email": settings.brevo_sender_email,
        }

        html_template = self._env.get_template(template_file)
        html_body = html_template.render(**ctx)

        # Subject is a mini-template rendered inline
        subject_template = self._env.from_string(_SUBJECTS[variant])
        subject = subject_template.render(**ctx)

        text_body = self._html_to_text(html_body)

        logger.debug(
            "Email rendered",
            variant=variant,
            recipient=contact.email,
            subject=subject,
        )

        return RenderedEmail(
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            template_variant=variant,
        )

    # ── Helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def _pick_variant(email: str) -> str:
        """Hash the email address to deterministically pick a/b/c."""
        idx = int(hashlib.md5(email.encode()).hexdigest(), 16) % len(_TEMPLATE_NAMES)
        return _TEMPLATE_NAMES[idx]

    @staticmethod
    def _html_to_text(html: str) -> str:
        """Minimal HTML → plain-text conversion (no external deps)."""
        # Strip style/script blocks
        text = re.sub(r"<(style|script)[^>]*>.*?</\1>", "", html, flags=re.DOTALL)
        # Replace block elements with newlines
        text = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", text, flags=re.IGNORECASE)
        # Strip remaining tags
        text = re.sub(r"<[^>]+>", "", text)
        # Collapse whitespace
        text = re.sub(r" {2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()
