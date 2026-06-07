"""
main.py
───────
CLI entry-point for the Automated Outreach Pipeline.

Usage
─────
    # Full pipeline run
    python -m src.main run acme.com

    # Dry-run (no emails sent, checkpoint skipped)
    python -m src.main run acme.com --dry-run

    # Validate API keys only
    python -m src.main validate

    # Show version / config
    python -m src.main info

Design notes
────────────
• Typer provides argument parsing + `--help` for free.
• asyncio.run() wraps the async pipeline — we stay async internally but
  expose a sync CLI surface (simpler subprocess handling, no uvloop dep).
• All exceptions are caught at this level and formatted via Rich so the
  user never sees a raw Python traceback.
"""
from __future__ import annotations

import asyncio
import sys

import typer
from rich.console import Console
from rich.panel import Panel

from src.config import settings
from src.utils.logging import get_logger, setup_logging
from src.workflows.pipeline import Pipeline

app = typer.Typer(
    name="outreach",
    help="🚀 Automated B2B outreach pipeline — Ocean → Prospeo → Eazyreach → Brevo",
    add_completion=False,
)

console = Console()
logger = get_logger("main")


# ── Commands ──────────────────────────────────────────────────────────────────

@app.command()
def run(
    domain: str = typer.Argument(
        ...,
        help="Seed company domain, e.g. acme.com",
        metavar="DOMAIN",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "-n",
        help="Render emails and show the checkpoint but do NOT send anything.",
    ),
    log_level: str = typer.Option(
        settings.log_level,
        "--log-level",
        "-l",
        help="Logging verbosity (DEBUG|INFO|WARNING|ERROR).",
    ),
) -> None:
    """Run the full outreach pipeline for a single seed DOMAIN."""
    setup_logging(log_level=log_level, log_file=settings.log_file)
    settings.ensure_dirs()

    console.print(
        Panel(
            f"[bold]Seed domain:[/bold] [cyan]{domain}[/cyan]\n"
            f"[bold]Mode:[/bold]        {'[yellow]DRY-RUN[/yellow]' if dry_run else '[green]LIVE[/green]'}",
            title="🚀 Outreach Pipeline",
            expand=False,
        )
    )

    try:
        asyncio.run(_run_pipeline(domain, dry_run=dry_run))
    except ValueError as exc:
        console.print(f"[bold red]Input error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted by user.[/yellow]")
        raise typer.Exit(code=130)
    except Exception as exc:
        console.print(f"[bold red]Unexpected error:[/bold red] {exc}")
        logger.exception("Unhandled exception in pipeline run")
        raise typer.Exit(code=1) from exc


@app.command()
def validate() -> None:
    """Verify that all four API keys are set in the environment."""
    setup_logging()

    checks = {
        "Ocean.io":    bool(settings.ocean_api_key),
        "Prospeo":     bool(settings.prospeo_api_key),
        "Eazyreach":   bool(settings.eazyreach_api_key),
        "Brevo":       bool(settings.brevo_api_key),
        "Brevo email": bool(settings.brevo_sender_email),
    }

    all_ok = all(checks.values())
    for service, ok in checks.items():
        status = "[green]✓[/green]" if ok else "[red]✗ MISSING[/red]"
        console.print(f"  {status}  {service}")

    if all_ok:
        console.print("\n[bold green]All API keys configured.[/bold green]")
    else:
        console.print("\n[bold red]Some keys are missing — check your .env file.[/bold red]")
        raise typer.Exit(code=1)


@app.command()
def info() -> None:
    """Display current configuration (keys are masked)."""
    setup_logging()

    def mask(val: str) -> str:
        return val[:4] + "****" + val[-4:] if len(val) > 8 else "****"

    console.print("\n[bold]Current configuration:[/bold]\n")
    console.print(f"  Ocean key:       {mask(settings.ocean_api_key)}")
    console.print(f"  Prospeo key:     {mask(settings.prospeo_api_key)}")
    console.print(f"  Eazyreach key:   {mask(settings.eazyreach_api_key)}")
    console.print(f"  Brevo key:       {mask(settings.brevo_api_key)}")
    console.print(f"  Sender email:    {settings.brevo_sender_email}")
    console.print(f"  Lookalike limit: {settings.ocean_lookalike_limit}")
    console.print(f"  Contacts/co:     {settings.prospeo_contacts_per_company}")
    console.print(f"  Max retries:     {settings.max_retries}")
    console.print(f"  Results dir:     {settings.pipeline_results_dir}")
    console.print(f"  Log file:        {settings.log_file}")


# ── Async runner ──────────────────────────────────────────────────────────────

async def _run_pipeline(domain: str, dry_run: bool) -> None:
    async with Pipeline(domain) as p:
        summary = await p.run(dry_run=dry_run)
    logger.info(
        "Pipeline complete",
        run_id=summary.run_id,
        emails_sent=summary.emails_sent,
    )


# ── Entry-point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app()
