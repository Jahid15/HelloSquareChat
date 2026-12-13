"""One entry point for every channel (Messenger, WhatsApp, web chat, test lab).

Customers often send a burst of short messages ("hi" / "earbuds er dam?" / "kalo ta"). Each message
is saved at once, but the reply waits for a quiet moment (REPLY_QUIET_SECONDS after the last message,
at most REPLY_MAX_WAIT_SECONDS after the first) and then answers the whole burst in one reply.
Only one reply per conversation is made at a time; messages that arrive meanwhile go into the next one.
The waiting happens in memory, so run one backend process (unanswered messages are picked up again on start).
"""
import asyncio
import io
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..llm import costs, runtime
from ..llm.agent import mock_agent, run_agent
from ..llm.trace import Trace
from ..models import Conversation, Customer, Message, PromptText, ReplyTrace
from ..rag.retriever import retrieve

log = logging.getLogger(__name__)

HANDOVER_FAIL_TEXT = "দুঃখিত, এই মুহূর্তে উত্তর দিতে সমস্যা হচ্ছে। আমাদের একজন প্রতিনিধি শীঘ্রই আপনাকে উত্তর দেবেন।"


@dataclass
class Incoming:
    channel: str            # messenger | whatsapp | web
    external_id: str        # PSID, WhatsApp number, or web session id
    text: str | None = None
    image_bytes: bytes | None = None
    name: str | None = None


@dataclass
class Outgoing:
    text: str | None        # None: no automatic reply (conversation is with a human, or not answered yet)
    message_id: int | None  # the bot message
    conversation_id: int
    images: list[str] = field(default_factory=list)  # product photos (paths under DATA_DIR) sent after the text
    answers: list[int] = field(default_factory=list)  # customer message ids this reply answers
    customer_message_id: int | None = None
    discarded: dict | None = None  # set when the draft was thrown away because the customer kept typing


def get_conversation(db: Session, channel: str, external_id: str, name: str | None = None) -> Conversation:
    cust = db.scalar(select(Customer).where(Customer.channel == channel, Customer.external_id == external_id))
    if not cust:
        cust = Customer(channel=channel, external_id=external_id, name=name)
        db.add(cust)
        db.flush()
    elif name and not cust.name:
        cust.name = name
    if not cust.conversation:
        db.add(Conversation(customer_id=cust.id))
        db.flush()
        db.refresh(cust)
    return cust.conversation


def save_upload(data: bytes) -> tuple[str, Image.Image]:
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    up = get_settings().uploads_dir
    up.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.jpg"
    img.save(up / name, format="JPEG", quality=88)
    return f"uploads/{name}", img


def upload_path(rel: str):
    """Disk path of a stored customer photo ("uploads/<name>.jpg" lives in uploads_dir)."""
    return get_settings().uploads_dir / rel.split("/", 1)[1] if rel.startswith("uploads/") else get_settings().data_dir / rel


def chat_config(override: dict | None = None) -> runtime.ChatConfig:
    """Model from Settings (or the test lab's choice). A broken setting falls back to the .env model."""
    try:
        return runtime.resolve(override)
    except ValueError as e:
        if override:
            raise
        log.warning("chat setting invalid (%s); using %s", e, get_settings().claude_model)
        s = get_settings()
        return runtime.ChatConfig("anthropic", "anthropic", s.claude_model, s.claude_effort)


def save_prompt(db: Session, text: str, sha: str) -> None:
    if not db.get(PromptText, sha):
        db.add(PromptText(sha=sha, text=text))


def trace_record(tr: Trace, cfg_label: str, calls: list[dict], retrieval_ms: int) -> tuple[dict, list[tuple[str, str]]]:
    """Trace as stored: system prompts replaced by their hash, plus totals for the header."""
    prompts = []
    steps = []
    for st in tr.steps:
        if st["kind"] == "prompt" and "system" in st["data"]:
            st = {**st, "data": {k: v for k, v in st["data"].items() if k != "system"}}
            prompts.append((tr_system(tr, st), st["data"]["system_sha"]))
        steps.append(st)
    u = costs.total(calls)
    totals = {
        "total_ms": tr.to_dict()["total_ms"], "retrieval_ms": retrieval_ms,
        "llm_ms": sum(st["ms"] or 0 for st in tr.steps if st["kind"] == "llm"),
        "tools_ms": sum(st["ms"] or 0 for st in tr.steps if st["kind"] == "tool"),
        "llm_calls": len(calls), "cost_usd": u["cost_usd"], "input": u["input"], "cache_read": u["cache_read"],
        "cache_write": u["cache_write"], "output": u["output"], "model": cfg_label,
        "timing": tr.timing(),
    }
    return {"steps": steps, "totals": totals}, prompts


