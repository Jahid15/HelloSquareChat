import os
import shutil
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp())
_repo_data = Path(__file__).resolve().parents[2] / "data"
# A private copy of the demo shop: the knowledge base writes into data/catalog and data/index.
shutil.copytree(_repo_data / "shop", _tmp / "data" / "shop")
shutil.copytree(_repo_data / "eval", _tmp / "data" / "eval")
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(_tmp / 'test.db').as_posix()}",
    "DATA_DIR": str(_tmp / "data"),
    "INDEX_DIR": str(_tmp / "data" / "index"),
    "MEDIA_AI": "false",
    "LLM_MODE": "mock",
    "REPLY_QUIET_SECONDS": "0.4",
    "REPLY_MAX_WAIT_SECONDS": "3",
    "MAX_PARALLEL_REPLIES": "3",
    "EMBED_BACKEND": os.environ.get("EMBED_BACKEND", "onnx"),
    "UPLOADS_DIR": str(_tmp / "uploads"),
    "ADMIN_PASSWORD": "test-pass",
    "META_VERIFY_TOKEN": "verify-me",
    "META_APP_SECRET": "",
    "MESSENGER_PAGE_TOKEN": "",
    "WHATSAPP_TOKEN": "",
})


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        # Check the seeded demo photos and build the vector database before any test chats.
        from sqlalchemy import select

        from app.db import SessionLocal
        from app.kb.build import build
        from app.kb.models import KbMedia
        from app.rag.index import indexes_ready
        import time
        for _ in range(600):  # the background worker checks them; wait until it is done
            with SessionLocal() as db:
                waiting = db.scalars(select(KbMedia.id).where(KbMedia.status.in_(("queued", "processing")))).all()
            if not waiting:
                break
            time.sleep(0.2)
        if not all(indexes_ready().values()):
            build()
        yield c


@pytest.fixture(scope="session")
def admin(client):
    token = client.post("/api/login", json={"password": "test-pass"}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def db(client):
    from app.db import SessionLocal

    with SessionLocal() as s:
        yield s
