"""Replace the knowledge base with a shop pack (products, policies, FAQ, photos, videos).

Usage:  python -m scripts.load_shop ../data/shops/hellosquare
Stop the backend first. What it does:
  1. backs up the SQLite database (backend/shop.db.bak-<time>) and moves data/catalog/products and
     data/index to data/_backup/<time>/ (nothing is deleted);
  2. empties the knowledge base (products, policy sections, FAQ, media rows) and imports the pack:
     products.json, sections.json, faq.md, media/<PRODUCT CODE>/*;
  3. checks every photo and video (labels, video frames, speech-to-text) and builds the vector database.
Customers, chats and orders are kept.
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import delete, select  # noqa: E402

from app.config import BACKEND_DIR, get_settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.kb import media  # noqa: E402
from app.kb.build import build  # noqa: E402
from app.kb.models import KbMedia, KbProduct, KbSection  # noqa: E402
from app.kb.seed import import_shop  # noqa: E402


def backup(stamp: str) -> Path:
    s = get_settings()
    if s.database_url.startswith("sqlite:///"):
        db = Path(s.database_url.removeprefix("sqlite:///"))
        if db.exists():
            shutil.copy2(db, db.with_name(f"{db.name}.bak-{stamp}"))
    dest = s.data_dir / "_backup" / stamp
    for src in (s.data_dir / "catalog" / "products", s.index_dir):
        if src.exists():
            dest.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest / src.name))
    return dest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pack", type=Path, help="shop pack folder, e.g. ../data/shops/hellosquare")
    ap.add_argument("--no-build", action="store_true", help="only import; the backend checks files and builds on start")
    a = ap.parse_args()
    pack = a.pack.resolve()
    sections = json.loads((pack / "sections.json").read_text(encoding="utf-8"))

    init_db()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    print("backup:", backup(stamp), f"and database copy *.bak-{stamp} in {BACKEND_DIR}")
    with SessionLocal() as db:
        for model in (KbMedia, KbProduct, KbSection):
            db.execute(delete(model))
        import_shop(db, pack, sections)
        db.commit()
        codes = db.scalars(select(KbProduct.code)).all()
        queued = db.scalars(select(KbMedia.id).where(KbMedia.status == "queued")).all()
    print(f"imported {len(codes)} product(s) {codes}, {len(sections) + 1} sections, {len(queued)} media files")
    if a.no_build:
        return
    for i, mid in enumerate(queued, 1):
        t = time.time()
        media.process(mid)
        with SessionLocal() as db:
            m = db.get(KbMedia, mid)
            warn = "; ".join((m.checks or {}).get("warnings") or [])
            print(f"  [{i}/{len(queued)}] {m.original_name}: {m.status}, label={m.label} ({time.time() - t:.0f}s)"
                  + (f"  warnings: {warn}" if warn else ""))
    t = time.time()
    print("vector database:", build(), f"({time.time() - t:.1f}s)")


if __name__ == "__main__":
    main()
