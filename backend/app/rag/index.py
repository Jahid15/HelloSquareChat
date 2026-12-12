"""FAISS indexes: build (offline, scripts/build_index.py) and search (at runtime)."""
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import faiss
import numpy as np
from PIL import Image

from ..config import get_settings
from .embeddings import image_embedder, text_embedder
from .knowledge import build_chunks, load_shop, product_media

log = logging.getLogger(__name__)


@dataclass
class ImageMatch:
    sku: str
    name: str
    score: float      # best cosine similarity among this product's reference images
    best_ref: str     # which reference image matched best


def _paths(kind: str) -> tuple[Path, Path]:
    # One folder per embedding backend: torch (fp32) and onnx (int8) vectors must not be mixed.
    s = get_settings()
    d = s.index_dir / s.embed_backend
    return d / f"{kind}.faiss", d / f"{kind}.json"


def build_text_index() -> int:
    chunks = build_chunks()
    vecs = text_embedder().embed([c["text"] for c in chunks])
    index = faiss.IndexFlatIP(vecs.shape[1])
    index.add(vecs)
    ip, mp = _paths("text")
    ip.parent.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(ip))
    mp.write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(chunks)


def build_image_index() -> int:
    entries, vecs = [], []
    for p in load_shop()["products"]:
        images, _ = product_media(p["sku"])
        for path in images:
            try:
                vecs.append(image_embedder().embed([Image.open(path)])[0])
            except Exception as e:  # unreadable file: skip it, keep building
                log.warning("skip %s: %s", path, e)
                continue
            entries.append({"sku": p["sku"], "name": p["name"], "path": str(path.relative_to(get_settings().data_dir))})
    if not entries:
        raise RuntimeError("No product images found. Put images in data/shop/media/<SKU>/ or run extract_frames.py")
    arr = np.stack(vecs).astype("float32")
    index = faiss.IndexFlatIP(arr.shape[1])
    index.add(arr)
    ip, mp = _paths("image")
    faiss.write_index(index, str(ip))
    mp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(entries)


class _Loaded:
    def __init__(self, kind: str) -> None:
        ip, mp = _paths(kind)
        self.index = faiss.read_index(str(ip))
        self.meta = json.loads(mp.read_text(encoding="utf-8"))


_cache: dict[str, _Loaded] = {}
_cache_lock = threading.Lock()


def _get(kind: str) -> _Loaded:
    with _cache_lock:
        if kind not in _cache:
            _cache[kind] = _Loaded(kind)
        return _cache[kind]


def reload_indexes() -> None:
    with _cache_lock:
        _cache.clear()


def search_text(query: str, k: int) -> list[dict]:
    idx = _get("text")
    scores, ids = idx.index.search(text_embedder().embed([query]), k)
    return [{**idx.meta[i], "score": round(float(s), 4)} for s, i in zip(scores[0], ids[0]) if i >= 0]


def search_image(image: Image.Image, top_products: int = 3) -> list[ImageMatch]:
    """Nearest reference images, grouped per product (best score per product)."""
    idx = _get("image")
    k = min(len(idx.meta), 30)
    scores, ids = idx.index.search(image_embedder().embed([image]), k)
    best: dict[str, ImageMatch] = {}
    for s, i in zip(scores[0], ids[0]):
        if i < 0:
            continue
        m = idx.meta[i]
        if m["sku"] not in best or s > best[m["sku"]].score:
            best[m["sku"]] = ImageMatch(m["sku"], m["name"], round(float(s), 4), m["path"])
    return sorted(best.values(), key=lambda x: -x.score)[:top_products]


def indexes_ready() -> dict:
    return {kind: all(p.exists() for p in _paths(kind)) for kind in ("text", "image")}
