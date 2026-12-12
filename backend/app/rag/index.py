"""FAISS indexes: search at runtime. They are built by app/kb/build.py ("Build vector database")."""
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import faiss
from PIL import Image

from ..config import get_settings
from .embeddings import image_embedder, text_embedder

log = logging.getLogger(__name__)


@dataclass
class ImageMatch:
    sku: str
    name: str
    score: float      # best cosine similarity among this product's reference images
    best_ref: str     # which reference image matched best
    variant_sku: str | None = None  # variant of the best photo (None = shared photo)
    variant: str | None = None


def _paths(kind: str) -> tuple[Path, Path]:
    # One folder per embedding backend: torch (fp32) and onnx (int8) vectors must not be mixed.
    s = get_settings()
    d = s.index_dir / s.embed_backend
    return d / f"{kind}.faiss", d / f"{kind}.json"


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
    """Top k chunks. The index holds several short passages per chunk; a chunk scores as its best passage."""
    idx = _get("text")
    scores, ids = idx.index.search(text_embedder().embed([query]), min(k * 6, len(idx.meta)))
    best: dict[str, dict] = {}
    for s, i in zip(scores[0], ids[0]):
        if i < 0:
            continue
        m = idx.meta[i]
        if m["id"] not in best:
            best[m["id"]] = {**{key: v for key, v in m.items() if key != "passage"}, "score": round(float(s), 4)}
            if len(best) == k:
                break
    return list(best.values())


def search_image(image: Image.Image, top_products: int = 3) -> list[ImageMatch]:
    """Nearest reference images, grouped per product (best score per product)."""
    idx = _get("image")
    k = min(len(idx.meta), 60)
    scores, ids = idx.index.search(image_embedder().embed([image]), k)
    best: dict[str, ImageMatch] = {}
    for s, i in zip(scores[0], ids[0]):
        if i < 0:
            continue
        m = idx.meta[i]
        if m["sku"] not in best or s > best[m["sku"]].score:
            best[m["sku"]] = ImageMatch(m["sku"], m["name"], round(float(s), 4), m["path"],
                                        m.get("variant_sku"), m.get("variant"))
    return sorted(best.values(), key=lambda x: -x.score)[:top_products]


def indexes_ready() -> dict:
    return {kind: all(p.exists() for p in _paths(kind)) for kind in ("text", "image")}
