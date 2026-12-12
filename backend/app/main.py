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
from .seed import seed_products

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
settings = get_settings()


def _warm_up() -> None:
    """Load the embedding models in the background so the first customer doesn't wait."""
    try:
        from .rag.retriever import retrieve
        retrieve("dam koto?", None)
        log.info("models warmed up")
    except Exception as e:
        log.warning("warm-up skipped: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_products()
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_warm_up, daemon=True).start()
    yield


app = FastAPI(title="Gadget Ghor AI Support", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)
app.include_router(admin)
app.include_router(meta_router)
settings.data_dir.mkdir(parents=True, exist_ok=True)
# /media/uploads/... = customer photos, /media/shop/media/... = product photos
app.mount("/media", StaticFiles(directory=settings.data_dir), name="media")


@app.get("/")
def root():
    return {"service": "Gadget Ghor AI Support", "docs": "/docs", "health": "/api/health"}
