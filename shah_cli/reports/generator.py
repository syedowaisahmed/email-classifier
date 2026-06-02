from __future__ import annotations

from typing import TYPE_CHECKING

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from shah_cli.workflows.search import SearchResult

from shah_cli.storage.database import (
    ClassificationRecord,
    EmailRecord,
    get_all_classifications,
    get_all_emails,
    get_classifications_by_category,
)

console = Console()

# Colour mapping for rank labels — shown consistently across all views
_RANK_STYLE: dict[str, str] = {
    "urgent": "bold red",
    "high":   "bold yellow",
    "medium": "bold cyan",
    "low":    "dim",
}

# Colour mapping for category labels
_CATEGORY_STYLE: dict[str, str] = {
    "actionable": "bold green",
    "important":  "bold magenta",
    "invitation": "bold blue",
    "info_only":  "dim",
}


def _rank_text(rank: str) -> Text:
    """Return a styled Rich Text for a rank label."""
    return Text(rank.upper(), style=_RANK_STYLE.get(rank, ""))


def _category_text(category: str) -> Text:
    """Return a styled Rich Text for a category label."""
    label = category.replace("_", " ")
    return Text(label, style=_CATEGORY_STYLE.get(category, ""))


def _build_email_index(limit: int = 200) -> dict[str, EmailRecord]:
    """Fetch emails and index by ID for O(1) lookup."""
    return {e.id: e for e in get_all_emails(limit=limit)}


def _truncate(text: str, max_len: int) -> str:
    """Shorten text with an ellipsis if it exceeds max_len."""
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def _actions_preview(actions_str: str, max_items: int = 2) -> str:
    """Return the first N action items from a newline-separated string."""
    if not actions_str:
        return ""
    items = [a for a in actions_str.split("\n") if a.strip()]
    preview = items[:max_items]
    remainder = len(items) - max_items
    result = "\n".join(preview)
    if remainder > 0:
        result += f"\n[dim]+{remainder} more[/dim]"
    return result


# ---------------------------------------------------------------------------
# Report views
# ---------------------------------------------------------------------------

def report_all(limit: int = 50) -> None:
    """Display all classified emails sorted by score descending."""
    classifications = get_all_classifications(limit=limit)
    if not classifications:
        console.print("[yellow]No classified emails yet.[/yellow] Run [bold]shah-cli classify[/bold] first.")
        return

    email_index = _build_email_index()

    table = Table(
        title=f"Email Report — {len(classifications)} emails",
        show_lines=True,
        highlight=True,
    )
    table.add_column("Rank",     style="bold",  width=8,  no_wrap=True)
    table.add_column("Score",    justify="right", width=6)
    table.add_column("Category", width=12)
    table.add_column("From",     width=22, no_wrap=True)
    table.add_column("Subject",  width=38)
    table.add_column("Summary / Actions", width=40)

    for c in classifications:
        email = email_index.get(c.email_id)
        sender  = _truncate(email.sender if email else c.email_id, 22)
        subject = _truncate(email.subject if email else "—", 38)

        # Show summary if we have one (Ollama path), otherwise show actions
        if c.summary:
            detail = _truncate(c.summary, 80)
        else:
            detail = _actions_preview(c.actions)

        table.add_row(
            _rank_text(c.rank),
            str(c.score),
            _category_text(c.category),
            sender,
            subject,
            detail,
        )

    console.print(table)


def report_actionable() -> None:
    """Display only actionable emails, highest priority first."""
    classifications = get_classifications_by_category("actionable")
    if not classifications:
        console.print("[yellow]No actionable emails found.[/yellow]")
        return

    email_index = _build_email_index()

    table = Table(
        title=f"Actionable Emails — {len(classifications)} items",
        show_lines=True,
        highlight=True,
    )
    table.add_column("Rank",    width=8,  no_wrap=True)
    table.add_column("Score",   justify="right", width=6)
    table.add_column("From",    width=24, no_wrap=True)
    table.add_column("Subject", width=40)
    table.add_column("Actions", width=45)

    for c in classifications:
        email   = email_index.get(c.email_id)
        sender  = _truncate(email.sender if email else c.email_id, 24)
        subject = _truncate(email.subject if email else "—", 40)
        actions = _actions_preview(c.actions, max_items=3)

        table.add_row(
            _rank_text(c.rank),
            str(c.score),
            sender,
            subject,
            actions,
        )

    console.print(table)


