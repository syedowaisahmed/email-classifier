import re

from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Signature / footer sentinel patterns
# Everything after these lines is boilerplate we don't want to send to AI.
# We match case-insensitively and stop at the first match.
# ---------------------------------------------------------------------------
_SIGNATURE_PATTERNS = [
    r"^--\s*$",                          # standard sig delimiter "-- "
    r"^sent from (outlook|my iphone|mail)",
    r"^get outlook for",
    r"^confidentiality notice",
    r"^this (email|message) (and any attachments )?is intended",
    r"^disclaimer:",
    r"^caution:",
    r"^think before you print",
]
_SIGNATURE_RE = re.compile(
    "|".join(_SIGNATURE_PATTERNS), re.IGNORECASE | re.MULTILINE
)

# ---------------------------------------------------------------------------
# Quoted reply patterns — lines that start a forwarded / replied block.
# Everything from this line onward is prior conversation, not the new content.
# ---------------------------------------------------------------------------
_QUOTE_PATTERNS = [
    r"^-+\s*original message\s*-+",
    r"^-+\s*forwarded message\s*-+",
    r"^from:.*sent:.*to:",          # Outlook-style quote header
    r"^on .+ wrote:$",              # Gmail-style quote header
]
_QUOTE_RE = re.compile(
    "|".join(_QUOTE_PATTERNS), re.IGNORECASE | re.MULTILINE
)


def clean_html(raw: str) -> str:
    """Convert a raw HTML (or plain text) email body to clean plain text.

    Pipeline:
    1. Parse HTML with BeautifulSoup, remove <style> and <script> blocks.
    2. Extract visible text using BS4's get_text().
    3. Strip quoted replies and signatures.
    4. Normalise whitespace.
    5. Truncate to 2000 chars — enough context for Ollama, avoids huge tokens.
    """
    if not raw or not raw.strip():
        return ""

    # --- Step 1: Parse and remove invisible elements ---
    # "lxml" is the fastest BS4 parser — we installed it in pyproject.toml.
    soup = BeautifulSoup(raw, "lxml")

    # Remove tags whose content is never visible to the reader
    for tag in soup(["style", "script", "head", "meta", "link"]):
        tag.decompose()   # decompose() removes the tag AND its contents

    # Remove tracking pixels — <img> tags with width/height of 1 or 0
    for img in soup.find_all("img"):
        w = img.get("width", "")
        h = img.get("height", "")
        if str(w) in ("0", "1") or str(h) in ("0", "1"):
            img.decompose()

    # --- Step 2: Extract plain text ---
    # separator="\n" puts each block element on its own line.
    # strip=True removes leading/trailing whitespace from each chunk.
    text = soup.get_text(separator="\n", strip=True)

    # --- Step 3: Strip quoted replies ---
    # Find the earliest quote/forward marker and cut everything after it.
    match = _QUOTE_RE.search(text)
    if match:
        text = text[: match.start()]

    # --- Step 4: Strip signatures ---
    # Same approach — cut at the first signature marker.
    match = _SIGNATURE_RE.search(text)
    if match:
        text = text[: match.start()]

    # --- Step 5: Normalise whitespace ---
    # Collapse 3+ consecutive newlines to 2 (preserve paragraph breaks).
    # Strip lines that are just punctuation/symbols with no letters.
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        # Skip lines that are only non-word characters (e.g. "---", "***")
        if stripped and re.search(r"[a-zA-Z0-9]", stripped):
            lines.append(stripped)

    text = "\n".join(lines)

    # Collapse runs of 3+ blank lines to a single blank line
    text = re.sub(r"\n{3,}", "\n\n", text)

    # --- Step 6: Truncate ---
    # 2000 characters gives Ollama plenty of context without blowing
    # the token budget on huge email threads.
    return text[:2000].strip()
