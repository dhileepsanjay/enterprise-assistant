"""FastAPI app: routes, startup, error handling, static frontend."""

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, conversations, db, ingest
from .ask import answer_question
from .auth import User, current_user, optional_model_key
from .errors import AppError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.open_pools()
    db.run_migrations()
    db.ensure_readonly_role()
    db.open_readonly_pool()
    db.ensure_test_users()
    ingest.seed_shared_documents()
    ingest.start_worker()
    yield
    ingest.stop_worker()
    db.close_pools()


app = FastAPI(title="Enterprise Assistant", version="1.0.0", lifespan=lifespan)

if config.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "X-Model-Api-Key", "Content-Type"],
    )


@app.middleware("http")
async def no_stale_frontend(request: Request, call_next):
    """Make browsers revalidate the UI files, so a rebuilt frontend shows up without a hard refresh."""
    response = await call_next(request)
    if request.method == "GET" and (request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css"))):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(status_code=exc.status, content={"error": {"code": exc.code, "message": exc.message}})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    # Log the type and path only. Never log request headers (they carry the model key).
    log.error("unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        status_code=500, content={"error": {"code": "internal_error", "message": "Something went wrong on the server."}}
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "bad_request", "message": f"{where}: {first.get('msg', 'invalid request')}"}},
    )


# ---------- API ----------

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    conversation_id: str | None = None          # omit to start a new chat


@app.get("/health")
def health():
    with db.admin_pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "name": user.name}


@app.post("/ask")
def ask(body: AskRequest, user: User = Depends(current_user), key: str | None = Depends(optional_model_key)):
    # An existing chat must belong to this user (checked before any work). A new chat is only created
    # once the answer succeeded, so failed requests don't leave empty chats in the sidebar.
    conversation_id = conversations.ensure(user.id, body.conversation_id, body.question) if body.conversation_id else None
    result = answer_question(user, body.question, key)
    if conversation_id is None:
        conversation_id = conversations.ensure(user.id, None, body.question)
    conversations.add_message(conversation_id, body.question.strip(), result)
    return {**result, "conversation_id": conversation_id}


@app.get("/conversations")
def list_conversations(user: User = Depends(current_user)):
    return {"conversations": conversations.list_recent(user.id)}


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, user: User = Depends(current_user)):
    return conversations.get(user.id, conversation_id)


@app.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, user: User = Depends(current_user)):
    conversations.delete(user.id, conversation_id)


def _public(doc: dict) -> dict:
    return {
        "id": str(doc["id"]),
        "filename": doc["filename"],
        "content_type": doc["content_type"],
        "size_bytes": doc["size_bytes"],
        "status": doc["status"],
        "error": doc["error"],
        "chunk_count": doc["chunk_count"],
        "shared": doc["owner_id"] is None,
        "created_at": doc["created_at"],
        "updated_at": doc["updated_at"],
    }


@app.post("/documents", status_code=202)
def upload_document(file: UploadFile = File(...), user: User = Depends(current_user)):
    # Plain `def`: FastAPI runs it in the thread pool, so the blocking DB calls don't stall the event loop.
    data = file.file.read(config.MAX_UPLOAD_BYTES + 1)
    doc, duplicate = ingest.register_upload(user.id, file.filename or "upload", data)
    return {**_public(doc), "duplicate": duplicate}


@app.get("/documents")
def list_documents(user: User = Depends(current_user)):
    with db.admin_pool.connection() as conn:
        rows = conn.execute(
            f"""SELECT {ingest.PUBLIC_COLUMNS} FROM documents
                 WHERE owner_id = %s OR owner_id IS NULL
                 ORDER BY owner_id NULLS LAST, created_at DESC""",
            (user.id,),
        ).fetchall()
    return {"documents": [_public(r) for r in rows]}


@app.get("/documents/{doc_id}")
def get_document(doc_id: str, user: User = Depends(current_user)):
    try:
        uuid.UUID(doc_id)
    except ValueError:
        raise AppError(404, "not_found", "Document not found.")
    with db.admin_pool.connection() as conn:
        row = conn.execute(
            f"SELECT {ingest.PUBLIC_COLUMNS} FROM documents WHERE id = %s AND (owner_id = %s OR owner_id IS NULL)",
            (doc_id, user.id),
        ).fetchone()
    # Another user's document returns the same 404 as a missing one, so ids can't be probed.
    if not row:
        raise AppError(404, "not_found", "Document not found.")
    return _public(row)


# ---------- Frontend (same origin, so no CORS needed for the default deployment) ----------
if config.FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
