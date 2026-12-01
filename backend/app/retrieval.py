"""Search document chunks with Postgres full-text search, filtered to what this user may see."""

import re

from . import config, db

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


def search(user_id: int, query: str, k: int | None = None) -> list[dict]:
    k = k or config.RETRIEVAL_TOP_K
    tsq = to_tsquery_text(query)
    if not tsq:
        return []
    with db.admin_pool.connection() as conn:
        rows = conn.execute(
            """SELECT c.id, d.filename AS document, c.chunk_index, c.content,
                      ts_rank_cd(c.tsv, q) AS score
                 FROM chunks c
                 JOIN documents d ON d.id = c.document_id
                 CROSS JOIN to_tsquery('english', %s) AS q
                WHERE c.tsv @@ q
                  AND d.status = 'ready'
                  AND (c.owner_id IS NULL OR c.owner_id = %s)
                ORDER BY score DESC, c.id
                LIMIT %s""",
            (tsq, user_id, k),
        ).fetchall()
    if not rows:
        return []
    # Drop weak tail matches (e.g. a chunk that only shares the word "order").
    top = rows[0]["score"]
    rows = [r for r in rows if r["score"] >= top * 0.2]
    for r in rows:
        r["suspicious"] = bool(_INJECTION_PATTERNS.search(r["content"]))
    return rows


def visible_document_titles(user_id: int, limit: int = 50) -> list[str]:
    with db.admin_pool.connection() as conn:
        rows = conn.execute(
            """SELECT filename FROM documents
                WHERE status = 'ready' AND (owner_id IS NULL OR owner_id = %s)
                ORDER BY owner_id NULLS FIRST, created_at LIMIT %s""",
            (user_id, limit),
        ).fetchall()
    return [r["filename"] for r in rows]
