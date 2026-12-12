"""'Build vector database': turns the knowledge base into the two FAISS indexes the bot searches.

text index  = one chunk per product (all fields, variants, owner's answers), per policy section,
              per FAQ item, and per transcript / document
image index = every checked product photo + key frames of every product video, tagged with
              product code and variant, so a customer's screenshot finds the exact colour/size

Runs in a background thread. New files are written next to the old ones and swapped in at the end,
so the bot keeps answering from the previous index while a build runs.
"""
import json
import logging
import os
import threading
from datetime import datetime, timezone

import faiss
import numpy as np
from PIL import Image, ImageOps
from sqlalchemy import select

from ..config import get_settings
from ..db import SessionLocal
from . import storage
from .catalog import build_chunks, get_meta, products, set_meta, variant_label, version
from .models import KbMedia

log = logging.getLogger(__name__)
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _paths(kind: str):
    s = get_settings()
    d = s.index_dir / s.embed_backend
    return d / f"{kind}.faiss", d / f"{kind}.json"


def _status(**kw) -> None:
    with SessionLocal() as db:
        set_meta(db, "build", {**get_meta(db, "build"), **kw})
        db.commit()


def image_entries(db) -> list[dict]:
    out = []
    for p in products(db):
        variants = {v["id"]: v for v in p.data.get("variants") or []}
        for m in db.scalars(select(KbMedia).where(KbMedia.product_id == p.id,
                                                 KbMedia.status.in_(("ready", "needs_attention")))):
            v = variants.get(m.variant_id)
            if m.variant_id and (not v or not v.get("active", True)):
                continue
            base = {"sku": p.code, "name": p.data.get("name"), "media_id": m.id,
                    "variant_sku": v["sku"] if v else None, "variant": variant_label(v) if v else None,
                    "label": m.label}
            if m.kind == "image":
                out.append({**base, "path": m.path})
            elif m.kind == "video":
                out += [{**base, "path": f, "frame": True} for f in m.frames or []]
    return out


PASSAGE_CHARS = 280  # the multilingual text model only reads ~128 tokens, so long chunks are split


def passages(chunk: dict) -> list[str]:
    """Split a chunk into short passages, each starting with the chunk title so it stays meaningful."""
    lines = [l for l in chunk["text"].split("\n") if l.strip()]
    title = chunk.get("title") or lines[0]
    out, cur = [], ""
    for line in lines:
        if cur and len(cur) + len(line) > PASSAGE_CHARS:
            out.append(cur)
            cur = ""
        cur = (cur + "\n" + line) if cur else line
    if cur:
        out.append(cur)
    return [p if p.startswith(lines[0]) else f"{title}: {p}" for p in out]


def _write(kind: str, index, meta) -> None:
    ip, mp = _paths(kind)
    ip.parent.mkdir(parents=True, exist_ok=True)
    tmp_i, tmp_m = ip.with_suffix(".faiss.tmp"), mp.with_suffix(".json.tmp")
    faiss.write_index(index, str(tmp_i))
    tmp_m.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp_i, ip)
    os.replace(tmp_m, mp)


def build() -> dict:
    """Blocking build. Returns the summary stored in kb_meta['build']."""
    from ..rag.embeddings import image_embedder, text_embedder
    from ..rag.index import reload_indexes

    v = version()
    with SessionLocal() as db:
        chunks = build_chunks(db)
        entries = image_entries(db)
    if not chunks:
        raise RuntimeError("The knowledge base is empty: add the shop profile and at least one product")

    texts, owner = [], []
    for i, c in enumerate(chunks):
        for ptxt in passages(c):
            texts.append(ptxt)
            owner.append(i)
    _status(stage=f"embedding {len(chunks)} text chunks ({len(texts)} passages)")
    tvec = text_embedder().embed(texts)
    tindex = faiss.IndexFlatIP(tvec.shape[1])
    tindex.add(tvec)
    tmeta = [{**chunks[i], "passage": t} for i, t in zip(owner, texts)]

    _status(stage=f"embedding {len(entries)} photos and video frames")
    kept, vecs, skipped = [], [], []
    emb = image_embedder()
    for i in range(0, len(entries), 16):
        batch, imgs = [], []
        for e in entries[i:i + 16]:
            try:
                imgs.append(ImageOps.exif_transpose(Image.open(storage.abs_path(e["path"]))).convert("RGB"))
                batch.append(e)
            except Exception as ex:
                skipped.append(f"{e['path']}: {ex}")
        if imgs:
            vecs.append(emb.embed(imgs))
            kept += batch
    if not kept:
        raise RuntimeError("No usable product photos: upload at least one photo per product")
    ivec = np.concatenate(vecs).astype("float32")
    iindex = faiss.IndexFlatIP(ivec.shape[1])
    iindex.add(ivec)

    _write("text", tindex, tmeta)
    _write("image", iindex, kept)
    reload_indexes()

    summary = {"text_chunks": len(chunks), "passages": len(texts), "images": sum(1 for e in kept if not e.get("frame")),
               "video_frames": sum(1 for e in kept if e.get("frame")), "skipped": skipped[:20],
               "products": len({e["sku"] for e in kept}), "version": v, "backend": get_settings().embed_backend}
    manifest = {**summary, "built_at": _now(),
                "chunks": [{"id": c["id"], "source": c["source"], "title": c.get("title")} for c in chunks],
                "images": [{k: e.get(k) for k in ("sku", "variant_sku", "label", "path")} for e in kept]}
    storage.catalog_dir().mkdir(parents=True, exist_ok=True)
    (storage.catalog_dir() / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                                          encoding="utf-8")
    return summary


def start_build() -> bool:
    if not _lock.acquire(blocking=False):
        return False
    _status(status="running", started=_now(), stage="starting", error=None)

    def work():
        try:
            summary = build()
            _status(status="done", finished=_now(), stage=None, **summary)
            log.info("vector database built: %s", summary)
        except Exception as e:
            log.exception("build failed")
            _status(status="error", finished=_now(), stage=None, error=str(e)[:400])
        finally:
            _lock.release()

    threading.Thread(target=work, name="kb-build", daemon=True).start()
    return True


def build_status() -> dict:
    with SessionLocal() as db:
        st = get_meta(db, "build")
    cur = version()
    st["current_version"] = cur
    st["stale"] = st.get("version") != cur
    st["running"] = _lock.locked()
    return st
