FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/backend

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ /srv/backend/
COPY frontend/ /srv/frontend/
COPY documents/ /srv/documents/

RUN useradd --create-home appuser
USER appuser

ENV SHARED_DOCUMENTS_DIR=/srv/documents FRONTEND_DIR=/srv/frontend
EXPOSE 8000
# PORT is set by hosts like Render/Railway; defaults to 8000 locally.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
