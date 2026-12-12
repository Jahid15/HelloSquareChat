"""OpenRouter as a built-in provider: model list, settings, and the reply loop (network faked)."""
import json

import pytest

from app.llm import openrouter, runtime

FAKE = [
    {"id": "openai/gpt-test", "name": "OpenAI: GPT Test", "price_in": 0.4, "price_out": 1.6, "price_cached": 0.1,
     "context": 400000, "vision": True, "tools": True, "created": 2},
    {"id": "tiny/no-tools", "name": "Tiny (no tools)", "price_in": 0.0, "price_out": 0.0, "price_cached": None,
     "context": 8000, "vision": False, "tools": False, "created": 1},
]


@pytest.fixture()
def fake_catalog(monkeypatch):
    monkeypatch.setattr(openrouter, "catalog", lambda refresh=False: FAKE)


def test_slim_reads_openrouter_prices():
    m = openrouter._slim({"id": "x/y", "name": "Y", "context_length": 1000,
                          "pricing": {"prompt": "0.000003", "completion": "0.000015", "input_cache_read": "0.0000003"},
                          "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                          "supported_parameters": ["tools", "max_tokens"]})
    assert (m["price_in"], m["price_out"], m["price_cached"], m["vision"], m["tools"]) == (3.0, 15.0, 0.3, True, True)
    assert openrouter._slim({"id": "x/y:batch", "pricing": {}}) is None


def test_needs_key(fake_catalog, monkeypatch):
    monkeypatch.setattr(openrouter, "has_key", lambda: False)
    with pytest.raises(ValueError, match="OPENROUTER_API_KEY"):
        runtime.resolve({"provider": "openrouter", "model": "openai/gpt-test"})


def test_resolve_uses_catalog_prices(fake_catalog, monkeypatch):
    monkeypatch.setattr(openrouter, "has_key", lambda: True)
    monkeypatch.setattr(openrouter, "api_key", lambda: "sk-or-test")
    cfg = runtime.resolve({"provider": "openrouter", "model": "openai/gpt-test"})
    assert (cfg.kind, cfg.base_url, cfg.price_in, cfg.price_out, cfg.tools) == ("openai", openrouter.BASE_URL, 0.4, 1.6, True)
    assert runtime.resolve({"provider": "openrouter", "model": "tiny/no-tools"}).tools is False
    with pytest.raises(ValueError, match="no model"):
        runtime.resolve({"provider": "openrouter", "model": "nope/nope"})


def test_search_and_saved_models(client, admin, fake_catalog):
    r = client.get("/api/admin/settings/openrouter/models?q=gpt", headers=admin).json()
    assert [m["id"] for m in r["models"]] == ["openai/gpt-test"] and r["total"] == 2
    assert client.get("/api/admin/settings/openrouter/models?tools_only=true", headers=admin).json()["models"][0]["tools"]
    before = client.get("/api/admin/settings/llm", headers=admin).json()
    assert client.put("/api/admin/settings/openrouter", headers=admin, json={"models": ["openai/gpt-test", "openai/gpt-test"]}).json() == {"models": ["openai/gpt-test"]}
    after = client.get("/api/admin/settings/llm", headers=admin).json()
    assert [m["id"] for m in after["openrouter"]["models"]] == ["openai/gpt-test"]
    assert after["openrouter"]["models"][0]["price_in"] == 0.4
    assert after["providers"] == before["providers"] and after["chat"] == before["chat"]
    # the full settings save keeps the OpenRouter list
    client.put("/api/admin/settings/llm", headers=admin, json={"chat": after["chat"], "providers": [], "usd_bdt": 126})
    assert [m["id"] for m in client.get("/api/admin/settings/llm", headers=admin).json()["openrouter"]["models"]] == ["openai/gpt-test"]
    client.put("/api/admin/settings/openrouter", headers=admin, json={"models": []})


class _Resp:
    def __init__(self, body):
        self.status_code, self._b, self.text = 200, body, json.dumps(body)

    def json(self):
        return self._b


def test_reply_loop_cost_and_no_tools(client, monkeypatch):
    """OpenRouter's charged cost is used; models without tool support get no tools and no photos."""
    from PIL import Image

    from app.llm import agent
    from app.llm.trace import Trace
    sent = []

    class FakeClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

        def post(self, url, headers=None, json=None):
            sent.append({"url": url, "headers": headers, "body": json})
            return _Resp({"model": json["model"], "choices": [{"finish_reason": "stop", "message": {"content": "Ji, ache!"}}],
                          "usage": {"prompt_tokens": 1000, "completion_tokens": 20, "cost": 0.00123}})
    monkeypatch.setattr(agent.httpx, "Client", FakeClient)
    cfg = runtime.ChatConfig("openrouter", "openai", "tiny/no-tools", "low", "OpenRouter", openrouter.BASE_URL,
                             "sk-or-test", 0, 0, None, vision=False, tools=False)
    tr = Trace(verbose=True)
    res = agent._openai(None, None, [], "earbuds ache?", [Image.new("RGB", (8, 8))], "ctx", cfg, tr)
    assert res.text == "Ji, ache!" and res.calls[0]["cost_usd"] == 0.00123
    body = sent[0]["body"]
    assert "tools" not in body
    assert all(isinstance(c, dict) and c.get("type") != "image_url" for m in body["messages"] if isinstance(m["content"], list) for c in m["content"])
    assert sent[0]["headers"]["Authorization"] == "Bearer sk-or-test" and "X-Title" in sent[0]["headers"]
    titles = [s["title"] for s in tr.steps]
    assert "Photo not sent to this model" in titles and "No tools for this model" in titles


def test_text_written_next_to_tool_call_is_kept(client, monkeypatch):
    """Gemini/GPT often answer in the same message as the tool call and end with an empty message."""
    from app.llm import agent
    from app.llm.trace import Trace
    turns = iter([
        {"choices": [{"finish_reason": "tool_calls", "message": {"content": "Ji, ache! Chobi pathalam 👇", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "get_my_orders", "arguments": "{}"}}]}}], "usage": {}},
        {"choices": [{"finish_reason": "stop", "message": {"content": ""}}], "usage": {}},
    ])

    class FakeClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, headers=None, json=None): return _Resp(next(turns))
    monkeypatch.setattr(agent.httpx, "Client", FakeClient)
    monkeypatch.setattr(agent, "run_tool", lambda name, args, db, conv: {"ok": True})
    cfg = runtime.ChatConfig("openrouter", "openai", "google/x", "low", "OpenRouter", openrouter.BASE_URL, "k")
    tr = Trace(verbose=True)
    res = agent._openai(None, None, [], "earbuds ache?", [], "ctx", cfg, tr)
    assert res.text == "Ji, ache! Chobi pathalam 👇"
    assert "Reply text came with the tool call" in [s["title"] for s in tr.steps]
