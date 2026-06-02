from dataclasses import dataclass

from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn

from shah_cli.classifiers import html_cleaner, ollama_classifier, ranking_engine, rule_engine
from shah_cli.extractors import action_extractor
from shah_cli.models.email import Category, Importance
from shah_cli.storage.database import (
    ClassificationRecord,
    EmailRecord,
    get_unclassified_emails,
    init_db,
    save_classification,
)

console = Console()

# Fallback values used when both rule engine and Ollama fail or are skipped
_FALLBACK_CATEGORY = Category.INFO_ONLY.value
_FALLBACK_IMPORTANCE = Importance.LOW.value


@dataclass
class ClassifyResult:
    """Summary of a classify run — returned to the CLI."""
    processed: int
    rule_classified: int    # handled by rule engine (fast path)
    ai_classified: int      # handled by Ollama (slow path)
    fallback: int           # neither worked — stored as info_only/low
    skipped: int            # no unclassified emails found


def _merge_urls(ollama_urls: list[str], extracted_urls: list[str]) -> list[str]:
    """Combine URLs from Ollama and the action extractor, deduped."""
    seen: set[str] = set()
    merged = []
    for url in ollama_urls + extracted_urls:
        if url and url not in seen:
            seen.add(url)
            merged.append(url)
    return merged


def _merge_actions(ollama_actions: list[str], extractor_labels: list[str]) -> list[str]:
    """Combine plain-English actions from Ollama with typed labels from extractor."""
    # Ollama gives: ["Review PR #42", "Reply before Thursday"]
    # Extractor gives: ["[github-pr] https://...", "[jira-key] PROJ-123"]
    # Together they give the report a richer picture.
    seen: set[str] = set()
    merged = []
    for item in ollama_actions + extractor_labels:
        if item and item not in seen:
            seen.add(item)
            merged.append(item)
    return merged


def _classify_one(record: EmailRecord) -> tuple[ClassificationRecord, bool, bool]:
    """Run the full classification pipeline for a single email.

    Returns a ClassificationRecord ready to be saved, even if every
    component fails (falls back to info_only / low).
    """
    # Step 1 — Clean the HTML body
    clean_body = html_cleaner.clean_html(record.body)

    # Step 2 — Extract action URLs (runs regardless of classification path)
    extraction = action_extractor.extract(clean_body)

    # Step 3 — Rule engine fast path
    rule_result = rule_engine.classify(record.subject, clean_body)

    category = _FALLBACK_CATEGORY
    importance = _FALLBACK_IMPORTANCE
    summary = ""
    ollama_actions: list[str] = []
    ollama_urls: list[str] = []
    used_ai = False
    used_fallback = False

    if rule_result.category is not None:
        # Rule engine was confident — use its category
        category = rule_result.category.value
        importance = Importance.MEDIUM.value   # rules don't produce importance
    else:
        # Step 4 — Ollama slow path (only for ambiguous emails)
        ai_result = ollama_classifier.classify(record.subject, clean_body)

        if ai_result is not None:
            category = ai_result.category
            importance = ai_result.importance
            summary = ai_result.summary
            ollama_actions = ai_result.actions
            ollama_urls = ai_result.urls
            used_ai = True
        else:
            # Both paths failed — use fallback
            used_fallback = True

    # Step 5 — Merge actions and URLs from both sources
    all_urls = _merge_urls(ollama_urls, extraction.urls)
    all_actions = _merge_actions(ollama_actions, extraction.labels)

    # Step 6 — Rank
    rank_result = ranking_engine.rank(
        category=category,
        importance=importance,
        sender=record.sender,
        subject=record.subject,
        clean_body=clean_body,
        action_labels=[a.label for a in extraction.actions],
    )

    return ClassificationRecord(
        email_id=record.id,
        category=category,
        importance=importance,
        summary=summary,
        # Store as newline-separated strings (SQLite has no array type)
        actions="\n".join(all_actions),
        urls="\n".join(all_urls),
        score=rank_result.score,
        rank=rank_result.rank,
    ), used_ai, used_fallback


def run_classify() -> ClassifyResult:
    """Classify all unclassified emails in the local database.

    Fetches unclassified emails, runs each through the full pipeline,
    persists results, and returns a summary for the CLI to display.
    """
    init_db()

    emails = get_unclassified_emails()
    if not emails:
        return ClassifyResult(
            processed=0, rule_classified=0,
            ai_classified=0, fallback=0, skipped=1,
        )

    rule_count = 0
    ai_count = 0
    fallback_count = 0

    # BarColumn + MofNCompleteColumn gives "━━━━━━━━  7/23" style progress
    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("Classifying emails…", total=len(emails))

        for record in emails:
            classification, used_ai, used_fallback = _classify_one(record)
            save_classification(classification)

            if used_fallback:
                fallback_count += 1
            elif used_ai:
                ai_count += 1
            else:
                rule_count += 1

            progress.advance(task)

    return ClassifyResult(
        processed=len(emails),
        rule_classified=rule_count,
        ai_classified=ai_count,
        fallback=fallback_count,
        skipped=0,
    )
