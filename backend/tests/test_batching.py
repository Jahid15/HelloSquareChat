"""A burst of quick customer messages gets one reply that answers all of them."""
import threading
import time


def test_burst_gets_one_reply(client, admin):
    sid = "burst-1"
    texts = ["hi", "earbuds er dam koto?", "kalo ta ache?"]
    replies = {}

    def send(i, t):
        time.sleep(i * 0.1)  # typed quickly, 0.1 s apart (quiet time in tests is 0.4 s)
        replies[i] = client.post("/api/chat", data={"session_id": sid, "text": t}).json()

    threads = [threading.Thread(target=send, args=(i, t)) for i, t in enumerate(texts)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    hist = client.get(f"/api/chat/{sid}").json()
    roles = [m["role"] for m in hist["messages"]]
    assert roles == ["customer", "customer", "customer", "bot"], roles
    assert not hist["typing"]
    # every request was answered by the same single reply
    assert len({r["reply"] for r in replies.values()}) == 1
    answered = {tuple(r["answers"]) for r in replies.values()}
    assert len(answered) == 1 and len(next(iter(answered))) == 3

    conv = hist["conversation_id"]
    full = client.get(f"/api/admin/conversations/{conv}", headers=admin).json()["messages"]
    bot = full[-1]
    assert bot["meta"]["answers"] == [m["id"] for m in full[:3]]
    t = client.get(f"/api/admin/traces/{bot['id']}", headers=admin).json()
    assert t["steps"][0]["title"] == "Customer messages (3, answered together)"
    assert t["steps"][1]["title"] == "Waited for the customer to finish typing"


def test_no_wait_returns_at_once_and_reply_follows(client):
    sid = "burst-2"
    t0 = time.perf_counter()
    r = client.post("/api/chat", data={"session_id": sid, "text": "delivery charge koto?", "wait": "false"}).json()
    assert r["reply"] is None and r["message_id"] and time.perf_counter() - t0 < 0.4
    assert client.get(f"/api/chat/{sid}").json()["typing"]
    for _ in range(50):
        h = client.get(f"/api/chat/{sid}").json()
        if not h["typing"] and h["messages"][-1]["role"] == "bot":
            break
        time.sleep(0.1)
    assert [m["role"] for m in h["messages"]] == ["customer", "bot"]


def test_separate_turns_get_separate_replies(client):
    sid = "burst-3"
    a = client.post("/api/chat", data={"session_id": sid, "text": "earbuds er dam?"}).json()
    b = client.post("/api/chat", data={"session_id": sid, "text": "delivery koto din lage?"}).json()
    assert a["answers"] != b["answers"] and len(b["answers"]) == 1
    roles = [m["role"] for m in client.get(f"/api/chat/{sid}").json()["messages"]]
    assert roles == ["customer", "bot", "customer", "bot"]


def test_history_keeps_reply_made_while_burst_arrived():
    """m1 answered by b1; m2 arrived while b1 was being written (so b1 has a higher id than m2).
    The reply to m2 must see m1 and b1 as history, not merge m1 into its turn again."""
    from types import SimpleNamespace as NS

    from app.llm.agent import _history
    m1 = NS(id=1, role="customer", text="hi", image=None, meta={})
    m2 = NS(id=2, role="customer", text="dam koto?", image=None, meta={})
    b1 = NS(id=3, role="bot", text="Hello!", image=None, meta={})
    m3 = NS(id=4, role="customer", text="(next burst)", image=None, meta={})
    conv = NS(messages=[m1, m2, b1, m3])
    hist, pending = _history(conv, 2, 12, {2})
    assert hist == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello!"}]
    assert pending == ""


def test_compare_replays_whole_burst(client, admin):
    sid = "lab-burst"
    def send(i, t):
        time.sleep(i * 0.1)
        client.post("/api/admin/lab/chat", data={"session_id": sid, "text": t}, headers=admin)
    ths = [threading.Thread(target=send, args=(i, t)) for i, t in enumerate(["hi", "earbuds dam?"])]
    [t.start() for t in ths]; [t.join() for t in ths]
    msgs = client.get(f"/api/admin/lab/{sid}", headers=admin).json()["messages"]
    assert [m["role"] for m in msgs] == ["customer", "customer", "bot"]
    r = client.post("/api/admin/lab/compare", headers=admin,
                    json={"message_id": msgs[1]["id"], "configs": [{"provider": "anthropic", "model": "claude-haiku-5-5", "effort": "low"}]}).json()
    first = (r["results"] if isinstance(r, dict) else r)[0]
    assert first["trace"]["steps"][0]["title"].startswith("Customer messages (2")


def _slow_mock(monkeypatch, tools=()):
    """Mock replies that take 1 s to write, like a real AI call."""
    import app.services.chat as chat
    real = chat.mock_agent

    def slow(retrieval):
        time.sleep(1.0)
        r = real(retrieval)
        r.tools_used = [{"name": t, "input": {}, "ok": True} for t in tools]
        return r
    monkeypatch.setattr(chat, "mock_agent", slow)


def _late_burst(client, sid):
    """hello, then (after the pause, while the reply is being written) another message."""
    out = {}
    def first():
        out[0] = client.post("/api/chat", data={"session_id": sid, "text": "hello"}).json()
    th = threading.Thread(target=first); th.start()
    time.sleep(0.4 + 0.5)  # quiet time in tests is 0.4 s: the draft is half written now
    out[1] = client.post("/api/chat", data={"session_id": sid, "text": "are you?"}).json()
    th.join()
    return out, client.get(f"/api/chat/{sid}").json()


def test_message_during_draft_redoes_the_reply(client, admin, monkeypatch):
    _slow_mock(monkeypatch)
    out, hist = _late_burst(client, "slow-1")
    assert [m["role"] for m in hist["messages"]] == ["customer", "customer", "bot"]
    assert out[0]["answers"] == out[1]["answers"] and len(out[0]["answers"]) == 2
    conv = hist["conversation_id"]
    bot = client.get(f"/api/admin/conversations/{conv}", headers=admin).json()["messages"][-1]
    assert bot["meta"]["redone"] == 1
    titles = [s["title"] for s in client.get(f"/api/admin/traces/{bot['id']}", headers=admin).json()["steps"]]
    assert "Draft 1 thrown away: customer kept typing" in titles


def test_draft_that_changed_something_is_still_sent(client, monkeypatch):
    _slow_mock(monkeypatch, tools=["create_order"])
    out, hist = _late_burst(client, "slow-2")
    assert [m["role"] for m in hist["messages"]] == ["customer", "customer", "bot", "bot"]
    assert out[0]["answers"] != out[1]["answers"]


def test_reply_wait_setting_keeps_providers(client, admin):
    before = client.get("/api/admin/settings/llm", headers=admin).json()
    r = client.put("/api/admin/settings/reply-wait", headers=admin, json={"quiet": 20})
    assert r.status_code == 200 and r.json() == {"quiet": 20.0, "max": 60.0}  # max grew with the gap
    after = client.get("/api/admin/settings/llm", headers=admin).json()
    assert after["reply_wait"] == {"quiet": 20.0, "max": 60.0}
    assert after["providers"] == before["providers"] and after["chat"] == before["chat"]
    assert client.put("/api/admin/settings/reply-wait", headers=admin, json={"quiet": 99}).status_code == 400
    # back to the test value so other tests stay fast
    client.put("/api/admin/settings/reply-wait", headers=admin, json={"quiet": 0.4, "max": 3})


def test_many_customers_at_once(client, admin, monkeypatch):
    """12 customers each send 2 quick messages at the same moment. Each gets exactly one reply that
    answers only their own messages, and never more than MAX_PARALLEL_REPLIES (3 in tests) run at once."""
    import app.services.chat as chat
    _slow_mock(monkeypatch)  # each reply takes 1 s
    chat._stats["peak_writing"] = 0
    n = 12
    sent: dict[int, list[int]] = {i: [] for i in range(n)}

    def customer(i):
        for t in (f"customer {i} hello", f"customer {i} earbuds dam?"):
            r = client.post("/api/chat", data={"session_id": f"many-{i}", "text": t, "wait": "false"}).json()
            sent[i].append(r["message_id"])
            time.sleep(0.1)

    t0 = time.monotonic()
    ths = [threading.Thread(target=customer, args=(i,)) for i in range(n)]
    [t.start() for t in ths]; [t.join() for t in ths]
    for _ in range(200):
        if client.get("/api/health").json()["replies"]["writing"] == 0 and all(
                not client.get(f"/api/chat/many-{i}").json()["typing"] for i in range(n)):
            break
        time.sleep(0.1)
    took = time.monotonic() - t0

    for i in range(n):
        h = client.get(f"/api/chat/many-{i}").json()
        assert [m["role"] for m in h["messages"]] == ["customer", "customer", "bot"], (i, h["messages"])
        full = client.get(f"/api/admin/conversations/{h['conversation_id']}", headers=admin).json()["messages"]
        assert full[-1]["meta"]["answers"] == sent[i]  # its own two messages, nobody else's
    assert chat._stats["peak_writing"] <= 3
    assert took < 12  # 12 replies x 1 s in slots of 3 ≈ 4-5 s, not 12 s one by one
