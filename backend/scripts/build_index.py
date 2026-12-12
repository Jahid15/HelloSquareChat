"""Build the vector database (FAISS text + image indexes) from the knowledge base, from the command line.

Usage:  python -m scripts.build_index
Same as the "Build vector database" button in the dashboard. On first run it imports the demo shop
and checks its photos first. Output: data/index/<backend>/{text,image}.faiss + .json
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal, init_db  # noqa: E402
from app.kb import media  # noqa: E402
from app.kb.build import build  # noqa: E402
from app.kb.models import KbMedia  # noqa: E402
from app.kb.seed import seed_kb  # noqa: E402


def main() -> None:
    init_db()
    seed_kb()
    with SessionLocal() as db:
        queued = db.scalars(select(KbMedia.id).where(KbMedia.status.in_(("queued", "processing")))).all()
    for mid in queued:
        media.process(mid)
    if queued:
        print(f"checked {len(queued)} waiting files")
    t = time.time()
    print(build(), f"({time.time() - t:.1f}s)")


if __name__ == "__main__":
    main()
