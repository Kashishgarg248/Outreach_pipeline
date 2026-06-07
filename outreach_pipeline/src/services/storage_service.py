"""
services/storage_service.py
───────────────────────────
Persists pipeline results to disk after every run.

Design decisions
────────────────
• Each run gets its own timestamped directory under results/ so runs never
  overwrite each other and the entire history is kept.
• Three files per run: companies.json, contacts.json, summary.json.
• JSON (not CSV) is used so nested structures round-trip cleanly.
• All I/O is synchronous — these are small files written once at the end of
  each stage; async file I/O adds complexity without measurable benefit here.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from src.config import settings
from src.models import (
    CampaignSummary,
    Company,
    Contact,
    EmailResult,
    EnrichedContact,
    SendRecord,
)
from src.utils.logging import get_logger

logger = get_logger("storage_service")


class StorageService:
    """Writes structured JSON artifacts for each pipeline run."""

    def __init__(self, run_id: str) -> None:
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        self._run_dir: Path = settings.pipeline_results_dir / f"{ts}_{run_id[:8]}"
        self._run_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Results directory created", path=str(self._run_dir))

    # ── Stage outputs ─────────────────────────────────────────────────────

    def save_companies(self, companies: list[Company]) -> Path:
        return self._write("companies.json", [c.model_dump() for c in companies])

    def save_contacts(self, contacts: list[Contact]) -> Path:
        return self._write("contacts.json", [c.model_dump() for c in contacts])

    def save_email_results(self, results: list[EmailResult]) -> Path:
        return self._write("email_results.json", [r.model_dump() for r in results])

    def save_send_records(self, records: list[SendRecord]) -> Path:
        return self._write("send_records.json", [r.model_dump() for r in records])

    def save_summary(self, summary: CampaignSummary) -> Path:
        return self._write("summary.json", summary.model_dump())

    # ── Internal ──────────────────────────────────────────────────────────

    def _write(self, filename: str, data: object) -> Path:
        path = self._run_dir / filename
        path.write_text(
            json.dumps(data, indent=2, default=str),
            encoding="utf-8",
        )
        logger.debug("Saved artifact", file=str(path))
        return path

    @property
    def run_dir(self) -> Path:
        return self._run_dir
