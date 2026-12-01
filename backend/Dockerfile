FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    EMBEDDING_MODEL=BAAI/bge-small-en-v1.5 EMBEDDING_CACHE_DIR=/srv/models
WORKDIR /srv/backend

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download the local embedding model (~70 MB) at build time, so the container needs no internet
# access at runtime and the first upload/question isn't slowed down by a download.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('${EMBEDDING_MODEL}', cache_dir='${EMBEDDING_CACHE_DIR}')"

COPY backend/ /srv/backend/
COPY frontend/ /srv/frontend/
COPY documents/ /srv/documents/

RUN useradd --create-home appuser && chown -R appuser /srv/models
USER appuser

ENV SHARED_DOCUMENTS_DIR=/srv/documents FRONTEND_DIR=/srv/frontend
EXPOSE 8000
# PORT is set by hosts like Render/Railway; defaults to 8000 locally.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
