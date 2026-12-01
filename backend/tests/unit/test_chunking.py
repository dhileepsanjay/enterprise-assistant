from pathlib import Path

from app.chunking import MAX_CHARS, chunk_text, title_from_filename
from app.retrieval import to_tsquery_text

DOCS = Path(__file__).resolve().parents[3] / "documents"


def test_policy_documents_chunk_within_limit():
    for path in DOCS.glob("*.txt"):
        chunks = chunk_text(path.read_text())
        assert chunks, path.name
        assert all(len(c) <= MAX_CHARS for c in chunks), path.name


def test_numbered_clause_never_split():
    text = (DOCS / "shipping-policy.txt").read_text()
    clause = "1. A pending order is dispatched within 5 business days of the order date."
    assert any(clause in c for c in chunk_text(text))


def test_overlap_carries_last_line():
    lines = [f"{i}. " + "x" * 150 for i in range(1, 12)]
    chunks = chunk_text("\n".join(lines))
    assert len(chunks) > 1
    for prev, nxt in zip(chunks, chunks[1:]):
        assert nxt.split("\n")[0] == prev.split("\n")[-1]


def test_long_paragraph_is_split():
    text = " ".join(["This is a sentence about refunds."] * 100)
    chunks = chunk_text(text)
    assert len(chunks) > 1 and all(len(c) <= MAX_CHARS for c in chunks)


def test_empty_text():
    assert chunk_text("  \n\n ") == []


def test_title():
    assert title_from_filename("refund-policy.txt") == "refund policy"


def test_tsquery_sanitised():
    assert to_tsquery_text("refund window; DROP TABLE x' | !") == "refund | window | drop | table | x"
    assert to_tsquery_text("!!!") == ""


def test_question_filler_dropped_only_when_asked():
    assert to_tsquery_text("What does xyzzy mean?", drop_filler=True) == "what | does | xyzzy"
    assert "mean" in to_tsquery_text("What does xyzzy mean?")
