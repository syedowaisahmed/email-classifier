import json

import httpx

from shah_cli.config.settings import settings


def embed(text: str) -> list[float] | None:
    """Generate an embedding vector for a piece of text via Ollama.

    Uses the nomic-embed-text model (or whatever is configured in settings).
    Returns a list of floats (the vector), or None if Ollama is unreachable.

    The vector length depends on the model:
    - nomic-embed-text:   768 dimensions
    - mxbai-embed-large: 1024 dimensions

    Args:
        text: Plain text to embed. Should be clean (no HTML).
              Truncated internally to avoid token limit issues.
    """
    if not text or not text.strip():
        return None

    # Truncate to ~1500 chars — embedding models have token limits too,
    # and longer text doesn't meaningfully improve search quality.
    text = text[:1500]

    payload = {
        "model": settings.ollama_embed_model,
        "prompt": text,
    }

    try:
        response = httpx.post(
            f"{settings.ollama_base_url}/api/embeddings",
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        return response.json()["embedding"]

    except httpx.ConnectError:
        print(f"[warning] Ollama not reachable for embeddings at {settings.ollama_base_url}")
        return None
    except (httpx.HTTPStatusError, KeyError) as e:
        print(f"[warning] Embedding failed: {e}")
        return None


def vector_to_json(vector: list[float]) -> str:
    """Serialise a vector to a compact JSON string for SQLite storage."""
    # separators=(",", ":") removes all whitespace — smallest possible string
    return json.dumps(vector, separators=(",", ":"))


def json_to_vector(json_str: str) -> list[float]:
    """Deserialise a vector from the JSON string stored in SQLite."""
    return json.loads(json_str)
