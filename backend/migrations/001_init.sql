-- Tables added by the assistant. The seed tables (customers, products, orders, order_items) are untouched.

CREATE TABLE IF NOT EXISTS users (
    id           SERIAL PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    api_key_hash TEXT NOT NULL UNIQUE,          -- sha256 hex of the bearer key; the key itself is never stored
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id     INTEGER REFERENCES users (id) ON DELETE CASCADE,  -- NULL = shared company policy
    filename     TEXT NOT NULL,
    content_type TEXT NOT NULL,                 -- 'application/pdf' or 'text/plain'
    size_bytes   INTEGER NOT NULL,
    sha256       TEXT NOT NULL,                 -- hash of the raw file, used for duplicate detection
    content      BYTEA NOT NULL,                -- raw file, so any worker instance can process it
    status       TEXT NOT NULL DEFAULT 'uploaded'
                 CHECK (status IN ('uploaded', 'processing', 'ready', 'failed')),
    error        TEXT,
    attempts     INTEGER NOT NULL DEFAULT 0,
    locked_at    TIMESTAMPTZ,                   -- lease taken by a worker while processing
    chunk_count  INTEGER,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Same user + same bytes = same document. NULLS NOT DISTINCT makes this also hold for shared docs (owner NULL).
CREATE UNIQUE INDEX IF NOT EXISTS documents_owner_sha256_uq
    ON documents (owner_id, sha256) NULLS NOT DISTINCT;
-- "List my documents"
CREATE INDEX IF NOT EXISTS documents_owner_created_idx ON documents (owner_id, created_at DESC);
-- Worker queue scan: only rows that still need work
CREATE INDEX IF NOT EXISTS documents_queue_idx ON documents (created_at)
    WHERE status IN ('uploaded', 'processing');

CREATE TABLE IF NOT EXISTS chunks (
    id          BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    owner_id    INTEGER REFERENCES users (id) ON DELETE CASCADE,  -- copied from documents for fast access filtering
    chunk_index INTEGER NOT NULL,
    title       TEXT NOT NULL,                  -- document title (from filename), weighted higher in search
    content     TEXT NOT NULL,
    tsv         TSVECTOR GENERATED ALWAYS AS (
                    setweight(to_tsvector('english', title), 'A') ||
                    setweight(to_tsvector('english', content), 'B')
                ) STORED,
    UNIQUE (document_id, chunk_index)           -- re-processing a document cannot duplicate chunks
);

CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING GIN (tsv);
CREATE INDEX IF NOT EXISTS chunks_owner_idx ON chunks (owner_id);
