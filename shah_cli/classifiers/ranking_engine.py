import re
from dataclasses import dataclass

from shah_cli.models.email import Category, Importance

# ---------------------------------------------------------------------------
# Score adjustments per signal
# Positive = raises priority, negative = lowers priority
# ---------------------------------------------------------------------------

# Base score each category contributes
_CATEGORY_BASE: dict[str, int] = {
    Category.ACTIONABLE.value: 30,
    Category.IMPORTANT.value:  25,
    Category.INVITATION.value: 15,
    Category.INFO_ONLY.value:  0,
}

# Each importance level adds on top of the category base
_IMPORTANCE_BONUS: dict[int, int] = {
    Importance.LOW.value:    0,
    Importance.MEDIUM.value: 10,
    Importance.HIGH.value:   20,
    Importance.URGENT.value: 35,
}

# Bonus points per extracted action type
_ACTION_TYPE_BONUS: dict[str, int] = {
    "github-pr":   15,
    "gitlab-mr":   15,
    "jira":        12,
    "jira-key":    10,
    "confluence":   8,
    "teams":       12,   # meeting link = something to attend
    "zoom":        12,
    "link":         5,
}

# Time-sensitive keywords in subject or body — each match adds urgency
_URGENCY_PATTERNS: list[tuple[str, int]] = [
    (r"\basap\b",                      20),
    (r"\burgent\b",                    20),
    (r"\bby eod\b",                    15),
    (r"\bby end of (day|week)\b",      15),
    (r"\btoday\b",                     12),
    (r"\btomorrow\b",                   8),
    (r"\bdeadline\b",                  12),
    (r"\boverdue\b",                   20),
    (r"\bblocking\b",                  15),
    (r"\baction required\b",           15),
]
_URGENCY_RE = [
    (re.compile(p, re.IGNORECASE), pts) for p, pts in _URGENCY_PATTERNS
]

# Sender patterns that should lower the score — automated / marketing senders
_NOISE_SENDER_RE = re.compile(
    r"(?:noreply|no-reply|donotreply|do-not-reply|alerts?@|notifications?@"
    r"|newsletter|digest|marketing|info@|support@|help@)",
    re.IGNORECASE,
)

# Score → rank label thresholds
_THRESHOLDS = [
    (80, "urgent"),
    (60, "high"),
    (40, "medium"),
    (0,  "low"),
]


@dataclass
class RankResult:
    """Output of the ranking engine for a single email."""
    score: int
    rank: str       # "urgent" | "high" | "medium" | "low"
    breakdown: dict[str, int]   # score components — useful for debugging


def rank(
    category: str,
    importance: int,
    sender: str,
    subject: str,
    clean_body: str,
    action_labels: list[str],
) -> RankResult:
    """Compute a priority score and rank label for a classified email.

    Args:
        category:      One of the Category enum values.
        importance:    Integer 1–4 from Ollama or rule engine.
        sender:        Raw sender email address.
        subject:       Email subject line.
        clean_body:    Plain text body from html_cleaner.
        action_labels: Labels from action_extractor (e.g. ["jira-key", "teams"]).

    Returns:
        RankResult with numeric score, rank label, and score breakdown.
    """
    breakdown: dict[str, int] = {}

    # --- 1. Category base score ---
    cat_score = _CATEGORY_BASE.get(category, 0)
    breakdown["category"] = cat_score

    # --- 2. Importance bonus ---
    imp_score = _IMPORTANCE_BONUS.get(importance, 0)
    breakdown["importance"] = imp_score

    # --- 3. Action type bonuses ---
    # Each unique action type gets its bonus once — finding 5 Jira keys
    # doesn't mean the email is 5x more important than one with 1 key.
    seen_types: set[str] = set()
    action_score = 0
    for label in action_labels:
        if label not in seen_types and label in _ACTION_TYPE_BONUS:
            action_score += _ACTION_TYPE_BONUS[label]
            seen_types.add(label)
    breakdown["actions"] = action_score

    # --- 4. Time-sensitivity scan ---
    text = f"{subject} {clean_body}"
    urgency_score = 0
    for pattern, pts in _URGENCY_RE:
        if pattern.search(text):
            urgency_score += pts
    # Cap urgency contribution — avoids runaway scores on very spammy text
    urgency_score = min(urgency_score, 40)
    breakdown["urgency"] = urgency_score

    # --- 5. Noise sender penalty ---
    sender_score = 0
    if _NOISE_SENDER_RE.search(sender):
        sender_score = -25
    breakdown["sender"] = sender_score

    # --- 6. Info-only hard cap ---
    # An info-only email should never surface as urgent or high,
    # even if it contains urgency keywords (e.g. a newsletter with "URGENT SALE").
    total = cat_score + imp_score + action_score + urgency_score + sender_score
    if category == Category.INFO_ONLY.value:
        total = min(total, 35)   # caps at "low" regardless of other signals

    score = max(0, total)   # score is never negative

    # --- 7. Map score to rank label ---
    rank_label = "low"
    for threshold, label in _THRESHOLDS:
        if score >= threshold:
            rank_label = label
            break

    return RankResult(score=score, rank=rank_label, breakdown=breakdown)
