"""Test lab, reply breakdowns and LLM settings (runs in LLM_MODE=mock: no API calls)."""


def test_lab_chat_records_breakdown(client, admin):
    r = client.post("/api/admin/lab/chat", data={"session_id": "lab-1", "text": "dhakar baire delivery charge koto?"},
                    headers=admin).json()
    assert r["reply"] and r["message_id"]
    t = client.get(f"/api/admin/traces/{r['message_id']}", headers=admin).json()
    kinds = [s["kind"] for s in t["steps"]]
    assert kinds[0] == "input" and kinds[-1] == "output"
    assert "embed" in kinds and "search" in kinds
    keywords = next(s for s in t["steps"] if s["title"] == "Keyword matches")
    assert "section-delivery" in keywords["data"]["policy_words"]
    ctx = next(s for s in t["steps"] if s["title"] == "Context for the AI")
    assert any(c["id"] == "section-delivery" for c in ctx["data"]["chunks"])
    assert t["totals"]["retrieval_ms"] >= 0
    hist = client.get("/api/admin/lab/lab-1", headers=admin).json()
    assert hist["messages"][1]["has_trace"] and hist["messages"][1]["meta"]  # admin view keeps the details


def test_lab_photo_breakdown(client, admin):
    from app.config import get_settings
    f = next((get_settings().data_dir / "eval" / "images" / "GG-FN04").iterdir())
    r = client.post("/api/admin/lab/chat", data={"session_id": "lab-2", "text": ""},
                    files={"image": (f.name, f.read_bytes(), "image/jpeg")}, headers=admin).json()
    t = client.get(f"/api/admin/traces/{r['message_id']}", headers=admin).json()
    titles = [s["title"] for s in t["steps"]]
    assert "Photo → vector" in titles and "Image search (FAISS)" in titles and "Confident photo match" in titles


def test_compare_is_dry_run(client, admin):
    hist = client.get("/api/admin/lab/lab-1", headers=admin).json()
    cust = hist["messages"][0]["id"]
    r = client.post("/api/admin/lab/compare", json={"message_id": cust, "configs": [{"provider": "anthropic", "model": "claude-haiku-5-5"}]},
                    headers=admin).json()
    assert len(r["results"]) == 1 and r["results"][0]["reply"]
    assert r["results"][0]["trace"]["steps"][1]["title"] == "Comparison run"
    assert len(client.get("/api/admin/lab/lab-1", headers=admin).json()["messages"]) == len(hist["messages"])


def test_llm_settings_keys_are_masked(client, admin):
    body = {"chat": {"provider": "anthropic", "model": "claude-haiku-5-5", "effort": "low"},
            "providers": [{"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1/", "api_key": "sk-or-1234567890abcdef",
                           "models": ["some/model"], "price_in": 1, "price_out": 2}]}
    r = client.put("/api/admin/settings/llm", json=body, headers=admin)
    assert r.status_code == 200
    p = r.json()["providers"][0]
    assert p["id"] == "openrouter" and p["has_key"] and "api_key" not in p and p["base_url"] == "https://openrouter.ai/api/v1"
    body["providers"][0]["api_key"] = ""  # empty = keep the saved key
    assert client.put("/api/admin/settings/llm", json=body, headers=admin).json()["providers"][0]["has_key"]
    bad = {**body, "chat": {"provider": "nope", "model": "x"}}
    assert client.put("/api/admin/settings/llm", json=bad, headers=admin).status_code == 400
    assert client.post("/api/admin/lab/chat", data={"session_id": "lab-3", "text": "hi", "provider": "nope"},
                       headers=admin).status_code == 400
    client.put("/api/admin/settings/llm", json={"chat": body["chat"], "providers": []}, headers=admin)
