"""API usage ledger: tokens and estimated dollar cost of every Claude request.

Anthropic has no API that returns the prepaid credit balance, so the dashboard estimates it:
the balance you typed in (from the Console's billing page) minus what this ledger recorded since.
Prices are list prices per million tokens (Dec 2026); check https://www.anthropic.com/pricing if they change.
"""
import logging
import queue
import threading
import time

log = logging.getLogger(__name__)

# model: (input, output, cache read, 5-minute cache write) in USD per million tokens
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
    "claude-sonnet-5": (2.0, 10.0, 0.20, 2.5),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-8": (5.0, 25.0, 0.50, 6.25),
    "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0),
    "claude-fable-5-1": (10.0, 50.0, 0.25, 12.5),
    "claude-haiku-4-5": (1.0, 5.0, 0.10, 1.25),
}
# Claude Haiku 5.5 has a second rate card for prompts over 100K tokens.
LONG_PROMPT = {"claude-haiku-5-5": (100_000, (0.50, 2.50, 0.05, 0.625))}
WEB_SEARCH_USD = 0.01  # $10 per 1,000 searches


def price(model: str) -> tuple[float, float, float, float]:
    for name, p in PRICES.items():
        if model == name or model.startswith(name):
            return p
    return PRICES["claude-opus-5-5"]  # unknown model: assume a mid-high price rather than zero


def usage_of(resp, requested_model: str, ms: int = 0) -> dict:
    """Tokens and cost of one response. Uses the model that actually answered (a fallback may differ)."""
    u = resp.usage
    model = getattr(resp, "model", None) or requested_model
    stu = getattr(u, "server_tool_use", None)
    cc = getattr(u, "cache_creation", None)
    d = {
        "model": model,
        "input": u.input_tokens or 0,
        "output": u.output_tokens or 0,
        "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
        "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
        "cache_write_1h": (getattr(cc, "ephemeral_1h_input_tokens", 0) or 0) if cc else 0,
        "web_searches": (getattr(stu, "web_search_requests", 0) or 0) if stu else 0,
        "ms": ms,
    }
    d["cost_usd"] = cost(d)
    return d


def cost(d: dict) -> float:
    pin, pout, pread, pwrite = price(d["model"])
    prompt = d["input"] + d["cache_read"] + d["cache_write"]
    long = LONG_PROMPT.get(d["model"])
    if long and prompt > long[0]:
        pin, pout, pread, pwrite = long[1]
    w1h = min(d.get("cache_write_1h", 0), d["cache_write"])
    usd = (d["input"] * pin + d["output"] * pout + d["cache_read"] * pread
           + (d["cache_write"] - w1h) * pwrite + w1h * pin * 2) / 1e6
    return round(usd + d.get("web_searches", 0) * WEB_SEARCH_USD, 6)


def fmt_tokens(c: dict) -> str:
    prompt = c["input"] + c["cache_read"] + c["cache_write"]
    cached = f" ({round(100 * c['cache_read'] / prompt)}% cached)" if c["cache_read"] and prompt else ""
    return f"{prompt:,} in{cached} / {c['output']:,} out"


def total(calls: list[dict]) -> dict:
    """Sum of several calls (one bot reply can take several requests when tools are used)."""
    t = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "web_searches": 0, "cost_usd": 0.0}
    for c in calls:
        for k in t:
            t[k] += c.get(k, 0)
    t["cost_usd"] = round(t["cost_usd"], 6)
    t["calls"] = len(calls)
    # "context": the largest prompt sent in one request = how much the bot had to read (system prompt,
    # catalogue, conversation memory, retrieved facts, tool results)
    t["context"] = max((c["input"] + c["cache_read"] + c["cache_write"] for c in calls), default=0)
    prompt = t["input"] + t["cache_read"] + t["cache_write"]
    t["cache_hit"] = round(t["cache_read"] / prompt, 3) if prompt else 0.0
    if calls:
        t["model"] = calls[-1]["model"]
    return t


# ---------------- writer ----------------
# Rows are written by one background thread, so a caller that holds a database transaction
# (the media worker, a request) never waits on, or deadlocks with, the ledger.
_q: "queue.Queue[tuple]" = queue.Queue()
_started = False
_start_lock = threading.Lock()


def record(calls: list[dict], source: str, conversation_id: int | None = None, message_id: int | None = None,
           note: str | None = None) -> None:
    if not calls:
        return
    global _started
    with _start_lock:
        if not _started:
            threading.Thread(target=_writer, name="api-ledger", daemon=True).start()
            _started = True
    _q.put((calls, source, conversation_id, message_id, (note or "")[:200] or None))


def flush(timeout: float = 10) -> None:
    """Wait until queued rows are written (tests, shutdown)."""
    end = time.monotonic() + timeout
    while _q.unfinished_tasks and time.monotonic() < end:
        time.sleep(0.02)


def _writer() -> None:
    from ..db import SessionLocal
    from ..models import ApiCall
    while True:
        calls, source, conv_id, msg_id, note = _q.get()
        try:
            with SessionLocal() as db:
                for c in calls:
                    db.add(ApiCall(source=source, model=c["model"], input_tokens=c["input"], output_tokens=c["output"],
                                   cache_read=c["cache_read"], cache_write=c["cache_write"],
                                   web_searches=c.get("web_searches", 0), cost_usd=c["cost_usd"], ms=c.get("ms", 0),
                                   conversation_id=conv_id, message_id=msg_id, note=note))
                db.commit()
        except Exception:
            log.exception("could not write API usage")
        finally:
            _q.task_done()


def backfill() -> int:
    """One-time: turn the token counts saved on old bot replies into ledger rows."""
    from sqlalchemy import func, select

    from ..db import SessionLocal
    from ..models import ApiCall, Message
    with SessionLocal() as db:
        if db.scalar(select(func.count(ApiCall.id))):
            return 0
        n = 0
        for m in db.scalars(select(Message).where(Message.role == "bot")):
            u, model = (m.meta or {}).get("usage"), (m.meta or {}).get("model")
            if not u or not model or model == "mock":
                continue
            d = {"model": model, "input": u.get("input", 0), "output": u.get("output", 0),
                 "cache_read": u.get("cache_read", 0), "cache_write": u.get("cache_write", 0)}
            d["cost_usd"] = cost(d)
            db.add(ApiCall(created_at=m.created_at, source="chat", model=model, input_tokens=d["input"],
                           output_tokens=d["output"], cache_read=d["cache_read"], cache_write=d["cache_write"],
                           cost_usd=d["cost_usd"], ms=(m.meta or {}).get("llm_ms", 0),
                           conversation_id=m.conversation_id, message_id=m.id, note="from saved message"))
            m.meta = {**m.meta, "usage": {**u, "cost_usd": d["cost_usd"]}}
            n += 1
        db.commit()
        return n
