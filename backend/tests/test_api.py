import hashlib
import hmac
import json
import time

from app.channels.meta import split_text
from app.config import get_settings


def test_health(client):
    r = client.get("/api/health").json()
    assert r["ok"] and r["indexes"]["text"] and r["indexes"]["image"]


def test_web_chat_text_and_image(client, admin):
    r = client.post("/api/chat", data={"session_id": "pytest-1", "text": "power bank er dam koto?"})
    assert r.status_code == 200 and r.json()["reply"]
    img = get_settings().data_dir / "eval" / "images" / "HS-FN04"
    f = next(img.iterdir())
    r = client.post("/api/chat", data={"session_id": "pytest-1", "text": ""}, files={"image": (f.name, f.read_bytes(), "image/jpeg")})
    assert "HS-FN04" in r.json()["reply"]  # mock agent names the confident image match
    pub = client.get("/api/chat/pytest-1").json()
    hist = pub["messages"]
    assert [m["role"] for m in hist] == ["customer", "bot", "customer", "bot"]
    assert all(m["meta"] == {} for m in hist)  # internal details stay out of the public endpoint
    full = client.get(f"/api/admin/conversations/{pub['conversation_id']}", headers=admin).json()["messages"]
    assert full[2]["meta"]["retrieval"]["confident_sku"] == "HS-FN04"


def test_empty_message_rejected(client):
    assert client.post("/api/chat", data={"session_id": "pytest-2", "text": "  "}).status_code == 400


def test_admin_requires_login(client):
    assert client.get("/api/admin/stats").status_code == 401
    assert client.post("/api/login", json={"password": "nope"}).status_code == 401
    assert client.get("/api/health").json()["login"] is True


def test_open_demo_needs_no_login(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "admin_login", False)
    assert client.get("/api/health").json()["login"] is False
    assert client.get("/api/admin/stats").status_code == 200
    assert client.post("/api/login", json={"password": ""}).status_code == 200


def test_messenger_verify(client):
    ok = client.get("/webhooks/messenger", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get("/webhooks/messenger", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"})
    assert bad.status_code == 403


def _wait_for(client, admin, channel, ext, n, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        for c in client.get("/api/admin/conversations", headers=admin).json():
            if c["customer"]["channel"] == channel and c["customer"]["external_id"] == ext:
                d = client.get(f"/api/admin/conversations/{c['id']}", headers=admin).json()
                if len(d["messages"]) >= n:
                    return d
        time.sleep(0.3)
    raise AssertionError("message not processed")


def test_messenger_message_and_business_suite_takeover(client, admin):
    body = {"object": "page", "entry": [{"id": "P", "messaging": [
        {"sender": {"id": "PSID-9"}, "recipient": {"id": "P"}, "message": {"mid": "mid-1", "text": "delivery charge koto?"}}]}]}
    assert client.post("/webhooks/messenger", json=body).status_code == 200
    client.post("/webhooks/messenger", json=body)  # Meta retry: must be ignored
    d = _wait_for(client, admin, "messenger", "PSID-9", 2)
    assert [m["role"] for m in d["messages"]] == ["customer", "bot"]

    echo = {"object": "page", "entry": [{"id": "P", "messaging": [
        {"sender": {"id": "P"}, "recipient": {"id": "PSID-9"}, "message": {"mid": "mid-2", "is_echo": True, "text": "Ami Rafi, help korchi"}}]}]}
    client.post("/webhooks/messenger", json=echo)
    d = _wait_for(client, admin, "messenger", "PSID-9", 3)
    assert d["mode"] == "human" and d["messages"][-1]["role"] == "agent"

    # While a human is handling the chat the bot stays quiet
    body["entry"][0]["messaging"][0]["message"] = {"mid": "mid-3", "text": "ok thanks"}
    client.post("/webhooks/messenger", json=body)
    d = _wait_for(client, admin, "messenger", "PSID-9", 4)
    assert d["messages"][-1]["role"] == "customer"


def test_whatsapp_message(client, admin):
    body = {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "contacts": [{"wa_id": "8801711111111", "profile": {"name": "Karim"}}],
        "messages": [{"from": "8801711111111", "id": "wamid.1", "type": "text", "text": {"body": "smart watch e call kora jay?"}}]}}]}]}
    assert client.post("/webhooks/whatsapp", json=body).status_code == 200
    d = _wait_for(client, admin, "whatsapp", "8801711111111", 2)
    assert d["customer"]["name"] == "Karim"


def test_signature_checked_when_secret_set(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "meta_app_secret", "topsecret")
    raw = json.dumps({"object": "page", "entry": []}).encode()
    assert client.post("/webhooks/messenger", content=raw, headers={"content-type": "application/json"}).status_code == 403
    sig = "sha256=" + hmac.new(b"topsecret", raw, hashlib.sha256).hexdigest()
    ok = client.post("/webhooks/messenger", content=raw, headers={"content-type": "application/json", "x-hub-signature-256": sig})
    assert ok.status_code == 200


def test_dashboard_reply_and_mode(client, admin):
    client.post("/api/chat", data={"session_id": "pytest-agent", "text": "hello"})
    conv = next(c for c in client.get("/api/admin/conversations", headers=admin).json() if c["customer"]["external_id"] == "pytest-agent")
    r = client.post(f"/api/admin/conversations/{conv['id']}/reply", json={"text": "Ji bolun"}, headers=admin)
    assert r.json()["role"] == "agent"
    assert client.get(f"/api/admin/conversations/{conv['id']}", headers=admin).json()["mode"] == "human"
    client.post(f"/api/admin/conversations/{conv['id']}/mode", json={"mode": "ai"}, headers=admin)
    assert client.get(f"/api/admin/conversations/{conv['id']}", headers=admin).json()["mode"] == "ai"


def test_stats(client, admin):
    s = client.get("/api/admin/stats", headers=admin).json()
    assert s["conversations"] >= 1 and "by_channel" in s


def test_split_text():
    parts = split_text("a" * 4500, 1900)
    assert [len(p) for p in parts] == [1900, 1900, 700]
    assert split_text("line1\nline2", 1900) == ["line1\nline2"]
