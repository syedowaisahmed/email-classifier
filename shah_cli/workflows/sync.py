from dataclasses import dataclass

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from shah_cli.connectors.imap_connector import fetch_emails_sync
from shah_cli.storage.database import EmailRecord, init_db, save_email

console = Console()


@dataclass
class SyncResult:
    """What happened during a sync run — returned to the CLI for display."""
    fetched: int    # total emails returned by Graph API
    saved: int      # new emails written to DB
    skipped: int    # already existed in DB


def run_sync(days: int = 3) -> SyncResult:
    """Fetch emails from the last N days and persist any new ones to SQLite.

    Steps:
    1. Ensure DB tables exist (safe to call repeatedly).
    2. Fetch emails from Graph API with a Rich spinner for feedback.
    3. Save each email — save_email() returns True if new, False if duplicate.
    4. Return a SyncResult the CLI can display.
    """
    init_db()

    # --- Fetch ---
    # The spinner gives visual feedback during the network call,
    # which can take several seconds depending on mailbox size.
    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]Fetching emails from Microsoft 365…"),
        transient=True,   # clears the spinner line once done
    ) as progress:
        progress.add_task("fetch", total=None)  # indeterminate spinner
        emails = fetch_emails_sync(days=days)

    console.print(
        f"[green]✓[/green] Fetched [bold]{len(emails)}[/bold] email(s) "
        f"from the last {days} day(s)."
    )

    if not emails:
        return SyncResult(fetched=0, saved=0, skipped=0)

    # --- Persist ---
    saved = 0
    skipped = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]Saving to local database…"),
        transient=True,
    ) as progress:
        progress.add_task("save", total=None)

        for email in emails:
            record = EmailRecord(
                id=email.id,
                sender=email.sender,
                subject=email.subject,
                body=email.body,
                received_at=email.received_at,
                is_read=email.is_read,
                conversation_id=email.conversation_id,
            )
            if save_email(record):
                saved += 1
            else:
                skipped += 1

    return SyncResult(fetched=len(emails), saved=saved, skipped=skipped)
