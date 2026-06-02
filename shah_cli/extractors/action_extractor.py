import re
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# URL patterns — ordered from most specific to least specific.
# More specific patterns are labelled with a type so the report can
# display "Jira ticket" instead of just "link".
# ---------------------------------------------------------------------------

# Matches bare Jira ticket keys like PROJECT-123 or PROJ-42
# \b word boundary ensures we don't match inside longer words
_JIRA_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")

# Full Jira browse URLs
_JIRA_URL_RE = re.compile(
    r"https?://[^\s\"'<>]*jira[^\s\"'<>]*/browse/[A-Z][A-Z0-9]+-\d+[^\s\"'<>]*",
    re.IGNORECASE,
)

# GitHub and GitLab pull requests / merge requests
_PR_RE = re.compile(
    r"https?://(?:github|gitlab)\.com/[^\s\"'<>]+/(?:pull|merge_requests)/\d+[^\s\"'<>]*",
    re.IGNORECASE,
)

# Confluence page URLs
_CONFLUENCE_RE = re.compile(
    r"https?://[^\s\"'<>]*confluence[^\s\"'<>]*/(?:pages|display)/[^\s\"'<>]+",
    re.IGNORECASE,
)

# Microsoft Teams meeting links
_TEAMS_RE = re.compile(
    r"https?://teams\.microsoft\.com/l/meetup-join/[^\s\"'<>]+",
    re.IGNORECASE,
)

# Zoom meeting links
_ZOOM_RE = re.compile(
    r"https?://(?:[a-z0-9-]+\.)?zoom\.us/j/[^\s\"'<>]+",
    re.IGNORECASE,
)

# Generic HTTPS links — catch-all, runs last
# Excludes common noise: tracking pixels, unsubscribe links, CDN assets
_GENERIC_URL_RE = re.compile(
    r"https://[^\s\"'<>]{10,}",   # at least 10 chars to skip tiny links
)

# Patterns whose URLs we actively want to skip — tracking / marketing noise
_NOISE_DOMAINS_RE = re.compile(
    r"(?:track\.|click\.|open\.|pixel\.|email\.|mail\.|links\.|cdn\.)"
    r"|(?:unsubscribe|optout|opt-out|manage-preferences)",
    re.IGNORECASE,
)


@dataclass
class ExtractedAction:
    """A single extracted URL with its type label."""
    url: str
    label: str   # e.g. "jira", "pr", "confluence", "teams", "zoom", "link"


@dataclass
class ExtractionResult:
    """All actions extracted from one email."""
    actions: list[ExtractedAction] = field(default_factory=list)

    @property
    def urls(self) -> list[str]:
        """Flat list of just the URLs — for storage."""
        return [a.url for a in self.actions]

    @property
    def labels(self) -> list[str]:
        """Human-readable action strings — for display and Ollama context."""
        return [f"[{a.label}] {a.url}" for a in self.actions]


def _is_noise(url: str) -> bool:
    """Return True if this URL is likely a tracking or marketing link."""
    return bool(_NOISE_DOMAINS_RE.search(url))


def _dedupe(actions: list[ExtractedAction]) -> list[ExtractedAction]:
    """Remove duplicate URLs, keeping the first occurrence of each."""
    seen: set[str] = set()
    result = []
    for action in actions:
        if action.url not in seen:
            seen.add(action.url)
            result.append(action)
    return result


def extract(clean_body: str) -> ExtractionResult:
    """Extract all action-worthy URLs from a cleaned email body.

    Runs each specific pattern first, then falls back to generic HTTPS.
    Generic matches that overlap with specific ones are dropped (dedupe).

    Args:
        clean_body: Plain text from html_cleaner.clean_html().

    Returns:
        ExtractionResult with labelled URLs, deduped and noise-filtered.
    """
    actions: list[ExtractedAction] = []

    # --- Specific patterns first ---
    for match in _JIRA_URL_RE.finditer(clean_body):
        url = match.group()
        if not _is_noise(url):
            actions.append(ExtractedAction(url=url, label="jira"))

    for match in _JIRA_KEY_RE.finditer(clean_body):
        key = match.group()
        # Store bare keys as-is — the report can hyperlink them if needed
        actions.append(ExtractedAction(url=key, label="jira-key"))

    for match in _PR_RE.finditer(clean_body):
        url = match.group()
        label = "gitlab-mr" if "gitlab" in url.lower() else "github-pr"
        actions.append(ExtractedAction(url=url, label=label))

    for match in _CONFLUENCE_RE.finditer(clean_body):
        url = match.group()
        if not _is_noise(url):
            actions.append(ExtractedAction(url=url, label="confluence"))

    for match in _TEAMS_RE.finditer(clean_body):
        actions.append(ExtractedAction(url=match.group(), label="teams"))

    for match in _ZOOM_RE.finditer(clean_body):
        actions.append(ExtractedAction(url=match.group(), label="zoom"))

    # --- Generic catch-all last ---
    for match in _GENERIC_URL_RE.finditer(clean_body):
        url = match.group()
        if not _is_noise(url):
            actions.append(ExtractedAction(url=url, label="link"))

    # Dedupe and cap at 10 — more than that is usually newsletter spam
    return ExtractionResult(actions=_dedupe(actions)[:10])
