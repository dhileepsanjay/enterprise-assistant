"""Integration tests: real FastAPI app + real Postgres. Only the OpenAI call is replaced by a fake.

Run inside the api container (DATABASE_URL already points at the compose database):
    make test        or        docker compose exec api python -m pytest -q
"""

import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import config, db, llm

ALICE = {"Authorization": "Bearer alice-test-key-123"}
BOB = {"Authorization": "Bearer bob-test-key-456"}
MODEL = {"X-Model-Api-Key": "sk-test-not-a-real-key"}


def _db_reachable() -> bool:
    try:
        with psycopg.connect(config.DATABASE_URL, connect_timeout=3):
            return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def client():
    if not _db_reachable():
        pytest.skip("database not reachable; start it with `make up`")
    from app.main import app

    with psycopg.connect(config.DATABASE_URL) as conn:
        started = conn.execute("SELECT now()").fetchone()[0]
    with TestClient(app) as c:
        yield c
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
        conn.execute("DELETE FROM documents WHERE filename LIKE 'itest-%%'")
        # every /ask in the tests saved a chat; remove them so the test users' sidebars stay clean
        conn.execute("DELETE FROM conversations WHERE created_at >= %s", (started,))


class FakeLLM:
    """Stands in for llm.chat_json. Tests set .plan / .repair / .answer; every call is recorded."""

    def __init__(self):
        self.plan = None
        self.repair = None
        self.answer = {"answer": "stub answer [D1]", "cited": ["D1"], "missing": []}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, api_key, system, user):
        if system.startswith("You are the query planner"):
            kind, out = "plan", self.plan
        elif system.startswith("You fix"):
            kind, out = "repair", self.repair
        else:
            kind, out = "answer", self.answer
        self.calls.append((kind, user))
        return out

    def kinds(self):
        return [k for k, _ in self.calls]


@pytest.fixture
def fake_llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(llm, "chat_json", fake)
    return fake


def unique_text(label: str) -> str:
    return f"{label} {uuid.uuid4().hex}\n"


def upload(client, headers, filename, data: bytes):
    return client.post("/documents", headers=headers, files={"file": (filename, data)})


def wait_final(client, headers, doc_id, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        d = client.get(f"/documents/{doc_id}", headers=headers).json()
        if d["status"] in ("ready", "failed"):
            return d
        time.sleep(0.5)
    raise AssertionError(f"document {doc_id} did not finish: {d}")


def make_pdf(text: str) -> bytes:
    """Smallest valid one-page PDF with a line of text (no extra dependencies)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


__all__ = ["ALICE", "BOB", "MODEL", "db", "unique_text", "upload", "wait_final", "make_pdf"]
