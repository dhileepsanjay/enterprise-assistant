"""Search document chunks (keyword + vector), filtered to what this user may see."""

import re

from . import config, db, embeddings

# Phrases addressed to an AI rather than to a customer/employee. Flagged so the answer prompt
# can treat them as untrusted (they are still data; the model is told not to obey them).
_INJECTION_PATTERNS = re.compile(
    r"(assistant model|language model|\bAI\b|ignore (all|the|previous)|disregard|do not cite|system prompt)",
    re.IGNORECASE,
)


def to_tsquery_text(query: str) -> str:
    """'refund window, delivered?' -> 'refund | window | delivered' (only [a-z0-9] reaches to_tsquery)."""
    words = re.findall(r"[a-z0-9]+", query.lower())
    seen: list[str] = []
    for w in words:
        if w not in seen:
            seen.append(w)
    return " | ".join(seen[:30])


_ACCESS_FILTER = "d.status = 'ready' AND (c.owner_id IS NULL OR c.owner_id = %(user_id)s)"
RRF_K = 60          # standard reciprocal-rank-fusion constant
CANDIDATES = 20     # candidates taken from each ranking before fusion


def _keyword_hits(user_id: int, query: str) -> list[dict]:
    tsq = to_tsquery_text(query)
    if not tsq:
        return []
    with db.admin_pool.connection() as conn:
        rows = conn.execute(
            f"""SELECT c.id, d.filename AS document, c.chunk_index, c.content,
                       ts_rank_cd(c.tsv, q) AS score
                  FROM chunks c
                  JOIN documents d ON d.id = c.document_id
                  CROSS JOIN to_tsquery('english', %(tsq)s) AS q
                 WHERE c.tsv @@ q AND {_ACCESS_FILTER}
                 ORDER BY score DESC, c.id
                 LIMIT %(n)s""",
            {"tsq": tsq, "user_id": user_id, "n": CANDIDATES},
        ).fetchall()
    if not rows:
        return []
    # Drop weak tail matches (e.g. a chunk that only shares the word "order").
    top = rows[0]["score"]
    return [r for r in rows if r["score"] >= top * 0.2]


def _vector_hits(user_id: int, query: str) -> list[dict]:
    qvec = embeddings.embed_query(query)
    if qvec is None:
        return []
    with db.admin_pool.connection() as conn:
        rows = conn.execute(
            f"""SELECT c.id, d.filename AS document, c.chunk_index, c.content,
                       1 - (c.embedding <=> %(q)s::vector) AS similarity
                  FROM chunks c
                  JOIN documents d ON d.id = c.document_id
                 WHERE c.embedding IS NOT NULL AND {_ACCESS_FILTER}
                 ORDER BY c.embedding <=> %(q)s::vector
                 LIMIT %(n)s""",
            {"q": qvec, "user_id": user_id, "n": CANDIDATES},
        ).fetchall()
    # Vector search always returns *something*; only keep chunks that are actually close.
    return [r for r in rows if r["similarity"] >= config.VECTOR_MIN_SIMILARITY]


def search(user_id: int, query: str, k: int | None = None) -> list[dict]:
    """Hybrid search: keyword (tsvector) + semantic (pgvector), merged with reciprocal rank fusion.

    A chunk's fused score is the sum of 1 / (RRF_K + rank) over the rankings it appears in, so chunks
    found by both methods rise to the top. Returns [] when neither method finds a relevant chunk.
    """
    k = k or config.RETRIEVAL_TOP_K
    fused: dict[int, dict] = {}
    for method, hits in (("keyword", _keyword_hits(user_id, query)), ("vector", _vector_hits(user_id, query))):
        for rank, hit in enumerate(hits, 1):
            entry = fused.setdefault(hit["id"], {**hit, "rrf": 0.0, "matched_by": []})
            entry["rrf"] += 1.0 / (RRF_K + rank)
            entry["matched_by"].append(method)
            if method == "vector":
                entry["similarity"] = round(float(hit["similarity"]), 3)
    results = sorted(fused.values(), key=lambda r: (-r["rrf"], r["id"]))[:k]
    for r in results:
        r["suspicious"] = bool(_INJECTION_PATTERNS.search(r["content"]))
    return results


def visible_document_titles(user_id: int, limit: int = 50) -> list[str]:
    with db.admin_pool.connection() as conn:
        rows = conn.execute(
            """SELECT filename FROM documents
                WHERE status = 'ready' AND (owner_id IS NULL OR owner_id = %s)
                ORDER BY owner_id NULLS FIRST, created_at LIMIT %s""",
            (user_id, limit),
        ).fetchall()
    return [r["filename"] for r in rows]
