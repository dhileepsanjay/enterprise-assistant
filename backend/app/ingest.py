"""Document upload + background processing.

Upload path:  validate file -> sha256 -> INSERT documents (status 'uploaded') -> return id immediately.
Worker path:  claim one row with FOR UPDATE SKIP LOCKED (status 'processing', lease) -> extract text ->
              chunk -> in ONE transaction: delete old chunks, insert new chunks, mark 'ready'.
              Any error -> 'failed' with a short message.

Because chunks + 'ready' commit together, a crash mid-document leaves no partial chunks. The row stays
'processing' with an expired lease and is picked up again (up to WORKER_MAX_ATTEMPTS).

No model key is needed here: chunks are indexed with Postgres full-text search (tsvector) AND with
vector embeddings from a local model (see embeddings.py). Neither uses the user's model key.
"""

import hashlib
import io
import logging
import threading
import time

from pypdf import PdfReader

from . import config, db, embeddings
from .chunking import chunk_text, title_from_filename
from .errors import AppError

log = logging.getLogger(__name__)

_wake = threading.Event()
_stop = threading.Event()

PUBLIC_COLUMNS = "id, owner_id, filename, content_type, size_bytes, status, error, chunk_count, created_at, updated_at"


def clean_filename(filename: str) -> str:
    """Keep only the base name (browsers may send a path), drop control characters, cap the length."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip() or "upload"
    if len(name) > 200:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 200 - len(ext) - 1] + "." + ext) if dot and len(ext) <= 10 else name[:200]
    return name


def detect_type(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        if not data.startswith(b"%PDF"):
            raise AppError(400, "invalid_file", "File has a .pdf name but is not a PDF.")
        return "application/pdf"
    if name.endswith(".txt"):
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise AppError(400, "invalid_file", "TXT file must be UTF-8 text.")
        return "text/plain"
    raise AppError(400, "unsupported_file_type", "Only .pdf and .txt files are accepted.")


def register_upload(owner_id: int | None, filename: str, data: bytes) -> tuple[dict, bool]:
    """Store the file and queue it. Returns (document, duplicate)."""
    if not data:
        raise AppError(400, "empty_file", "The file is empty.")
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise AppError(413, "file_too_large", f"Files must be at most {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    filename = clean_filename(filename)
    content_type = detect_type(filename, data)
    digest = hashlib.sha256(data).hexdigest()

    with db.admin_pool.connection() as conn:
        row = conn.execute(
            f"""INSERT INTO documents (owner_id, filename, content_type, size_bytes, sha256, content)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (owner_id, sha256) DO NOTHING
                RETURNING {PUBLIC_COLUMNS}""",
            (owner_id, filename, content_type, len(data), digest, data),
        ).fetchone()
        duplicate = row is None
        if duplicate:
            # Same user, same bytes: reuse the existing document; never create a second set of chunks.
            # If the earlier attempt failed, queue it again.
            row = conn.execute(
                f"""UPDATE documents
                       SET status = CASE WHEN status = 'failed' THEN 'uploaded' ELSE status END,
                           error = CASE WHEN status = 'failed' THEN NULL ELSE error END,
                           attempts = CASE WHEN status = 'failed' THEN 0 ELSE attempts END,
                           updated_at = now()
                     WHERE owner_id IS NOT DISTINCT FROM %s AND sha256 = %s
                 RETURNING {PUBLIC_COLUMNS}""",
                (owner_id, digest),
            ).fetchone()
    _wake.set()
    return row, duplicate


def extract_text(content_type: str, data: bytes) -> str:
    if content_type == "text/plain":
        return data.decode("utf-8")
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _claim() -> dict | None:
    with db.admin_pool.connection() as conn:
        return conn.execute(
            """UPDATE documents
                  SET status = 'processing', locked_at = now(), attempts = attempts + 1, updated_at = now()
                WHERE id = (
                    SELECT id FROM documents
                     WHERE status = 'uploaded'
                        OR (status = 'processing' AND locked_at < now() - make_interval(secs => %s))
                     ORDER BY created_at
                     FOR UPDATE SKIP LOCKED
                     LIMIT 1)
            RETURNING id, owner_id, filename, content_type, content, attempts""",
            (config.WORKER_LEASE_SECONDS,),
        ).fetchone()


def _fail(doc_id, message: str, attempt: int | None = None) -> None:
    """Mark failed. With `attempt`, only if that attempt still owns the document (see fencing in process())."""
    with db.admin_pool.connection() as conn:
        conn.execute(
            """UPDATE documents SET status = 'failed', error = %s, locked_at = NULL, updated_at = now()
                WHERE id = %s AND (%s::int IS NULL OR (attempts = %s AND status = 'processing'))""",
            (message[:300], doc_id, attempt, attempt),
        )


def process(doc: dict) -> None:
    if doc["attempts"] > config.WORKER_MAX_ATTEMPTS:
        _fail(doc["id"], attempt=doc["attempts"], message=f"Gave up after {config.WORKER_MAX_ATTEMPTS} attempts (worker kept stopping mid-document).")
        return
    if config.WORKER_DEMO_DELAY_SECONDS:
        time.sleep(config.WORKER_DEMO_DELAY_SECONDS)
    try:
        text = extract_text(doc["content_type"], bytes(doc["content"]))
    except Exception as e:  # pypdf raises many exception types for broken files
        _fail(doc["id"], f"Could not read the file: {type(e).__name__}", doc["attempts"])
        return
    chunks = chunk_text(text)
    if not chunks:
        _fail(doc["id"], "No extractable text (is this a scanned PDF?)", doc["attempts"])
        return

    title = title_from_filename(doc["filename"])
    try:
        # Embedded before the transaction: slow CPU work shouldn't hold database locks.
        vectors = embeddings.embed_passages([f"{title}\n{c}" for c in chunks])
    except Exception as e:
        _fail(doc["id"], f"Embedding failed: {type(e).__name__}", doc["attempts"])
        return
    vectors = vectors or [None] * len(chunks)   # embeddings disabled -> keyword search only

    with db.admin_pool.connection() as conn:
        with conn.transaction():
            # Fencing: lock the row and check we still own this attempt. If our lease expired and another
            # worker reclaimed the document, its attempt number is higher and we must not write anything.
            current = conn.execute(
                "SELECT attempts, status FROM documents WHERE id = %s FOR UPDATE", (doc["id"],)
            ).fetchone()
            if current is None or current["attempts"] != doc["attempts"] or current["status"] != "processing":
                log.warning("document %s was reclaimed by another worker; discarding this attempt", doc["id"])
                return
            conn.execute("DELETE FROM chunks WHERE document_id = %s", (doc["id"],))
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks (document_id, owner_id, chunk_index, title, content, embedding)"
                    " VALUES (%s, %s, %s, %s, %s, %s::vector)",
                    [(doc["id"], doc["owner_id"], i, title, c, v) for i, (c, v) in enumerate(zip(chunks, vectors))],
                )
            conn.execute(
                """UPDATE documents SET status = 'ready', error = NULL, chunk_count = %s,
                          locked_at = NULL, updated_at = now() WHERE id = %s""",
                (len(chunks), doc["id"]),
            )
    log.info("document %s ready (%d chunks)", doc["id"], len(chunks))


def backfill_embeddings(batch: int = 64) -> int:
    """Embed chunks stored without a vector (created before vectors were enabled, or while the model was down)."""
    if not embeddings.available():
        return 0
    done = 0
    while True:
        with db.admin_pool.connection() as conn:
            rows = conn.execute(
                "SELECT id, title, content FROM chunks WHERE embedding IS NULL ORDER BY id LIMIT %s", (batch,)
            ).fetchall()
            if not rows:
                return done
            vectors = embeddings.embed_passages([f"{r['title']}\n{r['content']}" for r in rows])
            with conn.cursor() as cur:
                cur.executemany(
                    "UPDATE chunks SET embedding = %s::vector WHERE id = %s",
                    [(v, r["id"]) for v, r in zip(vectors, rows)],
                )
        done += len(rows)


def worker_loop() -> None:
    log.info("ingest worker started")
    try:
        n = backfill_embeddings()
        if n:
            log.info("backfilled embeddings for %d chunks", n)
    except Exception:
        log.exception("embedding backfill failed; continuing with keyword search for those chunks")
    while not _stop.is_set():
        try:
            doc = _claim()
            if doc is None:
                _wake.wait(config.WORKER_POLL_SECONDS)
                _wake.clear()
                continue
            try:
                process(doc)
            except Exception:
                log.exception("unexpected error processing document %s", doc["id"])
                _fail(doc["id"], "Internal error while processing the document.", doc["attempts"])
        except Exception:
            log.exception("worker loop error; retrying")
            time.sleep(config.WORKER_POLL_SECONDS)


def start_worker() -> threading.Thread:
    t = threading.Thread(target=worker_loop, name="ingest-worker", daemon=True)
    t.start()
    return t


def stop_worker() -> None:
    _stop.set()
    _wake.set()


def seed_shared_documents() -> None:
    """Load documents/*.txt|pdf as shared company policies through the same upload path (owner NULL)."""
    if not config.SHARED_DOCUMENTS_DIR.is_dir():
        log.warning("shared documents dir %s not found", config.SHARED_DOCUMENTS_DIR)
        return
    for path in sorted(config.SHARED_DOCUMENTS_DIR.iterdir()):
        if path.suffix.lower() in (".txt", ".pdf"):
            register_upload(None, path.name, path.read_bytes())
