"""FAISS indexes: search at runtime. They are built by app/kb/build.py ("Build vector database")."""
import json
import logging
import threading
import time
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


def _vec_info(v, ms: int) -> dict:
    return {"dim": int(v.shape[1]), "first_values": [round(float(x), 4) for x in v[0][:8]],
            "norm": round(float((v[0] ** 2).sum() ** 0.5), 4), "ms": ms}


def search_text(query: str, k: int, detail: dict | None = None) -> list[dict]:
    """Top k chunks. The index holds several short passages per chunk; a chunk scores as its best passage.
    If `detail` is given it is filled with the query vector, timings and the raw passage hits."""
    idx = _get("text")
    t = time.perf_counter()
    vec = text_embedder().embed([query])
    t_embed = int((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    scores, ids = idx.index.search(vec, min(k * 6, len(idx.meta)))
    t_search = int((time.perf_counter() - t) * 1000)
    best: dict[str, dict] = {}
    raw = []
    for s, i in zip(scores[0], ids[0]):
        if i < 0:
            continue
        m = idx.meta[i]
        if detail is not None and len(raw) < k * 6:
            kept = m["id"] not in best and len(best) < k
            raw.append({"chunk": m["id"], "score": round(float(s), 4), "passage": m.get("passage") or m.get("text", "")[:300],
                        "kept": kept, "why": None if kept else ("same chunk already used" if m["id"] in best
                                                                 else f"not in the top {k}")})
        if m["id"] not in best:
            best[m["id"]] = {**{key: v for key, v in m.items() if key != "passage"}, "score": round(float(s), 4)}
            if len(best) == k and detail is None:
                break
    if detail is not None:
        detail.update(vector=_vec_info(vec, t_embed), search_ms=t_search, index_size=idx.index.ntotal,
                      passages_scanned=len(raw), raw=raw)
    return list(best.values())[:k]


def search_image(image: Image.Image, top_products: int = 3, detail: dict | None = None) -> list[ImageMatch]:
    """Nearest reference images, grouped per product (best score per product)."""
    idx = _get("image")
    k = min(len(idx.meta), 60)
    t = time.perf_counter()
    vec = image_embedder().embed([image])
    t_embed = int((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    scores, ids = idx.index.search(vec, k)
    if detail is not None:
        detail.update(vector=_vec_info(vec, t_embed), search_ms=int((time.perf_counter() - t) * 1000),
                      index_size=idx.index.ntotal, nearest_photos=[
                          {"sku": idx.meta[i]["sku"], "photo": idx.meta[i]["path"], "score": round(float(s), 4),
                           "variant": idx.meta[i].get("variant")}
                          for s, i in list(zip(scores[0], ids[0]))[:8] if i >= 0])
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
