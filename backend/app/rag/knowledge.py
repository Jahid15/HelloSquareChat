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
    return list(alias_hits(text))


def alias_hits(text: str) -> dict[str, list[str]]:
    """{product code: the words that matched}."""
    t = (text or "").lower()
    out = {}
    for code, words in _load()["aliases"]:
        found = [w for w in words if w in t]
        if found:
            out[code] = found
    return out


def section_matches(text: str) -> list[str]:
    """Policy section chunk ids whose customer keywords appear in the text."""
    return list(section_hits(text))


def section_hits(text: str) -> dict[str, list[str]]:
    """{section chunk id: the keywords that matched}."""
    from ..kb.schema import SECTION_KEYWORDS
    t = (text or "").lower()
    by_id = _load()["by_id"]
    out = {}
    for k, words in SECTION_KEYWORDS.items():
        found = [w for w in words if w in t]
        if found and f"section-{k}" in by_id:
            out[f"section-{k}"] = found
    return out
