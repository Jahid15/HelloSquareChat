#!/bin/sh
set -e
# Build the FAISS indexes on first start (or when data/index is missing).
if [ ! -f "$INDEX_DIR/$EMBED_BACKEND/text.faiss" ] || [ ! -f "$INDEX_DIR/$EMBED_BACKEND/image.faiss" ]; then
  echo "Building indexes..."
  python -m scripts.build_index
fi
# One worker: the embedding models are loaded once and shared (fits in 1 GB RAM).
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips='*'
