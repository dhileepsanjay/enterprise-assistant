"""All runtime settings come from environment variables (see .env.example)."""

import os
from pathlib import Path


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


# Admin connection (owner of the schema). Used for migrations, auth, documents, chunks.
# Never used to run SQL that the model wrote.
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://app:app@localhost:54329/enterprise")

# Read-only role that runs model-generated SQL. The app creates/updates it at startup.
READONLY_DB_USER = os.getenv("READONLY_DB_USER", "assistant_ro")
READONLY_DB_PASSWORD = os.getenv("READONLY_DB_PASSWORD", "assistant_ro_local_only")

# LLM provider. The key is NOT configured here; it arrives per request in the X-Model-Api-Key header.
# The provider is picked from the key itself: "sk-or-..." keys go to OpenRouter, anything else to OpenAI.
# Both speak the same Chat Completions API.
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
MODEL_TIMEOUT_SECONDS = _int("MODEL_TIMEOUT_SECONDS", 45)
# Cap on output tokens per call. Our JSON replies are short; without a cap, providers such as OpenRouter
# reserve credit for the model's maximum output and can refuse with HTTP 402 on a low balance.
MODEL_MAX_TOKENS = _int("MODEL_MAX_TOKENS", 1000)

# SQL safety limits
SQL_STATEMENT_TIMEOUT_MS = _int("SQL_STATEMENT_TIMEOUT_MS", 5000)
SQL_MAX_ROWS = _int("SQL_MAX_ROWS", 200)
ROWS_SENT_TO_MODEL = _int("ROWS_SENT_TO_MODEL", 50)

# Retrieval
RETRIEVAL_TOP_K = _int("RETRIEVAL_TOP_K", 6)

# Vector search (pgvector). Embeddings are computed by a small LOCAL model (fastembed, ONNX, CPU),
# so neither the API nor the background worker needs the user's model key for embeddings.
EMBEDDINGS_ENABLED = os.getenv("EMBEDDINGS_ENABLED", "true").lower() in ("1", "true", "yes")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")   # 384 dimensions
EMBEDDING_DIM = 384
EMBEDDING_CACHE_DIR = os.getenv("EMBEDDING_CACHE_DIR") or None
# Minimum cosine similarity for a vector match to count as relevant. Calibrated on this corpus:
# relevant paraphrases scored 0.65-0.83, unrelated questions 0.41-0.63 (see README, section 5).
VECTOR_MIN_SIMILARITY = float(os.getenv("VECTOR_MIN_SIMILARITY", "0.65"))

# Uploads / worker
MAX_UPLOAD_BYTES = _int("MAX_UPLOAD_BYTES", 10 * 1024 * 1024)
WORKER_POLL_SECONDS = _int("WORKER_POLL_SECONDS", 2)
WORKER_LEASE_SECONDS = _int("WORKER_LEASE_SECONDS", 120)
WORKER_MAX_ATTEMPTS = _int("WORKER_MAX_ATTEMPTS", 3)
# Optional artificial delay so the uploaded -> processing -> ready transition is visible in the UI.
WORKER_DEMO_DELAY_SECONDS = float(os.getenv("WORKER_DEMO_DELAY_SECONDS", "0"))

# Comma-separated list of allowed browser origins. Empty = same-origin only (frontend served by this app).
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "migrations"
SHARED_DOCUMENTS_DIR = Path(os.getenv("SHARED_DOCUMENTS_DIR", str(ROOT.parent / "documents")))
FRONTEND_DIR = Path(os.getenv("FRONTEND_DIR", str(ROOT.parent / "frontend")))

# Test users created at startup: name -> API key. Format "alice:key1,bob:key2".
TEST_USERS = os.getenv("TEST_USERS", "alice:alice-test-key-123,bob:bob-test-key-456")