def tr_system(tr: Trace, stored_step: dict) -> str:
    for st in tr.steps:
        if st["kind"] == "prompt" and st["data"].get("system_sha") == stored_step["data"]["system_sha"]:
            return st["data"]["system"]
    return ""


def _input_step(tr: Trace, msgs: list[Message], channel: str) -> None:
    first = msgs[0].created_at
    tr.add("input", "Customer message" if len(msgs) == 1 else f"Customer messages ({len(msgs)}, answered together)",
           " / ".join((m.text or "(photo)") + (" + photo" if m.image and m.text else "") for m in msgs)[:300],
           channel=channel, text=msgs[-1].text if len(msgs) == 1 else None,
           image=f"/media/{msgs[0].image}" if len(msgs) == 1 and msgs[0].image else None,
           messages=[{"id": m.id, "text": m.text, "image": f"/media/{m.image}" if m.image else None,
                      "after_s": round(((m.created_at - first).total_seconds()), 1)} for m in msgs] if len(msgs) > 1 else None)


# ---------------- receiving ----------------

def receive(db: Session, inc: Incoming) -> tuple[Conversation, Message]:
    """Saves the customer's message right away (the inbox shows it even before the reply)."""
    conv = get_conversation(db, inc.channel, inc.external_id, inc.name)
    image_path = None
    if inc.image_bytes:
        try:
            image_path, _ = save_upload(inc.image_bytes)
        except Exception as e:
            log.warning("bad image from %s: %s", inc.external_id, e)
    msg = Message(conversation_id=conv.id, role="customer", text=inc.text, image=image_path, meta={})
    db.add(msg)
    conv.last_message_at = datetime.now(timezone.utc)
    if conv.status == "closed":
        conv.status = "open"
    if conv.mode == "human":
        conv.unread += 1
    db.commit()
    return conv, msg


def handle_incoming(db: Session, inc: Incoming, override: dict | None = None, wait: bool = True) -> Outgoing:
    """Saves the message and queues the reply. wait=True blocks until the reply that answers this
    message exists (web chat, tests). Messenger/WhatsApp use wait=False: the reply is sent when ready.
    override (test lab only): {provider, model, effort}."""
    conv, msg = receive(db, inc)
    if conv.mode == "human":
        return Outgoing(None, None, conv.id, customer_message_id=msg.id)
    ev = _enqueue(conv.id, msg.id, override)
    if not wait:
        return Outgoing(None, None, conv.id, customer_message_id=msg.id)
    ev.wait(timeout=300)
    with _lock:
        out = _results.pop(msg.id, None)
    return out or Outgoing(None, None, conv.id, customer_message_id=msg.id)


# ---------------- batching ----------------

@dataclass
class _State:
    pending: list[int] = field(default_factory=list)   # customer message ids waiting for a reply
    first_at: float = 0.0
    timer: threading.Timer | None = None
    running: bool = False
    override: dict | None = None
    redone: list[dict] = field(default_factory=list)   # drafts thrown away because the customer kept typing
    queued: bool = False                                # waiting for a free reply slot


# A draft reply that only used these tools can be thrown away and redone when the customer sends
# more while it is being written. Drafts that changed something (order, profile, handover) are sent.
READ_ONLY_TOOLS = {"search_knowledge", "quote_order", "send_product_photos", "get_my_orders"}
MAX_REDOS = 2


_lock = threading.Lock()
_states: dict[int, _State] = {}
_events: dict[int, threading.Event] = {}
_results: dict[int, Outgoing] = {}
# Many customers at once: each conversation has its own timer and batch (they never mix), but only
# this many replies are written at the same time; the rest wait their turn in arrival order.
_slots: threading.Semaphore | None = None
_stats = {"writing": 0, "queued": 0, "peak_writing": 0}


def _slot() -> threading.Semaphore:
    global _slots
    if _slots is None:
        _slots = threading.Semaphore(max(1, get_settings().max_parallel_replies))
    return _slots


def load_now() -> dict:
    """Replies being written / waiting for a slot right now (for the dashboard and load tests)."""
    with _lock:
        return {**_stats, "limit": get_settings().max_parallel_replies,
                "conversations_waiting": sum(1 for st in _states.values() if st.pending)}


