# --- Build the Vue frontend ---
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- Python API that also serves the built frontend ---
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    DOCSAGE_DATA_DIR=/data \
    EMBED_CACHE_DIR=/models
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Download the embedding model at build time, so a cold start does not fetch it again.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('nomic-ai/nomic-embed-text-v1.5-Q', cache_dir='/models')"
COPY backend/app ./app
COPY backend/seed ./seed
COPY --from=web /web/dist ./static
EXPOSE 8000
# Hosts such as Render pass the port in $PORT.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
