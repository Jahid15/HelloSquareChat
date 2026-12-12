import os
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp())
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(_tmp / 'test.db').as_posix()}",
    "LLM_MODE": "mock",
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
