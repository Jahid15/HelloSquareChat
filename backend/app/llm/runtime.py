"""Which AI answers customers, changeable from the dashboard (Settings) without a restart.

Built-in provider "anthropic" uses ANTHROPIC_API_KEY from backend/.env. Extra providers speak the
OpenAI-compatible Chat Completions API (OpenAI, Google Gemini, OpenRouter, Groq, DeepSeek, Ollama...);
their base URL, key, model names and prices are entered in Settings and stored in the database.
The test lab can override the provider/model per message to compare them."""
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..kb.catalog import get_meta, set_meta
from . import costs, openrouter

KEY = "llm_settings"
EFFORTS = ["low", "medium", "high"]


@dataclass
class ChatConfig:
    provider: str                 # "anthropic" or a provider id from Settings
    kind: str                     # anthropic | openai
    model: str
    effort: str = "low"
    name: str = "Anthropic"
    base_url: str | None = None
    api_key: str | None = field(default=None, repr=False)
    price_in: float = 0.0         # USD per 1M tokens (OpenAI-compatible providers)
    price_out: float = 0.0
    price_cached: float | None = None
    vision: bool = True           # can read customer photos
    tools: bool = True            # can call tools (order, photos...); OpenRouter tells us per model

    @property
    def label(self) -> str:
        return self.model if self.kind == "anthropic" else f"{self.name} / {self.model}"

    def public(self) -> dict:
        return {"provider": self.provider, "kind": self.kind, "model": self.model, "effort": self.effort,
                "name": self.name, "label": self.label}


def anthropic_models() -> list[dict]:
    return [{"id": m, "price_in": p[0], "price_out": p[1], "price_cached": p[2]} for m, p in costs.PRICES.items()]


def load(db: Session | None = None) -> dict:
    if db is None:
        with SessionLocal() as s:
            return load(s)
    s = get_settings()
    data = get_meta(db, KEY)
    chat = {"provider": "anthropic", "model": s.claude_model, "effort": s.claude_effort, **(data.get("chat") or {})}
    wait = {"quiet": s.reply_quiet_seconds, "max": s.reply_max_wait_seconds, **(data.get("reply_wait") or {})}
    return {"chat": chat, "providers": data.get("providers") or [], "usd_bdt": data.get("usd_bdt") or 126,
            "reply_wait": wait, "openrouter": {"models": (data.get("openrouter") or {}).get("models") or []}}


def _mask(key: str | None) -> str:
    return f"{key[:5]}…{key[-4:]}" if key and len(key) > 12 else ("set" if key else "")


def public(db: Session) -> dict:
    """Settings for the dashboard: keys are never sent back, only a masked hint."""
    data = load(db)
    s = get_settings()
    return {
        "chat": data["chat"],
        "usd_bdt": data["usd_bdt"],
        "reply_wait": data["reply_wait"],
        "anthropic": {"has_key": bool(s.anthropic_api_key), "models": anthropic_models(), "llm_mode": s.llm_mode},
        "providers": [{**{k: v for k, v in p.items() if k != "api_key"}, "has_key": bool(p.get("api_key")),
                       "key_hint": _mask(p.get("api_key"))} for p in data["providers"]],
        "efforts": EFFORTS,
        "openrouter": {"has_key": openrouter.has_key(), "key_hint": _mask(openrouter.api_key()),
                       "models": [openrouter.get(m) or {"id": m, "name": m, "price_in": 0, "price_out": 0,
                                                        "price_cached": None, "vision": False, "tools": True, "context": 0}
                                  for m in data["openrouter"]["models"]]},
    }


