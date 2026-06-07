"""
workflows/checkpoint.py
───────────────────────
Interactive safety checkpoint displayed before emails are sent.

Responsibilities
────────────────
• Summarise what is about to happen (counts, email preview).
• Render a Rich-formatted table so the reviewer can quickly scan the list.
• Block until the user explicitly types "yes" — any other input aborts.
• Dry-run mode is supported: pass dry_run=True to skip the prompt entirely
  (useful in CI / automated test environments).
"""
from __future__ import annotations

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from src.exceptions import AbortedByUser
from src.models import EnrichedContact
from src.services.email_service import EmailService, RenderedEmail

console = Console()


def run_checkpoint(
    enriched_contacts: list[EnrichedContact],
    *,
    dry_run: bool = False,
) -> list[tuple[EnrichedContact, RenderedEmail]]:
    """
    Show the pre-send summary and ask for confirmation.

    Parameters
    ----------
    enriched_contacts:
        All contacts with verified emails ready to send.
    dry_run:
        If True, skip the confirmation prompt and return immediately.

    Returns
    -------
    List of (contact, rendered_email) pairs — only the contacts the user
    confirmed should be sent (i.e., all of them if they typed "yes").

    Raises
    ------
    AbortedByUser
        If the user types anything other than "yes".
    """
    email_service = EmailService()
    pairs: list[tuple[EnrichedContact, RenderedEmail]] = [
        (c, email_service.render(c)) for c in enriched_contacts
    ]

    _print_summary(pairs)

    if dry_run:
        console.print(
            Panel(
                "[bold yellow]DRY-RUN mode — emails will NOT be sent.[/bold yellow]",
                expand=False,
            )
        )
        return pairs

    _print_preview(pairs[:3])  # show first 3 email previews

    console.print()
    console.rule("[bold red]⚠  POINT OF NO RETURN[/bold red]")
    console.print(
        f"\n[bold]About to send [green]{len(pairs)}[/green] emails.[/bold]\n"
        "Type [bold green]yes[/bold green] to confirm, "
        "anything else to abort:\n"
    )

    user_input = input("→ ").strip().lower()

    if user_input != "yes":
        raise AbortedByUser(
            f"User aborted at checkpoint (entered: '{user_input}')"
        )

    console.print("\n[bold green]✓ Confirmed — launching email send...[/bold green]\n")
    return pairs


# ── Private helpers ───────────────────────────────────────────────────────────

def _print_summary(pairs: list[tuple[EnrichedContact, RenderedEmail]]) -> None:
    """Render the high-level counts panel."""
    companies = len({p[0].contact.company_domain for p in pairs})

    console.print()
    console.rule("[bold cyan]📋  Pre-Send Summary[/bold cyan]")

    stats = Table(show_header=False, box=box.SIMPLE, padding=(0, 2))
    stats.add_column("Metric", style="bold")
    stats.add_column("Value", style="cyan")
    stats.add_row("Companies targeted", str(companies))
    stats.add_row("Contacts with verified email", str(len(pairs)))
    stats.add_row("Template variants", "A / B / C (auto-rotated)")
    console.print(stats)


def _print_preview(pairs: list[tuple[EnrichedContact, RenderedEmail]]) -> None:
    """Print subject + first 200 chars of body for the first N contacts."""
    console.print()
    console.rule("[bold cyan]📧  Email Previews (first 3)[/bold cyan]")

    for i, (contact, rendered) in enumerate(pairs, 1):
        text_preview = rendered.text_body[:220].replace("\n", " ") + "…"
        panel = Panel(
            f"[bold]To:[/bold]      {contact.first_name} {contact.contact.last_name or ''} "
            f"<{contact.email}>\n"
            f"[bold]Company:[/bold] {contact.company_name}\n"
            f"[bold]Title:[/bold]   {contact.title}\n"
            f"[bold]Subject:[/bold] {rendered.subject}\n\n"
            f"{text_preview}",
            title=f"[cyan]Preview {i} — Template {rendered.template_variant.upper()}[/cyan]",
            border_style="cyan",
            expand=False,
        )
        console.print(panel)
