import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .api.routes import admin, router as api_router
from .channels.meta import router as meta_router
from .config import get_settings
from .db import init_db
from .kb import media as kb_media
from .kb.routes import kb as kb_router
from .api.usage import router as usage_router
from .api.lab import router as lab_router
from .kb.seed import seed_kb

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
settings = get_settings()


def _warm_up() -> None:
    """Load the embedding models in the background so the first customer doesn't wait.
    First run: wait for the seeded demo photos to be checked, then build the vector database."""
    import time

    from .kb.build import build
    from .rag.index import indexes_ready
    if not all(indexes_ready().values()):
        from sqlalchemy import func, select

        from .db import SessionLocal
        from .kb.models import KbMedia
        for _ in range(600):
            with SessionLocal() as db:
                waiting = db.scalar(select(func.count()).select_from(KbMedia)
                                    .where(KbMedia.status.in_(("queued", "processing"))))
            if not waiting:
                break
            time.sleep(1)
        try:
            log.info("no vector database yet: building it (%s)", build())
        except Exception as e:
            log.warning("first build failed: %s", e)
    try:
        from .rag.retriever import retrieve
        retrieve("dam koto?", None)
        log.info("models warmed up")
    except Exception as e:
        log.warning("warm-up skipped: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_kb()
    from .llm.costs import backfill
    if n := backfill():
        log.info("usage ledger: added %d old bot replies", n)
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    kb_media.start_worker()
    from .services.chat import recover_unanswered
    if n := recover_unanswered():
        log.info("answering %d chats left unanswered before the restart", n)
    threading.Thread(target=_warm_up, daemon=True).start()
    yield


app = FastAPI(title="HelloSquareChat AI Support", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.include_router(admin)
app.include_router(kb_router)
app.include_router(usage_router)
app.include_router(lab_router)
app.include_router(meta_router)
settings.data_dir.mkdir(parents=True, exist_ok=True)
# /media/uploads/... = customer photos, /media/catalog/... = product files from the knowledge base
app.mount("/media", StaticFiles(directory=settings.data_dir), name="media")


@app.get("/")
def root():
    return {"service": "HelloSquareChat AI Support", "docs": "/docs", "health": "/api/health"}