def superseded(conv_id: int) -> bool:
    """True if the customer sent another message while this reply was being written."""
    with _lock:
        st = _states.get(conv_id)
        return bool(st and st.pending and len(st.redone) < MAX_REDOS)


def _schedule(conv_id: int, st: _State) -> None:
    """(Re)starts the quiet timer. Call with _lock held."""
    quiet, max_wait = runtime.reply_wait()
    # after a thrown-away draft the customer is clearly still typing: always give them the quiet time
    limit = st.first_at + max_wait + (quiet if st.redone else 0)
    delay = max(0.0, min(quiet, limit - time.monotonic()))
    if st.timer:
        st.timer.cancel()
    st.timer = threading.Timer(delay, _run, [conv_id])
    st.timer.daemon = True
    st.timer.start()


def _enqueue(conv_id: int, msg_id: int, override: dict | None) -> threading.Event:
    with _lock:
        st = _states.setdefault(conv_id, _State())
        if not st.pending:
            st.first_at = time.monotonic()
        st.pending.append(msg_id)
        if override:
            st.override = override
        ev = _events[msg_id] = threading.Event()
        if not st.running and not st.queued:
            _schedule(conv_id, st)  # while a reply is being made or queued, new messages just join it
        return ev


def busy(conv_id: int) -> bool:
    """True while messages wait for a reply or a reply is being made (shown as "typing…")."""
    with _lock:
        st = _states.get(conv_id)
        return bool(st and (st.pending or st.running))


def _run(conv_id: int) -> None:
    with _lock:
        st = _states.get(conv_id)
        if not st or st.running or st.queued or not st.pending:
            return
        st.queued, st.timer = True, None
        _stats["queued"] += 1
    t_q = time.monotonic()
    _slot().acquire()  # wait for a free reply slot; messages that arrive meanwhile join this batch
    try:
        _run_with_slot(conv_id, st, time.monotonic() - t_q)
    finally:
        _slot().release()


def _run_with_slot(conv_id: int, st: _State, queued_s: float) -> None:
    with _lock:
        st.queued = False
        _stats["queued"] -= 1
        _stats["writing"] += 1
        _stats["peak_writing"] = max(_stats["peak_writing"], _stats["writing"])
        batch, st.pending = st.pending, []
        st.running, st.timer = True, None
        override = st.override
        waited = time.monotonic() - st.first_at
        redone = list(st.redone)
    out = None
    try:
        out = answer(conv_id, batch, override, waited, redone, queued_s)
        if out.discarded is not None:  # customer kept typing: answer everything together instead
            with _lock:
                _stats["writing"] -= 1
                st.pending = batch + st.pending
                st.redone.append(out.discarded)
                st.running = False
                _schedule(conv_id, st)
            return
        _deliver(out)
    except Exception:
        log.exception("reply for conversation %s failed", conv_id)
    finally:
        if out is not None and out.discarded is not None:
            return
        with _lock:
            _stats["writing"] -= 1
            st.override, st.redone = None, []
            for mid in batch:
                if out:
                    _results[mid] = out
                ev = _events.pop(mid, None)
                if ev:
                    ev.set()
            if len(_results) > 2000:  # nobody waited for these (Messenger/WhatsApp)
                for k in list(_results)[:1000]:
                    _results.pop(k, None)
            st.running = False
            if st.pending:
                _schedule(conv_id, st)
            else:
                _states.pop(conv_id, None)


def _deliver(out: Outgoing | None) -> None:
    """Sends the reply on Messenger / WhatsApp. Web chat and the test lab read it from the database."""
    if not out or not out.text:
        return
    from ..channels import meta
    with SessionLocal() as db:
        cust = db.get(Conversation, out.conversation_id).customer
        channel, ext = cust.channel, cust.external_id
    if channel == "messenger":
        asyncio.run(_send_all(meta.messenger_send(ext, out.text), meta.messenger_send_images(ext, out.images)))
    elif channel == "whatsapp":
        asyncio.run(_send_all(meta.whatsapp_send(ext, out.text), meta.whatsapp_send_images(ext, out.images)))


async def _send_all(*coros) -> None:
    for c in coros:  # in order: text first, then photos
        await c


