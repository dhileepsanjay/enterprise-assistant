"""Local text embeddings for vector search (fastembed + ONNX, runs on CPU inside the container).

Why local: the brief forbids storing the user's model key, and background workers have no request to
borrow a key from. A local model needs no key at all, so uploads are embedded the moment they're
processed. If the model can't load, the app keeps working with keyword search only.
"""

import logging
import threading

from . import config

log = logging.getLogger(__name__)

_model = None
_lock = threading.Lock()
_failed = False


def _get_model():
    global _model, _failed
    if not config.EMBEDDINGS_ENABLED or _failed:
        return None
    if _model is None:
        with _lock:
            if _model is None and not _failed:
                try:
                    from fastembed import TextEmbedding

                    _model = TextEmbedding(config.EMBEDDING_MODEL, cache_dir=config.EMBEDDING_CACHE_DIR)
                    log.info("embedding model %s loaded", config.EMBEDDING_MODEL)
                except Exception:
                    _failed = True
                    log.exception("embedding model failed to load; falling back to keyword search only")
    return _model


def available() -> bool:
    return _get_model() is not None


def to_pgvector(vec) -> str:
    return "[" + ",".join(f"{float(x):.6f}" for x in vec) + "]"


def embed_passages(texts: list[str]) -> list[str] | None:
    """Embeddings for document chunks, as pgvector literals. None if embeddings are unavailable."""
    model = _get_model()
    if model is None or not texts:
        return None
    return [to_pgvector(v) for v in model.passage_embed(texts)]


def embed_query(text: str) -> str | None:
    model = _get_model()
    if model is None:
        return None
    return to_pgvector(next(iter(model.query_embed(text))))