def report_invites() -> None:
    """Display only invitation emails."""
    classifications = get_classifications_by_category("invitation")
    if not classifications:
        console.print("[yellow]No invitations found.[/yellow]")
        return

    email_index = _build_email_index()

    table = Table(
        title=f"Invitations — {len(classifications)} items",
        show_lines=True,
        highlight=True,
    )
    table.add_column("Rank",    width=8,  no_wrap=True)
    table.add_column("From",    width=24, no_wrap=True)
    table.add_column("Subject", width=45)
    table.add_column("Links",   width=50)

    for c in classifications:
        email   = email_index.get(c.email_id)
        sender  = _truncate(email.sender if email else c.email_id, 24)
        subject = _truncate(email.subject if email else "—", 45)
        # Show meeting links prominently for invites
        links = _actions_preview(c.urls, max_items=2)

        table.add_row(_rank_text(c.rank), sender, subject, links)

    console.print(table)


def report_search(query: str, results: list[SearchResult]) -> None:
    """Display semantic search results."""
    if not results:
        console.print(f"[yellow]No results found for:[/yellow] [bold]{query}[/bold]")
        console.print("Try a broader query or run [bold]shah-cli sync[/bold] + [bold]shah-cli classify[/bold] first.")
        return

    table = Table(
        title=f'Search: "{query}" — {len(results)} result(s)',
        show_lines=True,
        highlight=True,
    )
    table.add_column("Match %",  justify="right", width=9)
    table.add_column("Rank",     width=8, no_wrap=True)
    table.add_column("From",     width=24, no_wrap=True)
    table.add_column("Subject",  width=45)
    table.add_column("Date",     width=12, no_wrap=True)

    for r in results:
        pct = f"{r.similarity * 100:.0f}%"
        # Colour the match % — green for strong, yellow for moderate
        match_style = "bold green" if r.similarity >= 0.6 else "yellow"
        date_str = r.email.received_at.strftime("%b %d %H:%M")

        table.add_row(
            f"[{match_style}]{pct}[/{match_style}]",
            Text("—", style="dim"),
            _truncate(r.email.sender, 24),
            _truncate(r.email.subject, 45),
            date_str,
        )

    console.print(table)


def report_summary() -> None:
    """Display a compact overview: counts per category and rank."""
    classifications = get_all_classifications(limit=1000)
    if not classifications:
        console.print("[yellow]No classified emails yet.[/yellow] Run [bold]shah-cli classify[/bold] first.")
        return

    # Tally counts
    by_category: dict[str, int] = {}
    by_rank: dict[str, int] = {}
    for c in classifications:
        by_category[c.category] = by_category.get(c.category, 0) + 1
        by_rank[c.rank]         = by_rank.get(c.rank, 0) + 1

    # Category breakdown table
    cat_table = Table(title="By Category", show_header=True, highlight=True)
    cat_table.add_column("Category", width=15)
    cat_table.add_column("Count",    justify="right", width=8)
    for cat in ["actionable", "important", "invitation", "info_only"]:
        count = by_category.get(cat, 0)
        cat_table.add_row(_category_text(cat), str(count))

    # Rank breakdown table
    rank_table = Table(title="By Priority", show_header=True, highlight=True)
    rank_table.add_column("Rank",  width=10)
    rank_table.add_column("Count", justify="right", width=8)
    for rank in ["urgent", "high", "medium", "low"]:
        count = by_rank.get(rank, 0)
        rank_table.add_row(_rank_text(rank), str(count))

    # Wrap both tables in a panel
    from rich.columns import Columns
    console.print(Panel(
        Columns([cat_table, rank_table], equal=True, expand=False),
        title=f"[bold]Inbox Summary[/bold] — {len(classifications)} classified emails",
        border_style="blue",
    ))
