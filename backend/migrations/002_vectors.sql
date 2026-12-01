-- Vector search with pgvector. Embeddings come from a local 384-dimension model (BAAI/bge-small-en-v1.5).
CREATE EXTENSION IF NOT EXISTS vector;

ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding vector(384);

-- Approximate nearest neighbour search by cosine distance.
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);