def recover_unanswered(max_age_minutes: int = 15) -> int:
    """After a restart: queue recent customer messages that never got a reply."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)
    n = 0
    with SessionLocal() as db:
        for conv in db.scalars(select(Conversation).where(Conversation.mode == "ai",
                                                          Conversation.last_message_at >= cutoff)):
            last = conv.messages[-1] if conv.messages else None
            if last and last.role == "customer":
                _enqueue(conv.id, last.id, None)
                n += 1
    return n


# ---------------- answering ----------------

def answer(conv_id: int, msg_ids: list[int], override: dict | None, waited_s: float = 0.0,
           redone: list[dict] | None = None, queued_s: float = 0.0) -> Outgoing:
    """One reply for one or more customer messages (the newest one is the turn; earlier unanswered
    ones are merged into it). If the customer sends more while the reply is being written and the
    draft changed nothing, the draft is thrown away (Outgoing.discarded) and everything is answered together."""
    s = get_settings()
    with SessionLocal() as db:
        conv = db.get(Conversation, conv_id)
        cust = conv.customer
        if conv.mode == "human":  # a human took over while we waited
            return Outgoing(None, None, conv_id, answers=msg_ids)
        msgs = [m for m in (db.get(Message, i) for i in msg_ids) if m]
        last = msgs[-1]
        images: list[Image.Image] = []
        for m in msgs:
            if m.image and len(images) < 4:
                try:
                    images.append(Image.open(upload_path(m.image)).convert("RGB"))
                except Exception as e:
                    log.warning("could not reopen %s: %s", m.image, e)
        text_all = "\n".join(m.text for m in msgs if m.text) or None

        tr = Trace(verbose=cust.channel == "lab")
        _input_step(tr, msgs, cust.channel)
        quiet, max_wait = runtime.reply_wait()
        tr.add("decision", "Waited for the customer to finish typing",
               f"{waited_s:.1f} s · {len(msgs)} message{'s' if len(msgs) > 1 else ''} in this reply",
               ms=int(waited_s * 1000),
               rule=f"The reply starts after {quiet:g} s without a new message (at most {max_wait:g} s after the first), "
                    "so a burst of short messages gets one answer instead of one per message. "
                    "If another message arrives while the reply is being written, that draft is thrown away "
                    "and all messages are answered together (unless the draft already placed or changed something).")
        if queued_s >= 0.05:
            tr.add("decision", "Waited for a free reply slot",
                   f"{queued_s:.1f} s: {s.max_parallel_replies} replies to other customers were being written",
                   ms=int(queued_s * 1000),
                   rule=f"At most {s.max_parallel_replies} replies are written at the same time (MAX_PARALLEL_REPLIES); "
                        "others wait their turn. Messages the customer sent meanwhile are included in this reply.")
        for i, d in enumerate(redone or [], 1):
            tr.add("decision", f"Draft {i} thrown away: customer kept typing",
                   f"a new message arrived while this draft was being written ({d['ms'] / 1000:.1f} s of work, ${d['cost_usd']:.5f}); it was not sent",
                   ms=d["ms"], draft=d["text"], answered=d["answers"])
        retrieval = retrieve(text_all, images, tr)
        for m in msgs:
            m.meta = {**(m.meta or {}), "retrieval": retrieval.to_meta(), **({"batch": msg_ids} if len(msgs) > 1 else {})}
        db.commit()

        calls: list[dict] = []
        out_images: list[str] = []
        cfg = chat_config(override)
        try:
            if s.llm_mode == "mock":
                result = mock_agent(retrieval)
                tr.add("decision", "Mock mode", "LLM_MODE=mock: no AI call, the top fact is echoed back")
            else:
                result = run_agent(db, conv, msgs, images, retrieval, cfg, tr, s.history_messages)
            reply_meta = {"tools": result.tools_used, "usage": result.usage, "llm_ms": result.ms,
                          "retrieval_ms": retrieval.ms, "model": result.model}
            text, calls = result.text, result.calls
            out_images = result.images[:5]
            if out_images:
                reply_meta["images"] = out_images
        except Exception as e:  # LLM outage: never leave the customer without an answer
            log.exception("agent failed")
            db.rollback()
            conv = db.get(Conversation, conv_id)
            conv.mode, conv.status, conv.handover_reason = "human", "needs_human", f"AI error: {type(e).__name__}"
            text, reply_meta = HANDOVER_FAIL_TEXT, {"error": str(e)[:300], "model": cfg.label}
            tr.add("decision", "AI failed", f"{type(e).__name__}: {str(e)[:200]} → apology sent, chat handed to a human")
        reply_meta.update(answers=msg_ids, waited_ms=int(waited_s * 1000), timing=tr.timing())
        if redone:
            reply_meta["redone"] = len(redone)

        changed = any(t["name"] not in READ_ONLY_TOOLS for t in reply_meta.get("tools", []))
        if "error" not in reply_meta and not changed and superseded(conv_id):
            db.rollback()  # nothing this draft did is kept
            costs.record(calls, "lab" if cust.channel == "lab" else "chat", conv_id, None, note="draft thrown away")
            ms = int(reply_meta.get("retrieval_ms", 0) + reply_meta.get("llm_ms", 0))
            return Outgoing(None, None, conv_id, answers=msg_ids, discarded={
                "text": text[:300], "answers": msg_ids, "cost_usd": costs.total(calls)["cost_usd"],
                "ms": ms})

        if conv.status == "needs_human":
            conv.unread += 1
            tr.add("decision", "Handed over to a human", conv.handover_reason or "")
        tr.add("output", "Reply sent to the customer", text[:200], text=text, photos=[f"/media/{p}" for p in out_images],
               channel=cust.channel, handed_over=conv.status == "needs_human",
               delivery={"messenger": "Messenger Send API: text, then each photo as an image attachment",
                         "whatsapp": "WhatsApp Cloud API: text, then each photo as an image message"}.get(
                   cust.channel, "Shown in the web chat"))
        bot = Message(conversation_id=conv_id, role="bot", text=text, meta=reply_meta)
        db.add(bot)
        conv.last_message_at = datetime.now(timezone.utc)
        db.flush()
        data, prompts = trace_record(tr, reply_meta.get("model", ""), calls, retrieval.ms)
        for text_, sha in prompts:
            save_prompt(db, text_, sha)
        db.add(ReplyTrace(message_id=bot.id, conversation_id=conv_id, data=data))
        db.commit()
        costs.record(calls, "lab" if cust.channel == "lab" else "chat", conv_id, bot.id)
        return Outgoing(text, bot.id, conv_id, out_images, answers=msg_ids, customer_message_id=last.id)


def replay(customer_message_id: int, override: dict | None) -> dict:
    """Answer an earlier customer message again with another model, for comparison.
    Dry run: everything the tools change (orders, stock, profile) is rolled back. Costs are real."""
    from ..db import SessionLocal
    s = get_settings()
    cfg = chat_config(override)
    with SessionLocal() as db:
        msg = db.get(Message, customer_message_id)
        if not msg or msg.role != "customer":
            raise ValueError("not a customer message")
        conv_id = msg.conversation_id
        conv = db.get(Conversation, conv_id)
        # A message that was answered together with others is re-run as that same burst.
        ids = (msg.meta or {}).get("batch") or [msg.id]
        msgs = [m for m in (db.get(Message, i) for i in ids) if m and m.role == "customer"] or [msg]
        images = []
        for m in msgs:
            if m.image:
                try:
                    images.append(Image.open(upload_path(m.image)).convert("RGB"))
                except OSError as e:
                    log.warning("could not reopen %s: %s", m.image, e)
        tr = Trace(verbose=True)
        _input_step(tr, msgs, conv.customer.channel)
        tr.add("decision", "Comparison run", f"Re-answering with {cfg.label}. Dry run: orders, stock and profile changes are undone.")
        retrieval = retrieve("\n".join(m.text for m in msgs if m.text), images, tr)
        calls: list[dict] = []
        try:
            result = (mock_agent(retrieval) if s.llm_mode == "mock"
                      else run_agent(db, conv, msgs, images, retrieval, cfg, tr, s.history_messages, replay=True))
            text, images, calls, error = result.text, result.images[:5], result.calls, None
        except Exception as e:
            text, images, error = "", [], f"{type(e).__name__}: {str(e)[:300]}"
            tr.add("decision", "AI failed", error)
        finally:
            db.rollback()
        tr.add("output", "Reply (not sent)", text[:200], text=text, photos=[f"/media/{p}" for p in images])
        data, prompts = trace_record(tr, cfg.label, calls, retrieval.ms)
        for text_, sha in prompts:
            save_prompt(db, text_, sha)
        db.commit()
    costs.record(calls, "lab", conv_id, None, note=f"compare {cfg.label}")
    return {"config": cfg.public(), "reply": text, "images": [f"/media/{p}" for p in images], "error": error,
            "usage": costs.total(calls), "trace": data}


def agent_reply(db: Session, conv: Conversation, text: str) -> Message:
    m = Message(conversation_id=conv.id, role="agent", text=text, meta={})
    db.add(m)
    conv.unread = 0
    conv.last_message_at = datetime.now(timezone.utc)
    db.commit()
    return m
