"""Knowledge-base text for retrieval, read from the knowledge base tables (see app/kb).

Results are cached per catalogue version, so edits in the dashboard show up without a restart.
"""
import threading

from ..db import SessionLocal
from ..kb import catalog

_cache: dict = {"v": None}
_lock = threading.Lock()


def _load() -> dict:
    v = catalog.version()
    with _lock:
        if _cache["v"] != v:
            with SessionLocal() as db:
                chunks = catalog.build_chunks(db)
                _cache.update(v=v, chunks=chunks, by_id={c["id"]: c for c in chunks},
                              aliases=catalog.alias_index(db))
        return _cache


def build_chunks() -> list[dict]:
    return _load()["chunks"]


def chunk(cid: str) -> dict | None:
    return _load()["by_id"].get(cid)


def alias_matches(text: str) -> list[str]:
    """Product codes whose name or alias appears in the text (helps Banglish and Bangla queries)."""
    t = (text or "").lower()
    return [code for code, words in _load()["aliases"] if any(w in t for w in words)]


def section_matches(text: str) -> list[str]:
    """Policy section chunk ids whose customer keywords appear in the text."""
    from ..kb.schema import SECTION_KEYWORDS
    t = (text or "").lower()
    by_id = _load()["by_id"]
    return [f"section-{k}" for k, words in SECTION_KEYWORDS.items()
            if f"section-{k}" in by_id and any(w in t for w in words)]
