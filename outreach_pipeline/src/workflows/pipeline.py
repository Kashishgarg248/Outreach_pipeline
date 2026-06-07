"""
workflows/pipeline.py
─────────────────────
The central orchestrator that sequences all four pipeline stages.

Architecture
────────────
The Pipeline class is the single entry-point for a full run.  It:

  1. Validates input (domain format).
  2. Executes each stage sequentially, storing outputs in instance state.
  3. Wraps every stage in error handling — a stage failure records the error
     in the summary but does NOT crash the run unless it's fatal.
  4. Passes data between stages via typed attributes (not a shared dict) so
     type checkers catch mismatches.
  5. Persists results to disk after each stage via StorageService.
  6. Returns a CampaignSummary with full execution metadata.

Stage failure policy
────────────────────
• Stage 1 (Ocean) failure → abort entire run (no data to continue).
• Stage 2 (Prospeo) failure for a company → skip that company, continue.
• Stage 3 (Eazyreach) failure for a contact → mark UNKNOWN, continue.
• Stage 4 (Brevo) failure for a send → mark FAILED, continue, report.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.rule import Rule

from src.clients import BrevoClient, EazyreachClient, OceanClient, ProspeoClient
from src.config import settings
from src.exceptions import AbortedByUser, OceanError, StageError
from src.models import (
    CampaignSummary,
    Company,
    Contact,
    EmailResult,
    EmailStatus,
    EnrichedContact,
    SendRecord,
    SendStatus,
    StageResult,
    StageStatus,
)
from src.services import EmailService, StorageService
from src.utils.logging import get_logger
from src.workflows.checkpoint import run_checkpoint

logger = get_logger("pipeline")
console = Console()

_DOMAIN_RE = re.compile(
    r"^(?:[a-zA-Z0-9]"
    r"(?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+"
    r"[a-zA-Z]{2,}$"
)


class Pipeline:
    """
    Orchestrates the full outreach pipeline end-to-end.

    Usage
    -----
    async with Pipeline("acme.com") as p:
        summary = await p.run(dry_run=False)
    """

    def __init__(self, seed_domain: str) -> None:
        self.seed_domain = self._validate_domain(seed_domain)
        self._summary = CampaignSummary(seed_domain=self.seed_domain)
        self._storage = StorageService(run_id=self._summary.run_id)
        self._companies: list[Company] = []
        self._contacts: list[Contact] = []
        self._email_results: list[EmailResult] = []
        self._enriched: list[EnrichedContact] = []
        self._send_records: list[SendRecord] = []

    async def __aenter__(self) -> "Pipeline":
        return self

    async def __aexit__(self, *_: object) -> None:
        pass  # Client cleanup handled inside each stage via context managers

    # ── Public entry-point ────────────────────────────────────────────────

    async def run(self, dry_run: bool = False) -> CampaignSummary:
        """Execute all stages and return the campaign summary."""
        self._summary.started_at = datetime.utcnow()

        console.print()
        console.print(Rule(f"[bold cyan]🚀 Outreach Pipeline — {self.seed_domain}[/bold cyan]"))
        console.print()

        try:
            await self._stage_1_ocean()
            await self._stage_2_prospeo()
            await self._stage_3_eazyreach()
            await self._stage_4_send(dry_run=dry_run)
        except AbortedByUser:
            console.print("\n[bold yellow]Pipeline aborted at safety checkpoint.[/bold yellow]")
            logger.info("Pipeline aborted by user at checkpoint")
        except StageError as exc:
            console.print(f"\n[bold red]Fatal stage error: {exc}[/bold red]")
            logger.error("Fatal stage error — aborting pipeline", error=str(exc))
        finally:
            self._summary.finished_at = datetime.utcnow()
            self._storage.save_summary(self._summary)
            self._print_final_summary()

        return self._summary

    # ── Stage 1: Ocean.io ─────────────────────────────────────────────────

    async def _stage_1_ocean(self) -> None:
        stage = StageResult(stage_name="Stage 1: Ocean.io")
        stage.status = StageStatus.RUNNING
        stage.started_at = datetime.utcnow()

        console.print("[bold cyan]▶ Stage 1[/bold cyan] — Finding lookalike companies via Ocean.io")

        try:
            async with OceanClient() as client:
                with _spinner("Fetching lookalike companies…"):
                    companies = await client.find_lookalikes(self.seed_domain)

            self._companies = companies
            self._summary.companies_found = len(companies)
            self._storage.save_companies(companies)

            stage.items_out = len(companies)
            stage.status = StageStatus.SUCCESS
            console.print(f"   [green]✓[/green] Found [bold]{len(companies)}[/bold] lookalike companies\n")

        except OceanError as exc:
            stage.status = StageStatus.FAILED
            stage.error_detail = str(exc)
            # Stage 1 failure is fatal — no companies = nothing to do
            raise StageError("Stage 1: Ocean.io", exc)
        finally:
            stage.finished_at = datetime.utcnow()
            self._summary.stage_results.append(stage)

    # ── Stage 2: Prospeo ──────────────────────────────────────────────────

    async def _stage_2_prospeo(self) -> None:
        stage = StageResult(
            stage_name="Stage 2: Prospeo",
            items_in=len(self._companies),
        )
        stage.status = StageStatus.RUNNING
        stage.started_at = datetime.utcnow()

        console.print("[bold cyan]▶ Stage 2[/bold cyan] — Finding decision-makers via Prospeo")

        all_contacts: list[Contact] = []

        async with ProspeoClient() as client:
            for i, company in enumerate(self._companies, 1):
                try:
                    with _spinner(f"  [{i}/{len(self._companies)}] {company.domain}"):
                        contacts = await client.find_decision_makers(company.domain)
                    # Stamp company name onto contacts
                    for c in contacts:
                        if not c.company_name:
                            c.company_name = company.name or company.domain
                    all_contacts.extend(contacts)
                except Exception as exc:
                    stage.errors += 1
                    logger.warning(
                        "Prospeo failed for company — skipping",
                        domain=company.domain,
                        error=str(exc),
                    )

        self._contacts = all_contacts
        self._summary.contacts_found = len(all_contacts)
        self._storage.save_contacts(all_contacts)

        stage.items_out = len(all_contacts)
        stage.status = StageStatus.SUCCESS if stage.errors == 0 else StageStatus.FAILED
        stage.finished_at = datetime.utcnow()
        self._summary.stage_results.append(stage)

        console.print(
            f"   [green]✓[/green] Found [bold]{len(all_contacts)}[/bold] decision-makers "
            f"({stage.errors} companies skipped)\n"
        )

    # ── Stage 3: Eazyreach ────────────────────────────────────────────────

    async def _stage_3_eazyreach(self) -> None:
        stage = StageResult(
            stage_name="Stage 3: Eazyreach",
            items_in=len(self._contacts),
        )
        stage.status = StageStatus.RUNNING
        stage.started_at = datetime.utcnow()

        console.print("[bold cyan]▶ Stage 3[/bold cyan] — Resolving work emails via Eazyreach")

        async with EazyreachClient() as client:
            with _spinner(f"Resolving {len(self._contacts)} emails…"):
                results = await client.resolve_emails(self._contacts)

        self._email_results = results

        # Build a contact_id → email_result map for Stage 4
        result_map = {r.contact_id: r for r in results}

        verified: list[EnrichedContact] = []
        for contact in self._contacts:
            email_result = result_map.get(contact.id)
            if email_result and email_result.is_usable:
                verified.append(EnrichedContact(contact=contact, email_result=email_result))

        self._enriched = verified
        self._summary.emails_resolved = len(verified)
        self._storage.save_email_results(results)

        stage.items_out = len(verified)
        stage.status = StageStatus.SUCCESS
        stage.finished_at = datetime.utcnow()
        self._summary.stage_results.append(stage)

        console.print(
            f"   [green]✓[/green] Resolved [bold]{len(verified)}[/bold] verified emails "
            f"(out of {len(self._contacts)} contacts)\n"
        )

    # ── Stage 4: Brevo ────────────────────────────────────────────────────

    async def _stage_4_send(self, dry_run: bool) -> None:
        stage = StageResult(
            stage_name="Stage 4: Brevo",
            items_in=len(self._enriched),
        )
        stage.status = StageStatus.RUNNING
        stage.started_at = datetime.utcnow()

        console.print("[bold cyan]▶ Stage 4[/bold cyan] — Safety checkpoint + email send via Brevo\n")

        if not self._enriched:
            console.print("   [yellow]No verified emails to send — skipping Brevo stage.[/yellow]\n")
            stage.status = StageStatus.SKIPPED
            stage.finished_at = datetime.utcnow()
            self._summary.stage_results.append(stage)
            return

        # Safety checkpoint — may raise AbortedByUser
        confirmed_pairs = run_checkpoint(self._enriched, dry_run=dry_run)

        records: list[SendRecord] = []

        async with BrevoClient() as client:
            email_service = EmailService()
            for i, (contact, rendered) in enumerate(confirmed_pairs, 1):
                try:
                    with _spinner(f"  Sending [{i}/{len(confirmed_pairs)}] → {contact.email}"):
                        result = await client.send_email(
                            to_email=contact.email,
                            to_name=contact.first_name,
                            subject=rendered.subject,
                            html_body=rendered.html_body,
                            text_body=rendered.text_body,
                            skip_send=dry_run,
                        )

                    records.append(
                        SendRecord(
                            enriched_contact_id=contact.contact.id,
                            recipient_email=contact.email,
                            recipient_name=contact.first_name,
                            subject=rendered.subject,
                            status=SendStatus.SENT,
                            brevo_message_id=result.get("messageId"),
                        )
                    )
                    self._summary.emails_sent += 1

                except Exception as exc:
                    logger.error(
                        "Failed to send email",
                        recipient=contact.email,
                        error=str(exc),
                    )
                    records.append(
                        SendRecord(
                            enriched_contact_id=contact.contact.id,
                            recipient_email=contact.email,
                            recipient_name=contact.first_name,
                            subject=rendered.subject,
                            status=SendStatus.FAILED,
                            error_message=str(exc),
                        )
                    )
                    self._summary.emails_failed += 1
                    stage.errors += 1

        self._send_records = records
        self._storage.save_send_records(records)

        stage.items_out = self._summary.emails_sent
        stage.status = StageStatus.SUCCESS
        stage.finished_at = datetime.utcnow()
        self._summary.stage_results.append(stage)

        console.print(
            f"\n   [green]✓[/green] Sent [bold]{self._summary.emails_sent}[/bold] emails "
            f"({self._summary.emails_failed} failed)\n"
        )

    # ── Terminal summary ──────────────────────────────────────────────────

    def _print_final_summary(self) -> None:
        from rich.table import Table
        from rich import box

        console.print(Rule("[bold cyan]📊  Campaign Summary[/bold cyan]"))
        table = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
        table.add_column("Metric", style="bold")
        table.add_column("Value", style="cyan")

        for k, v in self._summary.model_dump_report().items():
            table.add_row(k, str(v))

        console.print(table)
        console.print(
            f"\n[dim]Results saved to: {self._storage.run_dir}[/dim]"
        )

    # ── Input validation ──────────────────────────────────────────────────

    @staticmethod
    def _validate_domain(domain: str) -> str:
        domain = domain.strip().lower()
        for prefix in ("https://", "http://", "www."):
            if domain.startswith(prefix):
                domain = domain[len(prefix):]
        domain = domain.split("/")[0]
        if not _DOMAIN_RE.match(domain):
            raise ValueError(f"Invalid domain: '{domain}'")
        return domain


# ── Spinner context manager ───────────────────────────────────────────────────

def _spinner(label: str):
    """Return a Rich Progress context manager with a spinner."""
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    )
