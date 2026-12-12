"""Shared Claude client and helpers."""
import json
import time
from functools import lru_cache

import anthropic

from ..config import get_settings

# Models that support the server-side refusal fallback (`fallbacks: "default"`).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@lru_cache
def client() -> anthropic.Anthropic:
    key = get_settings().anthropic_api_key
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def available() -> bool:
    s = get_settings()
    return s.llm_mode != "mock"


def fallback_kwargs(model: str) -> dict:
    if get_settings().claude_fallbacks and model in _FALLBACK_MODELS:
        return {"betas": [FALLBACK_BETA], "fallbacks": "default"}
    return {}


def json_call(model: str, system: str, content: list[dict] | str, schema: dict, effort: str = "low",
              max_tokens: int = 4000, source: str = "media", note: str | None = None) -> dict:
    """One request whose answer is JSON matching `schema` (structured outputs). Logged in the usage ledger."""
    from . import costs
    t0 = time.perf_counter()
    resp = client().beta.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        **fallback_kwargs(model),
    )
    costs.record([costs.usage_of(resp, model, int((time.perf_counter() - t0) * 1000))], source, note=note)
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Claude's answer was cut off (max_tokens)")
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text)
