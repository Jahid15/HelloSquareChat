#!/bin/sh
set -e
# The app imports the demo shop and builds the vector database on first start (see app/main.py),
# and rebuilds it when the owner presses "Build vector database" in the dashboard.
# One worker: the embedding models are loaded once and shared (fits in 1 GB RAM).
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips='*'
