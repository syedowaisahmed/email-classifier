import typer
from rich.console import Console

app = typer.Typer(
    name="shah-cli",
    help="Local-first AI-powered email intelligence CLI.",
    no_args_is_help=True,   # print help when called with no arguments
)
console = Console()


@app.command()
def sync(
    days: int = typer.Option(3, "--days", "-d", help="How many days back to fetch."),
):
    """Fetch emails from Microsoft 365 and store them locally."""
    from shah_cli.workflows.sync import run_sync

    result = run_sync(days=days)

    console.print(
        f"[bold green]Sync complete.[/bold green] "
        f"Saved [bold]{result.saved}[/bold] new, "
        f"skipped [bold]{result.skipped}[/bold] duplicates "
        f"([bold]{result.fetched}[/bold] total fetched)."
    )


@app.command()
def classify():
    """Classify all unclassified emails using rules and Ollama."""
    from shah_cli.workflows.classify import run_classify

    result = run_classify()

    if result.skipped:
        console.print("[yellow]No unclassified emails found.[/yellow] Run [bold]shah-cli sync[/bold] first.")
        return

    console.print(
        f"[bold green]Classify complete.[/bold green] "
        f"[bold]{result.processed}[/bold] processed — "
        f"[bold]{result.rule_classified}[/bold] by rules, "
        f"[bold]{result.ai_classified}[/bold] by Ollama, "
        f"[bold]{result.fallback}[/bold] fallback."
    )


@app.command()
def report(
    limit: int = typer.Option(50, "--limit", "-n", help="Max emails to show."),
):
    """Show all classified emails sorted by priority score."""
    from shah_cli.reports.generator import report_all
    report_all(limit=limit)


@app.command()
def actionable():
    """Show emails that require action, highest priority first."""
    from shah_cli.reports.generator import report_actionable
    report_actionable()


@app.command()
def invites():
    """Show meeting invitations and calendar requests."""
    from shah_cli.reports.generator import report_invites
    report_invites()


@app.command()
def summary():
    """Show a compact overview of your inbox by category and priority."""
    from shah_cli.reports.generator import report_summary
    report_summary()


@app.command()
def export(
    output_dir: str = typer.Option(".", "--out", "-o", help="Directory to save the PDF."),
):
    """Generate a comprehensive PDF report of all classified emails."""
    from shah_cli.reports.pdf_generator import generate_pdf

    with console.status("[bold blue]Generating PDF report…"):
        path = generate_pdf(output_dir=output_dir)

    console.print(f"[bold green]PDF saved:[/bold green] {path}")


@app.command()
def find(
    query: str = typer.Argument(..., help="Natural language search query."),
    top: int = typer.Option(5, "--top", "-n", help="Number of results to return."),
):
    """Search emails by meaning, not just keywords."""
    from shah_cli.workflows.search import search
    from shah_cli.reports.generator import report_search

    results = search(query, top_k=top)
    report_search(query, results)
