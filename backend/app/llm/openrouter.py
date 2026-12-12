"""OpenRouter: one API key, hundreds of models (OpenAI, Google, DeepSeek, Qwen, Llama, Claude...).

The key is OPENROUTER_API_KEY in backend/.env. The model list with prices comes from OpenRouter's
public /models endpoint (no key needed), cached in memory and in the database for a day, so the
dashboard can search it and every reply is priced per model."""
import logging
import threading
import time

import httpx

from ..config import get_settings
from ..db import SessionLocal
from ..kb.catalog import get_meta, set_meta

BASE_URL = "https://openrouter.ai/api/v1"
PROVIDER_ID = "openrouter"
_CACHE_KEY = "openrouter_catalog"
_MAX_AGE = 24 * 3600
log = logging.getLogger(__name__)
_lock = threading.Lock()
_mem: dict = {"at": 0.0, "models": []}


def has_key() -> bool:
    return bool(get_settings().openrouter_api_key)


def api_key() -> str:
    return get_settings().openrouter_api_key


def _per_million(v) -> float | None:
    try:
        return round(float(v) * 1e6, 4) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _slim(m: dict) -> dict | None:
    arch = m.get("architecture") or {}
    if m["id"].endswith(":batch") or "text" not in (arch.get("output_modalities") or ["text"]):
        return None  # batch-only variants can't answer a live chat
    p = m.get("pricing") or {}
    params = m.get("supported_parameters") or []
    return {
        "id": m["id"], "name": m.get("name") or m["id"],
        "price_in": _per_million(p.get("prompt")) or 0.0, "price_out": _per_million(p.get("completion")) or 0.0,
        "price_cached": _per_million(p.get("input_cache_read")),
        "context": m.get("context_length") or 0,
        "vision": "image" in (arch.get("input_modalities") or []),
        "tools": "tools" in params,
        "created": m.get("created") or 0,
    }


def _fetch() -> list[dict]:
    r = httpx.get(f"{BASE_URL}/models", timeout=30)
    r.raise_for_status()
    return [x for x in (_slim(m) for m in r.json().get("data", [])) if x]


def catalog(refresh: bool = False) -> list[dict]:
    """All chat models with prices (USD per 1M tokens). Empty list if OpenRouter can't be reached
    and nothing was cached before."""
    with _lock:
        now = time.time()
        if not refresh and _mem["models"] and now - _mem["at"] < _MAX_AGE:
            return _mem["models"]
        with SessionLocal() as db:
            stored = get_meta(db, _CACHE_KEY) or {}
            if not refresh and stored.get("models") and now - stored.get("at", 0) < _MAX_AGE:
                _mem.update(at=stored["at"], models=stored["models"])
                return _mem["models"]
            try:
                models = _fetch()
            except Exception as e:  # offline: keep using the last list we had
                log.warning("OpenRouter model list unavailable: %s", e)
                if stored.get("models"):
                    _mem.update(at=now, models=stored["models"])
                return _mem["models"] or stored.get("models") or []
            set_meta(db, _CACHE_KEY, {"at": now, "models": models})
            db.commit()
        _mem.update(at=now, models=models)
        return models


def get(model_id: str) -> dict | None:
    return next((m for m in catalog() if m["id"] == model_id), None)


def search(q: str = "", limit: int = 60, tools_only: bool = False) -> list[dict]:
    words = [w for w in q.lower().split() if w]
    out = [m for m in catalog()
           if all(w in f"{m['id']} {m['name']}".lower() for w in words) and (m["tools"] or not tools_only)]
    out.sort(key=lambda m: -m["created"])  # newest first
    return out[:limit]