def _pid(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "provider"


def save(db: Session, body: dict) -> None:
    old = load(db)
    old_keys = {p["id"]: p.get("api_key") for p in old["providers"]}
    providers = []
    for p in body.get("providers") or []:
        pid = p.get("id") or _pid(p.get("name", ""))
        if pid in ("anthropic", openrouter.PROVIDER_ID) or any(x["id"] == pid for x in providers):
            raise ValueError(f"Provider id '{pid}' is used twice")
        base = (p.get("base_url") or "").strip().rstrip("/")
        if not base.startswith(("http://", "https://")):
            raise ValueError(f"{p.get('name')}: base URL must start with http:// or https://")
        models = [m.strip() for m in (p.get("models") or []) if m and m.strip()]
        if not models:
            raise ValueError(f"{p.get('name')}: add at least one model name")
        new_key = (p.get("api_key") or "").strip()
        providers.append({
            "id": pid, "name": (p.get("name") or pid).strip(), "base_url": base, "models": models,
            "api_key": new_key or old_keys.get(pid),   # empty field = keep the saved key
            "price_in": float(p.get("price_in") or 0), "price_out": float(p.get("price_out") or 0),
            "price_cached": float(p["price_cached"]) if p.get("price_cached") not in (None, "") else None,
        })
    chat = body.get("chat") or old["chat"]
    data = {"chat": {"provider": chat.get("provider", "anthropic"), "model": chat.get("model"),
                     "effort": chat.get("effort") if chat.get("effort") in EFFORTS else "low"},
            "providers": providers, "usd_bdt": float(body.get("usd_bdt") or old["usd_bdt"]),
            "reply_wait": _wait(body.get("reply_wait") or old["reply_wait"]),
            "openrouter": {"models": [m for m in (body.get("openrouter") or old["openrouter"]).get("models", []) if m][:30]}}
    resolve(None, data)  # raises if the customer chat setting points at nothing
    set_meta(db, KEY, data)
    db.commit()


def _wait(w: dict) -> dict:
    quiet = float(w.get("quiet", 4.0))
    mx = float(w.get("max", 15))
    if not (0 <= quiet <= 30 and quiet <= mx <= 60):
        raise ValueError("Reply wait: quiet time 0-30 s, and the maximum must be between the quiet time and 60 s")
    return {"quiet": quiet, "max": mx}


def set_reply_wait(db: Session, quiet: float, mx: float | None = None) -> dict:
    """Changes only the wait between messages. If the new gap is longer than the maximum wait,
    the maximum grows with it (3x the gap, at most 60 s)."""
    data = load(db)
    old_max = float(data["reply_wait"]["max"])
    if mx is None:
        mx = old_max if old_max >= quiet else min(60.0, quiet * 3)
    stored = get_meta(db, KEY) or {}
    stored["reply_wait"] = _wait({"quiet": quiet, "max": mx})
    set_meta(db, KEY, stored)
    db.commit()
    return stored["reply_wait"]


def set_openrouter_models(db: Session, models: list[str]) -> list[str]:
    """The OpenRouter models listed in the model pickers (any other one can still be searched)."""
    stored = get_meta(db, KEY) or {}
    stored["openrouter"] = {"models": list(dict.fromkeys(m.strip() for m in models if m and m.strip()))[:30]}
    set_meta(db, KEY, stored)
    db.commit()
    return stored["openrouter"]["models"]


def reply_wait() -> tuple[float, float]:
    w = load()["reply_wait"]
    return float(w["quiet"]), float(w["max"])


def resolve(override: dict | None = None, data: dict | None = None) -> ChatConfig:
    """The chat setting from Settings, or an override (test lab). Raises ValueError if unknown."""
    data = data or load()
    want = {**data["chat"], **{k: v for k, v in (override or {}).items() if v}}
    effort = want.get("effort") if want.get("effort") in EFFORTS else "low"
    pid = want.get("provider") or "anthropic"
    if pid == openrouter.PROVIDER_ID:
        if not openrouter.has_key():
            raise ValueError("OpenRouter: put your key in backend/.env as OPENROUTER_API_KEY=... and restart the backend")
        model = want.get("model") or (data["openrouter"]["models"] or [""])[0]
        if not model:
            raise ValueError("OpenRouter: choose a model")
        m = openrouter.get(model)
        if m is None and openrouter.catalog():
            raise ValueError(f"OpenRouter has no model '{model}'")
        m = m or {}
        return ChatConfig(pid, "openai", model, effort, "OpenRouter", openrouter.BASE_URL, openrouter.api_key(),
                          m.get("price_in") or 0, m.get("price_out") or 0, m.get("price_cached"),
                          vision=m.get("vision", True), tools=m.get("tools", True))
    if pid == "anthropic":
        model = want.get("model") or get_settings().claude_model
        if not model.startswith("claude-"):
            raise ValueError(f"'{model}' is not a Claude model")
        return ChatConfig("anthropic", "anthropic", model, effort)
    p = next((x for x in data["providers"] if x["id"] == pid), None)
    if not p:
        raise ValueError(f"Unknown provider '{pid}'. Add it in Settings.")
    model = want.get("model") if want.get("model") in p["models"] else p["models"][0]
    return ChatConfig(pid, "openai", model, effort, p["name"], p["base_url"], p.get("api_key"),
                      p.get("price_in") or 0, p.get("price_out") or 0, p.get("price_cached"))
