-- Chat history: one conversation per chat in the sidebar, one message row per question + answer.
CREATE TABLE IF NOT EXISTS conversations (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    title      TEXT NOT NULL,                     -- first question, shortened
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- "My recent chats", newest first
CREATE INDEX IF NOT EXISTS conversations_user_updated_idx ON conversations (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id              BIGSERIAL PRIMARY KEY,
    conversation_id UUID NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    question        TEXT NOT NULL,
    response        JSON NOT NULL,                -- the /ask response as returned; JSON (not JSONB) keeps the
                                                  -- column order of result rows. Never contains the model key.
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- "Open a chat": its messages in order
CREATE INDEX IF NOT EXISTS messages_conversation_idx ON messages (conversation_id, id);
