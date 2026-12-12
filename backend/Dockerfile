# ---------- stage 1: export the embedding models to int8 ONNX (needs PyTorch, thrown away after) ----------
FROM python:3.12-slim AS models
ENV PIP_NO_CACHE_DIR=1 HF_HOME=/tmp/hf
WORKDIR /app
RUN pip install torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt requirements-ml.txt ./
RUN pip install -r requirements-ml.txt
COPY app ./app
COPY scripts ./scripts
RUN python -m scripts.export_onnx

# ---------- stage 2: small runtime image (no PyTorch) ----------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 OMP_NUM_THREADS=2 \
    EMBED_BACKEND=onnx DATA_DIR=/data INDEX_DIR=/data/index UPLOADS_DIR=/data/uploads
RUN apt-get update && apt-get install -y --no-install-recommends curl ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
COPY scripts ./scripts
COPY eval ./eval
COPY docker-entrypoint.sh .
COPY --from=models /app/models/onnx ./models/onnx
RUN chmod +x docker-entrypoint.sh && useradd -m -u 1000 appuser && mkdir -p /data && chown appuser /data
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD curl -fs http://localhost:8000/api/health || exit 1
ENTRYPOINT ["./docker-entrypoint.sh"]
