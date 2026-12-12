"""Load test for the support system.

Simulates Bangladeshi customers chatting (text in Bangla/Banglish/English, and product screenshots),
WhatsApp/Messenger webhook bursts, and agents using the dashboard.

Run against a server started with LLM_MODE=mock to measure OUR system (retrieval, DB, API) without
spending money on Claude. See docs/LOAD_TEST.md.

  locust -f loadtest/locustfile.py --host http://localhost:8000 --headless -u 50 -r 5 -t 2m --csv docs/results/load_50u
"""
import random
import uuid
from pathlib import Path

from locust import HttpUser, between, task

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = [
    "earbuds er dam koto?", "ঢাকার বাইরে ডেলিভারি চার্জ কত?", "Does the watch support calling?",
    "power bank diye laptop charge hobe?", "fan koto ghonta cholbe?", "bkash e payment kora jabe?",
    "অর্ডার করব কিভাবে?", "speaker e FM radio ache?", "product kharap hole ki korbo?", "apnader shop kothay?",
]
IMAGES = [p.read_bytes() for p in (ROOT / "data" / "eval" / "images").rglob("*.jpg")][:10]


class Customer(HttpUser):
    """A customer on the website chat: mostly text, sometimes a screenshot."""
    weight = 6
    wait_time = between(2, 6)

    def on_start(self):
        self.sid = f"load-{uuid.uuid4().hex[:10]}"

    @task(4)
    def ask(self):
        self.client.post("/api/chat", data={"session_id": self.sid, "text": random.choice(QUESTIONS)}, name="/api/chat [text]")

    @task(1)
    def screenshot(self):
        if IMAGES:
            self.client.post("/api/chat", data={"session_id": self.sid, "text": "eta koto?"},
                             files={"image": ("s.jpg", random.choice(IMAGES), "image/jpeg")}, name="/api/chat [image]")


class MetaWebhook(HttpUser):
    """Meta delivering Messenger messages: must always answer 200 fast."""
    weight = 3
    wait_time = between(1, 3)

    @task
    def messenger(self):
        psid = f"psid-{random.randint(1, 300)}"
        self.client.post("/webhooks/messenger", json={"object": "page", "entry": [{"id": "P", "messaging": [{
            "sender": {"id": psid}, "recipient": {"id": "P"},
            "message": {"mid": uuid.uuid4().hex, "text": random.choice(QUESTIONS)}}]}]}, name="/webhooks/messenger")


class Agent(HttpUser):
    """A shop employee with the dashboard open (polling)."""
    weight = 1
    wait_time = between(3, 5)

    def on_start(self):
        r = self.client.post("/api/login", json={"password": "admin123"})
        self.h = {"Authorization": f"Bearer {r.json()['token']}"}

    @task(3)
    def inbox(self):
        self.client.get("/api/admin/conversations", headers=self.h, name="/api/admin/conversations")

    @task(1)
    def stats(self):
        self.client.get("/api/admin/stats", headers=self.h, name="/api/admin/stats")

    @task(1)
    def orders(self):
        self.client.get("/api/admin/orders", headers=self.h, name="/api/admin/orders")
