from app.llm.trace import timing_summary


def step(kind, title, ms, **data):
    return {"kind": kind, "title": title, "summary": "", "at_ms": 0, "ms": ms, "data": data}


def test_timing_splits_wait_queue_and_work():
    steps = [
        step("input", "Customer message", None),
        step("decision", "Waited for the customer to finish typing", 5000),  # includes the 1 s queue
        step("decision", "Waited for a free reply slot", 1000),
        step("embed", "Question → vector", 40),
        step("search", "Text search (FAISS)", 3),
        step("search", "Keyword matches", 2),
        step("prompt", "Prompt sent to the AI", None, history=[{}, {}, {}]),
        step("llm", "AI call 1", 1200),
        step("tool", "Tool: quote_order", 15),
        step("llm", "AI call 2", 800),
        step("output", "Reply sent to the customer", None),
    ]
    t = timing_summary(steps, work_ms=2100)
    assert t["wait_ms"] == 4000 and t["queue_ms"] == 1000
    assert t["vector_ms"] == 40 and t["search_ms"] == 5 and t["ai_ms"] == [1200, 800] and t["tools_ms"] == 15
    assert t["other_ms"] == 2100 - 40 - 5 - 2000 - 15
    assert t["total_ms"] == 4000 + 1000 + 2100  # wait + queue + work, nothing counted twice
    assert t["history"] == 3


def test_lab_reply_carries_timing(client, admin):
    r = client.post("/api/admin/lab/chat", headers=admin,
                    data={"session_id": "pytest-timing", "text": "Fan er dam koto?", "wait": "true"})
    assert r.status_code == 200
    bots = [m for m in client.get("/api/admin/lab/pytest-timing", headers=admin).json()["messages"] if m["role"] == "bot"]
    t = bots[-1]["meta"]["timing"]
    assert t["total_ms"] >= t["work_ms"] > 0 and t["vector_ms"] >= 0 and isinstance(t["ai_ms"], list)
