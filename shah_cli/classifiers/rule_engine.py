import re
from dataclasses import dataclass, field

from shah_cli.models.email import Category

# ---------------------------------------------------------------------------
# Rule definitions
# Each entry is (pattern, points).
# Pattern is matched case-insensitively against the combined subject + body.
# Higher points = stronger signal for that category.
# ---------------------------------------------------------------------------

_INVITATION_RULES: list[tuple[str, int]] = [
    (r"\bmeeting\b", 15),
    (r"\binvite\b", 20),
    (r"\binvitation\b", 20),
    (r"\bcalendar\b", 15),
    (r"\bjoin\b.*\bmeeting\b", 20),       # "join the meeting"
    (r"\bscheduled?\b", 10),
    (r"\bstand[- ]?up\b", 15),
    (r"\bwebinar\b", 20),
    (r"\bzoom\b", 15),
    (r"\bteams meeting\b", 20),
    (r"\b\.ics\b", 25),                   # calendar attachment extension
    (r"\baccept\b.*\bdecline\b", 25),     # typical invite action buttons
    (r"\brsvp\b", 20),
]

_ACTIONABLE_RULES: list[tuple[str, int]] = [
    (r"\baction required\b", 30),
    (r"\bplease review\b", 25),
    (r"\bplease approve\b", 25),
    (r"\bdeadline\b", 20),
    (r"\bdue (by|date|today|tomorrow|friday)\b", 20),
    (r"\bby eod\b", 20),
    (r"\basap\b", 20),
    (r"\burgent\b", 25),
    (r"\bfollowup\b|\bfollow[- ]up\b", 15),
    (r"\bresponse (needed|required|requested)\b", 25),
    (r"\bapproval (needed|required|requested)\b", 25),
    (r"\bplease (send|submit|complete|fill|update)\b", 20),
    (r"\bcould you\b", 10),
    (r"\bcan you\b", 10),
    (r"\bpull request\b|\bpr #?\d+\b", 15),
    (r"\bjira\b|\bticket\b", 10),
]

_IMPORTANT_RULES: list[tuple[str, int]] = [
    (r"\bimportant\b", 15),
    (r"\bcritical\b", 20),
    (r"\bincident\b", 20),
    (r"\boutage\b", 25),
    (r"\bsecurity\b", 15),
    (r"\bbreaking\b", 15),
    (r"\bhigh priority\b", 20),
    (r"\bescalat\b", 20),
    (r"\bexecutive\b", 10),
    (r"\bboard\b", 10),
    (r"\bcompliance\b", 15),
    (r"\baudit\b", 15),
    (r"\bregulat\b", 15),
]

_INFO_ONLY_RULES: list[tuple[str, int]] = [
    (r"\bunsubscribe\b", 30),             # strongest newsletter signal
    (r"\bview (this email|in browser)\b", 25),
    (r"\bnewsletter\b", 25),
    (r"\bno.?reply\b", 20),              # noreply@ sender address
    (r"\bmarketing\b", 15),
    (r"\bpromotion\b", 15),
    (r"\byou('re| are) receiving this\b", 20),
    (r"\bdigest\b", 15),
    (r"\bweekly (update|summary|digest|roundup)\b", 20),
    (r"\bmonthly (update|summary|report)\b", 20),
    (r"\bfyi\b", 10),
    (r"\bfor your (information|awareness|records)\b", 15),
    (r"\bno action (required|needed)\b", 25),
]

# Compile all patterns once at module load time — regex compilation is
# expensive, matching is fast. Never compile inside a function that is
# called in a loop.
def _compile(rules: list[tuple[str, int]]) -> list[tuple[re.Pattern, int]]:
    return [(re.compile(pattern, re.IGNORECASE), points) for pattern, points in rules]

_COMPILED: dict[Category, list[tuple[re.Pattern, int]]] = {
    Category.INVITATION: _compile(_INVITATION_RULES),
    Category.ACTIONABLE: _compile(_ACTIONABLE_RULES),
    Category.IMPORTANT:  _compile(_IMPORTANT_RULES),
    Category.INFO_ONLY:  _compile(_INFO_ONLY_RULES),
}

# Minimum score for a category to "win" — below this we return None,
# meaning the rule engine is not confident enough and Ollama should decide.
_CONFIDENCE_THRESHOLD = 25


@dataclass
class RuleResult:
    """Output of the rule engine for a single email."""
    category: Category | None    # None means "not confident, send to Ollama"
    scores: dict[str, int]       # all category scores, useful for debugging
    matched_rules: list[str] = field(default_factory=list)   # which patterns fired


def classify(subject: str, clean_body: str) -> RuleResult:
    """Score an email against all rule sets and return the winning category.

    Args:
        subject:    Email subject line.
        clean_body: Plain text body — output of html_cleaner.clean_html().

    Returns:
        RuleResult with the winning category (or None if below threshold).
    """
    # Combine subject and body into one string to match against.
    # Subject gets repeated to give it more weight — a keyword in the
    # subject is a stronger signal than the same keyword buried in the body.
    text = f"{subject} {subject} {clean_body}".lower()

    scores: dict[str, int] = {cat.value: 0 for cat in Category}
    matched: list[str] = []

    for category, rules in _COMPILED.items():
        for pattern, points in rules:
            if pattern.search(text):
                scores[category.value] += points
                matched.append(f"{category.value}:{pattern.pattern}+{points}")

    # Find the highest scoring category
    best_category_value = max(scores, key=lambda k: scores[k])
    best_score = scores[best_category_value]

    if best_score < _CONFIDENCE_THRESHOLD:
        # Not enough signal — let Ollama handle it
        return RuleResult(category=None, scores=scores, matched_rules=matched)

    return RuleResult(
        category=Category(best_category_value),
        scores=scores,
        matched_rules=matched,
    )
