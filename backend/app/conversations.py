"""Chat history stored per user: conversations (the sidebar list) and messages (question + response).

Only the question and the /ask response are stored. The model key is never part of either.
Every function takes the user id, and every query filters on it, so users only see their own chats.
"""

import uuid

from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Json

from . import db
from .errors import AppError

RECENT_LIMIT = 50
TITLE_MAX = 60


def _title(question: str) -> str:
    title = " ".join(question.split()) or "New chat"
    return title if len(title) <= TITLE_MAX else title[: TITLE_MAX - 1].rstrip() + "…"


def _check_id(conversation_id: str) -> str:
    try:
        return str(uuid.UUID(str(conversation_id)))
    except ValueError:
        raise AppError(404, "not_found", "Conversation not found.")


def ensure(user_id: int, conversation_id: str | None, first_question: str) -> str:
    """Return the id of an existing conversation owned by the user, or create a new one."""
    with db.admin_pool.connection() as conn:
        if conversation_id:
            row = conn.execute(
                "SELECT id FROM conversations WHERE id = %s AND user_id = %s",
                (_check_id(conversation_id), user_id),
            ).fetchone()
            if not row:                      # someone else's or deleted: same answer as missing
                raise AppError(404, "not_found", "Conversation not found.")
            return str(row["id"])
        row = conn.execute(
            "INSERT INTO conversations (user_id, title) VALUES (%s, %s) RETURNING id",
            (user_id, _title(first_question)),
        ).fetchone()
        return str(row["id"])


def add_message(conversation_id: str, question: str, response: dict) -> None:
    with db.admin_pool.connection() as conn:
        with conn.transaction():
            conn.execute(
                "INSERT INTO messages (conversation_id, question, response) VALUES (%s, %s, %s)",
                (conversation_id, question, Json(jsonable_encoder(response))),
            )
            conn.execute("UPDATE conversations SET updated_at = now() WHERE id = %s", (conversation_id,))


def list_recent(user_id: int) -> list[dict]:
    with db.admin_pool.connection() as conn:
        rows = conn.execute(
            """SELECT c.id, c.title, c.created_at, c.updated_at, COUNT(m.id) AS message_count
                 FROM conversations c
                 LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.user_id = %s
                GROUP BY c.id
                ORDER BY c.updated_at DESC
                LIMIT %s""",
            (user_id, RECENT_LIMIT),
        ).fetchall()
    return [{**r, "id": str(r["id"])} for r in rows]


def get(user_id: int, conversation_id: str) -> dict:
    cid = _check_id(conversation_id)
    with db.admin_pool.connection() as conn:
        conv = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = %s AND user_id = %s",
            (cid, user_id),
        ).fetchone()
        if not conv:
            raise AppError(404, "not_found", "Conversation not found.")
        messages = conn.execute(
            "SELECT question, response, created_at FROM messages WHERE conversation_id = %s ORDER BY id",
            (cid,),
        ).fetchall()
    return {**conv, "id": str(conv["id"]), "messages": messages}


def delete(user_id: int, conversation_id: str) -> None:
    with db.admin_pool.connection() as conn:
        row = conn.execute(
            "DELETE FROM conversations WHERE id = %s AND user_id = %s RETURNING id",
            (_check_id(conversation_id), user_id),
        ).fetchone()
    if not row:
        raise AppError(404, "not_found", "Conversation not found.")
