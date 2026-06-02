import json
import re

import httpx
from pydantic import BaseModel, ValidationError

from shah_cli.config.settings import settings
from shah_cli.models.email import Category, Importance

# ---------------------------------------------------------------------------
# System prompt — this is the most important part of the classifier.
# It tells the model exactly what to do and what shape to return.
# Be explicit: vague prompts produce vague outputs.
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT = """You are an email classification assistant. Analyse the email and respond with ONLY a valid JSON object — no explanation, no markdown, no code fences.

Use this exact schema:
{
  "category": one of "actionable" | "important" | "invitation" | "info_only",
  "importance": integer 1-4 where 1=low, 2=medium, 3=high, 4=urgent,
  "summary": "one or two sentence plain-english summary of what this email is about",
  "actions": ["list of concrete action items the recipient needs to take, if any"],
  "urls": ["any relevant URLs found in the email body, if any"]
}

Definitions:
- actionable: the recipient must DO something (review, approve, reply, attend)
- important: high-stakes info (incident, outage, security, executive comms) but may not need action
- invitation: meeting invite, event, or calendar request
- info_only: newsletter, digest, FYI, notification requiring no action

Be concise. actions and urls should be empty lists [] if none apply."""


class OllamaResponse(BaseModel):
    """Pydantic model that validates the JSON Ollama returns.

    Using strict field names matching the prompt schema ensures
    any deviation from the schema is caught immediately.
    """
    category: str
    importance: int
    summary: str
    actions: list[str] = []
    urls: list[str] = []


def _extract_json(text: str) -> str:
    """Pull out the first {...} block from the model response.

    Even with format=json, some models wrap output in markdown fences
    or add a preamble. This extracts the raw JSON object defensively.
    """
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return match.group()
    return text   # return as-is and let json.loads raise the error


def classify(subject: str, clean_body: str) -> OllamaResponse | None:
    """Send an email to Ollama for classification.

    Returns an OllamaResponse on success, None if Ollama is unreachable
    or returns malformed output (caller should fall back gracefully).

    Args:
        subject:    Email subject line.
        clean_body: Plain text body from html_cleaner.clean_html().
    """
    user_message = f"Subject: {subject}\n\nBody:\n{clean_body}"

    payload = {
        "model": settings.ollama_model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",   "content": user_message},
        ],
        "format": "json",    # Ollama JSON mode — constrains output to valid JSON
        "stream": False,     # wait for full response before returning
        "options": {
            "temperature": 0.1,   # low temp = more deterministic, fewer hallucinations
            "num_predict": 300,   # max tokens for the response — JSON is compact
        },
        "think": False,           # disable qwen3 thinking mode — we need direct JSON
    }

    try:
        response = httpx.post(
            f"{settings.ollama_base_url}/api/chat",
            json=payload,
            timeout=60,   # classification can take up to ~10s on CPU, 60s is safe
        )
        response.raise_for_status()

    except httpx.ConnectError:
        # Ollama is not running — caller handles this
        print("[warning] Ollama is not reachable at", settings.ollama_base_url)
        return None
    except httpx.HTTPStatusError as e:
        print(f"[warning] Ollama returned HTTP {e.response.status_code}")
        return None

    # Parse the response envelope — Ollama wraps the model output in a dict
    raw_content = response.json()["message"]["content"]

    try:
        json_str = _extract_json(raw_content)
        data = json.loads(json_str)
        result = OllamaResponse(**data)

        # Validate category is one we recognise — coerce to info_only if not
        valid_categories = {c.value for c in Category}
        if result.category not in valid_categories:
            result.category = Category.INFO_ONLY.value

        # Clamp importance to 1-4 range
        result.importance = max(1, min(4, result.importance))

        return result

    except (json.JSONDecodeError, ValidationError, KeyError) as e:
        print(f"[warning] Could not parse Ollama response: {e}")
        print(f"[debug]   Raw content: {raw_content[:200]}")
        return None
