from dataclasses import dataclass

import numpy as np
from sklearn.metrics.pairwise import cosine_similarity

from shah_cli.classifiers.html_cleaner import clean_html
from shah_cli.extractors.embeddings import embed, json_to_vector, vector_to_json
from shah_cli.storage.database import (
    EmailRecord,
    EmbeddingRecord,
    get_all_embeddings,
    get_all_emails,
    get_emails_without_embeddings,
    init_db,
    save_embedding,
)


@dataclass
class SearchResult:
    """A single search hit — the email and its similarity score."""
    email: EmailRecord
    similarity: float   # 0.0 to 1.0 — higher is more relevant


def embed_new_emails() -> int:
    """Generate and store embeddings for any emails that don't have one yet.

    Called automatically before a search so results are always fresh.
    Returns the count of newly embedded emails.
    """
    init_db()
    emails = get_emails_without_embeddings()
    count = 0

    for email in emails:
        clean = clean_html(email.body)
        # Embed subject + body together — subject carries strong signal
        text = f"{email.subject}\n\n{clean}"
        vector = embed(text)

        if vector is not None:
            save_embedding(EmbeddingRecord(
                email_id=email.id,
                vector=vector_to_json(vector),
                model="nomic-embed-text",
            ))
            count += 1

    return count


def search(query: str, top_k: int = 5, min_similarity: float = 0.3) -> list[SearchResult]:
    """Search emails by semantic similarity to a natural language query.

    Steps:
    1. Embed any new emails that haven't been embedded yet.
    2. Embed the query text.
    3. Load all stored vectors.
    4. Compute cosine similarity between query vector and every stored vector.
    5. Return the top_k results above min_similarity, sorted by score.

    Args:
        query:          Natural language search string.
        top_k:          Maximum number of results to return.
        min_similarity: Minimum cosine similarity threshold (0–1).
                        Results below this are too dissimilar to be useful.
    """
    init_db()

    # Step 1 — embed any unembedded emails silently before searching
    embed_new_emails()

    # Step 2 — embed the query
    query_vector = embed(query)
    if query_vector is None:
        return []

    # Step 3 — load all stored vectors
    embedding_records = get_all_embeddings()
    if not embedding_records:
        return []

    # Build a lookup from email_id → EmailRecord for the result display
    email_index = {e.id: e for e in get_all_emails(limit=1000)}

    # Step 4 — compute cosine similarity
    # Stack all stored vectors into a 2D matrix: shape (n_emails, n_dims)
    # sklearn's cosine_similarity expects 2D arrays.
    stored_vectors = np.array([
        json_to_vector(r.vector) for r in embedding_records
    ])
    query_matrix = np.array(query_vector).reshape(1, -1)

    # Returns a (1, n_emails) matrix — we take the single row
    similarities = cosine_similarity(query_matrix, stored_vectors)[0]

    # Step 5 — pair each score with its email and filter + sort
    results: list[SearchResult] = []
    for idx, record in enumerate(embedding_records):
        score = float(similarities[idx])
        if score >= min_similarity:
            email = email_index.get(record.email_id)
            if email:
                results.append(SearchResult(email=email, similarity=score))

    # Sort highest similarity first, return top_k
    results.sort(key=lambda r: r.similarity, reverse=True)
    return results[:top_k]
