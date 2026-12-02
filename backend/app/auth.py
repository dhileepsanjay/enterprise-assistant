"""Per-user API keys (Authorization: Bearer <key>) and the per-request model key header."""

from dataclasses import dataclass

from fastapi import Header

from . import db
from .errors import AppError


@dataclass
class User:
    id: int
    name: str


def current_user(authorization: str | None = Header(default=None)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError(401, "user_key_missing", "Missing user key. Send 'Authorization: Bearer <key>'.")
    key = authorization[7:].strip()
    with db.admin_pool.connection() as conn:
        row = conn.execute(
            "SELECT id, name FROM users WHERE api_key_hash = %s", (db.hash_key(key),)
        ).fetchone()
    if not row:
        raise AppError(401, "user_key_invalid", "User key is not valid.")
    return User(id=row["id"], name=row["name"])


def optional_model_key(x_model_api_key: str | None = Header(default=None)) -> str | None:
    """Like model_key, but None when absent. /ask uses it so greetings work before a key is set."""
    return x_model_api_key.strip() if x_model_api_key and x_model_api_key.strip() else None


def require_model_key(key: str | None) -> str:
    if not key:
        raise AppError(
            400, "model_key_missing", "Missing model API key. Paste your OpenAI API key in Settings (X-Model-Api-Key)."
        )
    return key


def model_key(x_model_api_key: str | None = Header(default=None)) -> str:
    """The key lives only in this request's scope. It is never stored, logged or echoed."""
    if not x_model_api_key or not x_model_api_key.strip():
        raise AppError(
            400, "model_key_missing", "Missing model API key. Paste your OpenAI API key in Settings (X-Model-Api-Key)."
        )
    return x_model_api_key.strip()
